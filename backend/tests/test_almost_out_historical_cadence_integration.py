"""PR6 Bijna op runtime integration: PR3 cadence needs physical volume.

Legacy event-rate, threshold, unsafe grouping and household ownership remain
covered by the existing API/F3 test suite. No alternate datastore is started.
"""
from datetime import date
from unittest.mock import patch

import pytest

from app import main as api


def projection(*, events=None, stock=1, members=("ah", "lidl")):
    return {
        "inventory_rows": [{"quantity": stock}],
        "event_rows": events if events is not None else [
            {"article_id": "ah", "event_type": "baseline", "quantity": 0},
            {"article_id": "lidl", "event_type": "purchase",
             "purchase_date": date.today().isoformat(), "quantity": stock},
        ],
        "member_article_ids": list(members),
        "member_data_inconsistent": False,
        "aggregation_scope": "confirmed_synonym",
        "aggregation_variant": None,
        "aggregation_unit": None,
        "representative_package_content": None,
    }


def cadence(members=("ah", "lidl")):
    return {
        "members": tuple(members),
        "interval_days": 10,
        "purchase_day_count": 2,
        "first_date": date.today(),
        "last_date": date.today(),
    }


def evaluate(*, group=None, known=None, prediction_days=20, min_stock=0):
    return api.evaluate_household_article_almost_out(
        object(), "home-1",
        {"id": "ah", "naam": "Bewezen product", "min_stock": min_stock,
         "ideal_stock": 2},
        household_settings={
            "shopping_days": 0, "prediction_enabled": True,
            "prediction_days": prediction_days, "policy_mode": "advisory",
        },
        article_settings_map={},
        group_projection=group if group is not None else projection(),
        purchase_cadence=known if known is not None else cadence(),
    )


def test_one_repeat_and_one_actual_day_quantity_trigger_cadence_forecast():
    row = evaluate()
    assert row["include_in_almost_out"] is True
    assert row["trigger_type"] == "predicted"
    assert row["prediction_basis"] == "confirmed_historical_cadence_and_latest_purchase_quantity"
    assert row["historical_repurchase_interval_days"] == 10
    assert row["historical_repurchase_purchase_days"] == 2
    assert row["member_article_ids"] == ["ah", "lidl"]
    assert row["amount_to_buy"] >= 1


def test_cadence_alone_never_triggers_without_real_new_purchase_volume():
    group = projection(events=[{"article_id": "ah", "event_type": "baseline", "quantity": 1}])
    safe = evaluate(group=group, prediction_days=20)
    assert safe["include_in_almost_out"] is False
    assert safe["prediction_available"] is False
    assert safe["historical_repurchase_interval_days"] == 10


def test_incomplete_synonym_group_cannot_claim_a_shared_cadence():
    unsafe = evaluate(
        group=projection(members=("ah", "unverified")),
        known=cadence(members=("ah", "lidl")),
    )
    assert unsafe["include_in_almost_out"] is False
    assert "historical_repurchase_interval_days" not in unsafe


def test_stock_inconsistency_blocks_historical_forecast():
    group = projection()
    group["member_data_inconsistent"] = True
    row = evaluate(group=group)
    assert row["include_in_almost_out"] is False
    assert row["data_state"] == api.ALMOST_OUT_DATA_STATE_INCONSISTENT


def test_existing_volume_based_forecast_keeps_precedence():
    with patch(
        "app.services.almost_out_group_service.prediction_from_events",
        return_value={
            "prediction_available": True, "prediction_triggered": False,
            "predicted_quantity_at_horizon": 0.75, "prediction_basis": "stock_adjusted_purchase_rate",
            "purchase_event_count": 2,
        },
    ):
        row = evaluate()
    assert row["prediction_basis"] == "stock_adjusted_purchase_rate"
    assert row["include_in_almost_out"] is False


def test_prediction_disabled_does_not_force_history_into_almost_out():
    group = projection()
    with patch("app.services.almost_out_group_service.prediction_from_events", return_value=None):
        row = api.evaluate_household_article_almost_out(
            object(), "home-1",
            {"id": "ah", "naam": "Bewezen product", "min_stock": 0, "ideal_stock": 2},
            household_settings={
                "shopping_days": 0, "prediction_enabled": False,
                "prediction_days": 7, "policy_mode": "advisory",
            },
            article_settings_map={}, group_projection=group, purchase_cadence=cadence(),
        )
    assert row["include_in_almost_out"] is False
    assert row["prediction_available"] is False


def test_first_use_history_only_shows_estimated_need_when_stock_baseline_is_untouched():
    from datetime import timedelta
    group = projection(
        stock=1,
        events=[
            {"article_id": "ah", "event_type": "baseline", "quantity": 0,
             "source": "historical_auto_stock"},
            {"article_id": "lidl", "event_type": "baseline", "quantity": 1,
             "source": "historical_auto_stock"},
        ],
    )
    approved = {
        **cadence(),
        "last_date": date.today() - timedelta(days=12),
        "first_date": date.today() - timedelta(days=22),
    }
    row = api.evaluate_household_article_almost_out(
        object(), "home-1",
        {"id": "ah", "naam": "Bewezen product", "min_stock": 0, "ideal_stock": 2},
        household_settings={
            "shopping_days": 0, "prediction_enabled": True,
            "prediction_days": 7, "policy_mode": "advisory",
        },
        article_settings_map={}, group_projection=group,
        purchase_cadence=approved, historical_baseline_allowed=True,
    )
    assert row["prediction_available"] is True
    assert row["prediction_basis"] == "confirmed_historical_replacement_and_untouched_opening_stock"
    assert row["prediction_triggered"] is True
    assert row["include_in_almost_out"] is True
    assert row["trigger_type"] == "predicted"
    assert row["predicted_quantity_at_horizon"] == pytest.approx(-0.7)
    assert row["amount_to_buy"] == 3
    assert row["current_quantity"] == 1
    # The same purchase rate with a much older last purchase cannot create
    # a larger restocking debt. The stored stock and group remain unchanged.
    older = api.evaluate_household_article_almost_out(
        object(), "home-1",
        {"id": "ah", "naam": "Bewezen product", "min_stock": 0, "ideal_stock": 2},
        household_settings={"shopping_days": 0, "prediction_enabled": True,
                            "prediction_days": 7, "policy_mode": "advisory"},
        article_settings_map={}, group_projection=group,
        purchase_cadence={**approved, "last_date": date.today() - timedelta(days=600),
                          "first_date": date.today() - timedelta(days=610)},
        historical_baseline_allowed=True,
    )
    assert older["include_in_almost_out"] is True
    assert older["amount_to_buy"] == row["amount_to_buy"]
    assert older["current_quantity"] == row["current_quantity"]

    # An explicit disabled replacement policy cannot use opening-stock volume.
    disabled = api.evaluate_household_article_almost_out(
        object(), "home-1",
        {"id": "ah", "naam": "Bewezen product", "min_stock": 0, "ideal_stock": 2},
        household_settings={
            "shopping_days": 0, "prediction_enabled": True,
            "prediction_days": 7, "policy_mode": "advisory",
        },
        article_settings_map={}, group_projection=group,
        purchase_cadence=approved, historical_baseline_allowed=False,
    )
    assert disabled["include_in_almost_out"] is False


@pytest.mark.parametrize("horizon,visible", [(3, False), (7, False), (30, True), (100, True)])
def test_full_calendar_wins_over_short_live_history(horizon, visible):
    from datetime import timedelta
    today = date.today()
    group = projection(stock=1, events=[
        {"article_id": "ah", "event_type": "purchase", "quantity": 1,
         "purchase_date": (today - timedelta(days=2)).isoformat()},
        {"article_id": "lidl", "event_type": "purchase", "quantity": 1,
         "purchase_date": today.isoformat()},
        {"article_id": "ah", "event_type": "consume", "quantity": -1},
    ])
    known = {**cadence(), "interval_days": 10, "purchase_day_count": 4,
             "first_date": today - timedelta(days=30)}
    row = evaluate(group=group, known=known, prediction_days=horizon)
    assert row["prediction_basis"] == "confirmed_historical_cadence_and_latest_purchase_quantity"
    assert row["average_purchase_interval_days"] == 10
    assert row["prediction_threshold_days"] == horizon
    assert row["include_in_almost_out"] is visible


def test_missing_minimum_does_not_mask_inventory_inconsistency():
    row = evaluate(group=projection(stock=2, events=[
        {"article_id": "lidl", "event_type": "purchase", "quantity": 1,
         "purchase_date": date.today().isoformat()},
    ]), min_stock=None, prediction_days=100)
    assert row["data_state"] == api.ALMOST_OUT_DATA_STATE_INCONSISTENT
    assert row["prediction_available"] is False
    assert row["include_in_almost_out"] is False


def test_stale_more_complete_calendar_keeps_valid_live_forecast():
    from datetime import timedelta
    today = date.today()
    group = projection(stock=2, events=[
        {"article_id": "ah", "event_type": "purchase", "quantity": 1,
         "purchase_date": (today - timedelta(days=2)).isoformat()},
        {"article_id": "lidl", "event_type": "purchase", "quantity": 1,
         "purchase_date": today.isoformat()},
    ])
    known = {**cadence(), "purchase_day_count": 4,
             "last_date": today - timedelta(days=1)}
    row = evaluate(group=group, known=known, prediction_days=7)
    assert row["prediction_basis"] == "stock_adjusted_purchase_rate"


@pytest.mark.parametrize(("horizon", "visible"), [(29, False), (30, True), (31, True)])
def test_synonym_projection_includes_exact_depletion_boundary(horizon, visible):
    from datetime import timedelta
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).date()
    known = {**cadence(), "interval_days": 70,
             "last_date": today-timedelta(days=40), "first_date": today-timedelta(days=110)}
    group = projection(stock=1, events=[
        {"article_id": "ah", "event_type": "baseline", "source": "historical_auto_stock", "quantity": 0},
        {"article_id": "lidl", "event_type": "baseline", "source": "historical_auto_stock", "quantity": 1},
    ])
    row = api.evaluate_household_article_almost_out(
        object(), "home-1", {"id": "ah", "naam": "Synthetic product", "min_stock": None, "ideal_stock": 2},
        household_settings={"prediction_enabled": True, "prediction_days": horizon, "policy_mode": "advisory"},
        article_settings_map={}, group_projection=group, purchase_cadence=known, historical_baseline_allowed=True,
    )
    assert row["include_in_almost_out"] is visible
    assert row["current_quantity"] == 1
    if horizon == 30:
        assert row["predicted_quantity_at_horizon"] == 0
        assert row["amount_to_buy"] == 2

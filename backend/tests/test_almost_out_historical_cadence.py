"""PR6: complete household-owned cadence + observed purchase volume.

Pure projections, no separate database or inventory mutation.
"""
from datetime import date
import json

import pytest

from app.services.almost_out_historical_cadence import (
    load_confirmed_purchase_cadences,
    prediction_from_confirmed_cadence,
    prediction_from_untouched_historical_baseline,
)


def cadence(ids=("article-ah",), interval=10, count=2, last=date(2026, 11, 20)):
    return {
        "members": tuple(ids),
        "interval_days": interval,
        "purchase_day_count": count,
        "last_date": last,
        "first_date": date(2026, 11, 10),
    }


def event(article, day, quantity, kind="purchase"):
    return {
        "article_id": article,
        "purchase_date": day,
        "quantity": quantity,
        "event_type": kind,
    }


def test_single_historical_repeat_and_one_current_purchase_quantity_forecast():
    row = cadence()
    result = prediction_from_confirmed_cadence(
        row, [event("article-ah", "2026-11-20", 2)],
        7, current_quantity=1, minimum_stock=0,
        member_article_ids=["article-ah"], now=date(2026, 11, 21),
    )
    assert result["prediction_available"]
    assert result["prediction_triggered"] is True
    assert result["purchase_event_count"] == 2
    assert result["average_purchase_interval_days"] == 10
    assert result["predicted_quantity_at_horizon"] == pytest.approx(-0.4)
    assert result["estimated_consumption_per_day"] == pytest.approx(0.2)
    assert result["average_purchase_quantity"] is None


def test_confirmed_synonyms_combine_exact_member_quantities_one_day():
    row = cadence(("article-ah", "article-lidl"), interval=20)
    result = prediction_from_confirmed_cadence(
        row, [
            event("article-ah", "2026-11-20", 1),
            event("article-lidl", "2026-11-20", 1),
            event("article-other", "2026-11-20", 1000),
        ], 15, current_quantity=3, minimum_stock=1,
        member_article_ids=["article-ah", "article-lidl"],
        now=date(2026, 11, 21),
    )
    assert result["observed_latest_purchase_quantity"] == 2
    assert result["predicted_quantity_at_horizon"] == pytest.approx(1.5)
    assert result["prediction_triggered"] is False


@pytest.mark.parametrize("updates", [
    {"member_article_ids": ["article-other"]},
    {"member_article_ids": ["article-ah", "article-other"]},
    {"current_quantity": -1},
    {"current_quantity": float("nan")},
    {"prediction_days": 0},
    {"minimum_stock": -1},
    {"now": date(2026, 11, 19)},
])
def test_incomplete_invalid_or_wrong_scope_never_forecasts(updates):
    values = {
        "cadence": cadence(), "purchase_events": [event("article-ah", "2026-11-20", 1)],
        "prediction_days": 7, "current_quantity": 1, "minimum_stock": 0,
        "member_article_ids": ["article-ah"], "now": date(2026, 11, 21),
    }
    values.update(updates)
    row = prediction_from_confirmed_cadence(
        values["cadence"], values["purchase_events"], values["prediction_days"],
        current_quantity=values["current_quantity"],
        minimum_stock=values["minimum_stock"],
        member_article_ids=values["member_article_ids"], now=values["now"],
    )
    assert row is None


def test_one_day_or_history_without_actual_quantity_never_creates_signal():
    assert prediction_from_confirmed_cadence(
        cadence(count=1), [event("article-ah", "2026-11-20", 1)],
        7, current_quantity=1, member_article_ids=["article-ah"],
    ) is None
    assert prediction_from_confirmed_cadence(
        cadence(), [], 7, current_quantity=1, member_article_ids=["article-ah"],
    ) is None
    assert prediction_from_confirmed_cadence(
        cadence(), [event("article-ah", "2026-11-20", 1, "baseline")],
        7, current_quantity=1, member_article_ids=["article-ah"],
    ) is None


def test_later_unaccounted_purchase_blocks_stale_cadence():
    assert prediction_from_confirmed_cadence(
        cadence(), [
            event("article-ah", "2026-11-20", 1),
            event("article-ah", "2026-11-22", 5),
        ], 7, current_quantity=1, member_article_ids=["article-ah"],
        now=date(2026, 11, 24),
    ) is None


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _Conn:
    class Dialect:
        name = "postgresql"
    dialect = Dialect()

    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def execute(self, statement, params):
        sql = str(statement)
        assert sql.lstrip().upper().startswith("SELECT")
        assert "WHERE c.household_id = :household_id" in sql
        assert "ha.household_id = c.household_id" in sql
        assert "COALESCE(ha.status, 'active') = 'active'" in sql
        assert params["household_id"] == "household-a"
        assert params["article_ids"] and set(params["article_ids"]).issubset(
            {"article-ah", "article-lidl"}
        )
        # SQLAlchemy expanding binds compile as __[POSTCOMPILE_article_ids].
        # Check the scoped predicate without assuming the placeholder spelling.
        assert "c.household_article_id IN (" in sql
        assert "article_ids" in sql
        self.queries.append(sql)
        return _Rows(self.rows)


def db_row(article, members=("article-ah", "article-lidl"), interval=10):
    return {
        "household_article_id": article,
        "average_repurchase_interval_days": interval,
        "purchase_day_count": 2,
        "first_purchase_date": date(2026, 11, 10),
        "last_purchase_date": date(2026, 11, 20),
        "matched_and_synonyms": json.dumps(members),
    }


def test_confirmed_members_require_complete_consistent_active_household_group():
    conn = _Conn([db_row("article-ah"), db_row("article-lidl")])
    articles = [{"id": "article-ah"}, {"id": "article-lidl"}]
    result = load_confirmed_purchase_cadences(conn, "household-a", articles)
    assert set(result) == {"article-ah", "article-lidl"}
    assert result["article-ah"]["members"] == ("article-ah", "article-lidl")
    assert len(conn.queries) == 1

    missing = _Conn([db_row("article-ah")])
    assert load_confirmed_purchase_cadences(missing, "household-a", articles) == {}
    inconsistent = _Conn([db_row("article-ah"), db_row("article-lidl", interval=9)])
    assert load_confirmed_purchase_cadences(inconsistent, "household-a", articles) == {}
    inactive = _Conn([db_row("article-ah"), db_row("article-lidl")])
    assert load_confirmed_purchase_cadences(
        inactive, "household-a",
        [{"id": "article-ah"}, {"id": "article-lidl", "status": "inactive"}],
    ) == {}


def test_no_cadence_query_for_legacy_or_non_postgresql_connection():
    class Legacy:
        dialect = type("Dialect", (), {"name": "sqlite"})()
        def execute(self, *_args):
            raise AssertionError("Legacy connection must not be queried")
    assert load_confirmed_purchase_cadences(Legacy(), "household-a", [{"id": "a"}]) == {}
    assert load_confirmed_purchase_cadences(_Conn([]), "0", [{"id": "article-ah"}]) == {}


def test_historical_only_opening_stock_forecasts_with_proven_replacement_mode():
    group = cadence(("article-ah", "article-lidl"), interval=10, count=2,
                    last=date(2026, 11, 10))
    baseline = [
        {"article_id": "article-ah", "event_type": "baseline",
         "source": "historical_auto_stock", "quantity": 0},
        {"article_id": "article-lidl", "event_type": "baseline",
         "source": "historical_auto_stock", "quantity": 2},
    ]
    result = prediction_from_untouched_historical_baseline(
        group, baseline, 7, current_quantity=2, minimum_stock=0,
        member_article_ids=["article-ah", "article-lidl"],
        replacement_policy_proven=True, now=date(2026, 11, 21),
    )
    assert result["prediction_available"] is True
    assert result["prediction_triggered"] is True
    assert result["prediction_basis"] == "confirmed_historical_replacement_and_untouched_opening_stock"
    assert result["purchase_event_count"] == 2
    assert result["observed_historical_last_purchase_quantity"] == 2
    assert result["predicted_quantity_at_horizon"] == pytest.approx(-1.4)


@pytest.mark.parametrize("elapsed, expected, triggered", [(0, 0.6, False), (4, -0.2, True), (10, -1.4, True), (600, -1.4, True)])
def test_past_historical_consumption_cannot_accumulate_purchase_debt(elapsed, expected, triggered):
    from datetime import timedelta
    last = date(2025, 1, 1)
    known = cadence(("article-a",), interval=10, count=2, last=last)
    baseline = [{"article_id": "article-a", "event_type": "baseline",
                 "source": "historical_auto_stock", "quantity": 2}]
    result = prediction_from_untouched_historical_baseline(
        known, baseline, 7, current_quantity=2, minimum_stock=0,
        member_article_ids=["article-a"], replacement_policy_proven=True,
        now=last + timedelta(days=elapsed),
    )
    assert result["predicted_quantity_at_horizon"] == pytest.approx(expected)
    assert result["prediction_triggered"] is triggered
    assert result["observed_historical_last_purchase_quantity"] == 2


def test_historical_only_fails_closed_on_stock_movement_or_policy_change():
    group = cadence(("article-ah",), interval=10, last=date(2026, 11, 10))
    untouched = [{"article_id": "article-ah", "event_type": "baseline",
                  "source": "historical_auto_stock", "quantity": 2}]
    options = {
        "current_quantity": 2, "minimum_stock": 0,
        "member_article_ids": ["article-ah"],
        "replacement_policy_proven": True, "now": date(2026, 11, 21),
    }
    def project(events, **changes):
        return prediction_from_untouched_historical_baseline(
            group, events, 7, **{**options, **changes},
        )
    assert project(untouched, replacement_policy_proven=False) is None
    assert project(untouched, current_quantity=4) is None
    assert project(untouched, current_quantity=0) is None
    assert project(untouched, member_article_ids=["other"]) is None
    assert project(untouched, now=date(2026, 11, 9)) is None
    assert project([]) is None
    assert project(untouched + [{"article_id": "article-ah", "event_type": "consume", "quantity": -1}]) is None
    assert project(untouched + untouched) is None
    assert project([{"article_id": "article-ah", "event_type": "baseline",
                    "source": "manual", "quantity": 2}]) is None


@pytest.mark.parametrize(("horizon", "triggered"), [(29, False), (30, True), (31, True)])
@pytest.mark.parametrize("members", [("single",), ("single", "synonym")])
def test_exact_historical_depletion_boundary_without_rounding_residue(horizon, triggered, members):
    from datetime import timedelta
    last = date(2026, 1, 1)
    known = cadence(members, interval=70, count=2, last=last)
    events = [{"article_id": member, "event_type": "baseline",
               "source": "historical_auto_stock", "quantity": 1 if index == 0 else 0}
              for index, member in enumerate(members)]
    result = prediction_from_untouched_historical_baseline(
        known, events, horizon, current_quantity=1, minimum_stock=0,
        member_article_ids=members, replacement_policy_proven=True,
        now=last + timedelta(days=40),
    )
    assert result["prediction_triggered"] is triggered
    assert result["predicted_quantity_at_horizon"] == pytest.approx((30-horizon)/70)
    if horizon == 30:
        assert result["predicted_quantity_at_horizon"] == 0


def test_tiny_real_positive_quantity_is_not_rounded_into_signal():
    known = cadence(("single",), interval=70.00000000001, count=2, last=date(2026, 1, 1))
    event = {"article_id": "single", "event_type": "baseline", "source": "historical_auto_stock", "quantity": 1}
    result = prediction_from_untouched_historical_baseline(
        known, [event], 30, current_quantity=1, member_article_ids=["single"],
        replacement_policy_proven=True, now=date(2026, 2, 10),
    )
    assert result["predicted_quantity_at_horizon"] > 0
    assert result["prediction_triggered"] is False

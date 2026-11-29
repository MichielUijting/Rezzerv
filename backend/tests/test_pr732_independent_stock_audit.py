"""Independent read-only audit arithmetic and dimensional safety contracts."""
from app.maintenance.pr732_independent_stock_audit import (
    classify_package_count, _simple_daily_projection, _mode_for_article,
    reconcile_baseline_only_current_stock,
)


def test_proven_weight_is_one_party_not_mass_or_package_count():
    for quantity, unit in (
        ("0.404", "kg"), ("122", "g"), ("2", "kg"),
        ("0.122", "0.122 kg"), ("122", "122 g"),
    ):
        assert classify_package_count(quantity, unit, digital=True) == (
            1, "proven_weight_party",
        )
    for quantity, unit in (
        ("0.5", "l"), ("2.5", "stuk"), ("0", "kg"),
        ("0.123", "0.122 kg"), ("1", "unknown"),
    ):
        assert classify_package_count(quantity, unit, digital=True)[0] is None



def test_explicit_packages_are_integers_even_with_size_labels():
    assert classify_package_count("2", "500 g", digital=True) == (
        2, "proven_count_of_packages",
    )
    assert classify_package_count("3", "stuk", digital=False)[0] == 3
    assert classify_package_count("2", "500 g", digital=False)[0] is None


def test_independent_daily_replay_keeps_same_day_receipts_together():
    purchases = [
        ("2026-10-01", 5), ("2026-10-03", 2), ("2026-10-03", 3),
    ]
    assert _simple_daily_projection(purchases, "none") == 10
    assert _simple_daily_projection(purchases, "consume_purchased_quantity") == 5
    assert _simple_daily_projection(purchases, "consume_all_existing_before_purchase") == 5
    assert _simple_daily_projection(purchases, "unknown") is None


def test_stored_consumable_false_never_overridden_by_food_name():
    assert _mode_for_article(
        {"consumable": False, "default_inventory_handling": "STOCK"},
        "consume_all_existing_before_purchase",
    ) == "none"
    assert _mode_for_article(
        {"consumable": None, "default_inventory_handling": "STOCK"},
        "consume_all_existing_before_purchase",
    ) is None
    assert _mode_for_article(
        {"consumable": True, "default_inventory_handling": "DIRECT_CONSUMPTION"},
        "consume_all_existing_before_purchase",
    ) == "direct_consumption"


def test_independent_audit_accepts_matching_integral_mass_without_digital_flag():
    assert classify_package_count("122", "122 g", digital=False) == (
        1, "proven_weight_party",
    )
    assert classify_package_count("3", "500 g", digital=False)[0] is None


def _baseline_only_verdict(**overrides):
    expected = {
        "expected_baseline": 3,
        "stored_baseline": 3,
        "baseline_event_consistent": True,
        "baseline_event_id": "event-baseline",
        "stock_snapshot": "3",
        "events": [{
            "id": "event-baseline",
            "event_type": "baseline",
            "source": "historical_auto_stock",
            "quantity": "3",
        }],
    }
    expected.update(overrides)
    return reconcile_baseline_only_current_stock(**expected)


def test_independent_current_stock_only_uses_source_reconstruction_if_baseline_only():
    assert _baseline_only_verdict() == "CONDITIONAL_MATCH_BASELINE_ONLY"
    assert _baseline_only_verdict(stock_snapshot="4") == "CONDITIONAL_MISMATCH_BASELINE_ONLY"
    assert _baseline_only_verdict(expected_baseline=4) == "NOT_PROVEN_BASELINE_MISMATCH"


def test_current_stock_audit_fails_closed_for_manual_or_unknown_followup_events():
    followups = [
        {"id": "event-baseline", "event_type": "baseline", "source": "historical_auto_stock"},
        {"id": "manual-correction", "event_type": "adjustment", "source": "manual", "quantity": "1"},
    ]
    assert _baseline_only_verdict(events=followups) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    assert _baseline_only_verdict(events=[followups[1]]) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    assert _baseline_only_verdict(events=[]) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    assert _baseline_only_verdict(baseline_event_consistent=False) == "NOT_PROVEN_BASELINE_EVENT"
    assert _baseline_only_verdict(expected_baseline=None) == "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE"
    assert _baseline_only_verdict(events=[{**followups[0], "id": "wrong-id"}]) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"


def test_weighted_party_baseline_reconciles_against_stock_as_a_party_not_grams():
    qty, reason = classify_package_count("0.350", "kg", digital=False)
    assert (qty, reason) == (1, "proven_weight_party")
    assert _baseline_only_verdict(expected_baseline=qty, stored_baseline=1, stock_snapshot="1") == "CONDITIONAL_MATCH_BASELINE_ONLY"
    assert _baseline_only_verdict(expected_baseline=qty, stored_baseline=1, stock_snapshot="350") == "CONDITIONAL_MISMATCH_BASELINE_ONLY"

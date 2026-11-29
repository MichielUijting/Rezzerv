"""Independent read-only audit arithmetic and dimensional safety contracts."""
from app.maintenance.pr732_independent_stock_audit import (
    classify_package_count, _simple_daily_projection, _mode_for_article,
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

"""Read-only consumable inference from the existing product taxonomy seed."""
import pytest

from app.services.product_taxonomy_store import infer_food_consumable_from_seed


@pytest.mark.parametrize("article", [
    "Champignons", "Scharreleieren", "Rundergehakt 12%",
    "Olijfolie", "Komkommer", "Verse halfvolle melk",
])
def test_proven_food_is_consumable(article):
    assert infer_food_consumable_from_seed(article) is True


@pytest.mark.parametrize("article", [
    "Kwastenset", "Parkside kruislijnlaser", "Eiersnijder",
    "Onbekend huishoudartikel",
])
def test_non_food_or_unknown_is_not_forced_consumable(article):
    assert infer_food_consumable_from_seed(article) is None


def test_exact_legacy_food_hints_preserved_by_central_taxonomy():
    from app.services.product_day_auto_consume_service import infer_consumable_from_name
    for name in ("Mosterd", "Appelsap", "Tomatenblokjes", "Volkoren pasta"):
        assert infer_food_consumable_from_seed(name) is True
        assert infer_consumable_from_name(name) is True


def test_household_goods_are_not_food_due_to_substring_overlap():
    from app.services.product_day_auto_consume_service import infer_consumable_from_name
    for name in ("Waterkoker", "Melkopschuimer", "Kaasschaaf", "Eiersnijder", "Zoutstrooier"):
        assert infer_food_consumable_from_seed(name) is None
        assert infer_consumable_from_name(name) is False


def test_stock_consumable_adapter_delegates_to_only_taxonomy_decision(monkeypatch):
    from app.services import product_taxonomy_store
    from app.services.product_day_auto_consume_service import infer_consumable_from_name
    observed = []
    def one_authority(value):
        observed.append(value)
        return True if value == "verified food" else None
    monkeypatch.setattr(product_taxonomy_store, "infer_food_consumable_from_seed", one_authority)
    assert infer_consumable_from_name("verified food") is True
    assert infer_consumable_from_name("unverified tool") is False
    assert observed == ["verified food", "unverified tool"]


def test_existing_main_consumable_name_import_is_canonical_alias():
    from app.services import product_day_auto_consume_service as legacy
    from app.services import product_taxonomy_store as authority
    assert legacy.KNOWN_CONSUMABLE_ARTICLE_NAMES is authority._CONSUMABLE_EXACT_LEGACY_NAMES
    assert "mosterd" in legacy.KNOWN_CONSUMABLE_ARTICLE_NAMES

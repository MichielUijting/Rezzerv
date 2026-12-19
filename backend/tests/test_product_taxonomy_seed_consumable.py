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
    monkeypatch.setattr(product_taxonomy_store, "infer_consumable_classification", one_authority)
    assert infer_consumable_from_name("verified food") is True
    assert infer_consumable_from_name("unverified tool") is False
    assert observed == ["verified food", "unverified tool"]


def test_existing_main_consumable_name_import_is_canonical_alias():
    from app.services import product_day_auto_consume_service as legacy
    from app.services import product_taxonomy_store as authority
    assert legacy.KNOWN_CONSUMABLE_ARTICLE_NAMES is authority._CONSUMABLE_EXACT_LEGACY_NAMES
    assert "mosterd" in legacy.KNOWN_CONSUMABLE_ARTICLE_NAMES


@pytest.mark.parametrize("article", [
    "aardappelen", "aubergine", "ah aubergine", "avocado",
    "boerenkool", "granaatappel", "ijsbergsla", "veldsla",
    "witlof", "mandarijnen", "knoflook", "paprika mix",
    "passievrucht", "peterselie", "sjalotten", "bio citroen",
    "bio peterselie", "ah veldsla", "ah wortelen", "ah elstar",
    "ah zalmfilet", "ah boter", "ah slagroom", "ah cake",
    "ah koekjes", "ah cervelaat", "ah rosbief", "ah chipolata",
    "cervelaat", "fricandeau", "mortadella", "prosciutto",
    "fuet extra", "kipblokjes", "kipfiletblok", "kipfiletblokjes bl",
    "kipfiletreepjes bl", "fusilli", "tagliatelle", "ah macaroni",
    "ah noedels", "focaccia", "kersen cake", "kersencake",
    "cheesecake", "tarwebloem", "tomatenpuree", "pastasaus",
    "kappertjes", "kruidenboter", "tonijnsalade", "mini mozzarella",
    "volle weidemelk hou", "volle weidemelk houd", "witte bollen", "zuurkool",
    "hutspot", "ribbelchips", "groentebouillonblokjes", "ah roomboter gezouten in kuip",
])
def test_exact_food_review_extension(article):
    from app.services.product_day_auto_consume_service import infer_consumable_from_name
    assert infer_food_consumable_from_seed(article.upper()) is True
    assert infer_consumable_from_name(article) is True


@pytest.mark.parametrize("article", [
    "AH BIO", "AH BIO BABY", "AH MINI", "AH SCH", "ORIGINAL",
    "AH DRUPPELS", "KOOPMANS", "ROBIJN WVZ", "BEWAARDOOS",
    "Aardappelen bewaardoos", "Fusilli bewaarpot", "IJsbergsla snijder",
    "Mini", "AH MUNT", "Drumsticks",
])
def test_exact_food_review_does_not_infer_ambiguous_names_or_new_substrings(article):
    assert infer_food_consumable_from_seed(article) is None


@pytest.mark.parametrize("article", [
    "Leverworst", "Kaneel", "Kippensoep", "Bloemkoolrijst",
    "Zonnebloemolie", "Honing", "Runderchipolata", "Ricotta",
    "AH BIESLOOK", "BIO BIETEN", "AH APPELMOES", "Pinda's gezouten",
    "Chinese kool", "Roerbak italiaanse groenten", "Appelmoes cups",
])
def test_exact_food_vocabulary_extended_without_new_matcher(article):
    assert infer_food_consumable_from_seed(article) is True


@pytest.mark.parametrize("article", [
    "Leverworst mes", "Kaneel bewaardoos", "Kippensoep kom",
    "Zonnebloemolie dispenser", "Honing pot leeg", "AH BIO BABY",
    "Dove", "Witte Reus", "Boeken", "Diepvriestas", "Fr ituurpan",
])
def test_extended_food_vocabulary_does_not_infer_durable_or_ambiguous_names(article):
    assert infer_food_consumable_from_seed(article) is None


@pytest.mark.parametrize(("article", "expected"), [
    ("Wasmiddel", True), ("AH WASMIDDEL", True), ("Tandpasta", True),
    ("AH toiletpapier 3-laags 8=12 rollen", True), ("Babydoekjes", True),
    ("Boeken", False), ("Wijnglas", False), ("Frituurpan", False),
    ("Melkopschuimer", False), ("Kwastenset", False), ("AH MINI", None),
    ("AH BIO BABY", None), ("Dove", None), ("Witte Reus", None),
    ("Diepvriestas", None), ("Wasmiddel dispenser", None),
    ("Wijnglas cadeau", None), ("Leverworst", True),
])
def test_extended_po_tristate_name_classification(article, expected):
    from app.services.product_taxonomy_store import infer_consumable_classification
    from app.services.product_day_auto_consume_service import infer_consumable_from_name
    assert infer_consumable_classification(article) is expected
    assert infer_consumable_from_name(article) is (expected is True)

"""Targeted receipt/stock shared-authority tests (no runtime/database mutation)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.services.receipt_stock_review_service import (
    checked_stock_quantity,
    is_weight_party,
    _checked_gtin_key,
    find_confirmed_household_article_id,
    find_proven_store_sku_household_article_id,
    get_confirmed_store_memory,
    resolve_stock_household_article,
    normalized_store_memory_key,
)
from app.services.receipt_direct_inventory_approval_patch import (
    _validate_direct_receipt_quantities,
)


class Rows:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def mappings(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


class FakeConn:
    def __init__(self, *, memory=None, existing=False, receipt_lines=None, mixed=False):
        self.memory = memory
        self.existing = existing
        self.receipt_lines = receipt_lines or []
        self.mixed = mixed
        self.queries = []

    def execute(self, statement, params):
        sql = " ".join(str(statement).split())
        params = dict(params)
        self.queries.append((sql, params))
        if "FROM store_import_memory" in sql:
            return Rows([self.memory] if self.memory else [])
        if "FROM global_products" in sql:
            return Rows([{"name": "Melk"}])
        if "FROM household_articles" in sql:
            return Rows([{"id": "existing"}] if self.existing else [])
        if "FROM receipt_tables" in sql:
            return Rows([{"store_name": "Winkel"}])
        if "pg_advisory_xact_lock" in sql:
            return Rows()
        if "FROM receipt_table_lines" in sql:
            return Rows([{**row, "mixed_identity": self.mixed} for row in self.receipt_lines])
        raise AssertionError("unexpected SQL: " + sql)


def main():
    return SimpleNamespace(
        resolve_review_article_option=lambda conn, article_id, household_id: (
            {"id": article_id} if household_id == "house-1" and article_id == "article-1" else None
        ),
        find_household_article_for_global_product=Mock(return_value={"id": "article-catalog"}),
        ensure_household_article_for_global_product=Mock(return_value="article-catalog"),
        ensure_household_article=Mock(return_value="article-new"),
        normalize_household_article_name=lambda value: str(value or "").strip(),
        derive_receipt_line_semantics=lambda line, store_name: {
            "inventory_eligible": bool(line.get("inventory_eligible")),
        },
    )


@pytest.mark.parametrize(("quantity", "unit", "expected"), [
    (None, "stuk", 0),
    ("", "stuk", 0),
    ("nvt", "stuk", 0),
    ("NaN", "stuk", 0),
    ("inf", "stuk", 0),
    (-1, "stuk", 0),
    (0, "stuk", 0),
    (2.5, "stuk", 0),
    (2, "stuk", 2),
    ("3", "", 3),
    (0.5, "kg", 1),
    ("0.122", "0.122 kg", 1),
    ("0.123", "0.122 kg", 0),
    (3, "500 g", 3),
    (True, "kg", 0),
    (0, "kg", 0),
    (1000, "g", 1),
    (122, "122 g", 1),
    ("1,250", "kg", 1),
    ("0,350", "0,350 kg", 1),
    (3, "onbekend", 0),
    (6, "10 st 5 l", 6),
    (3, "pot", 3),
    (1, "24 cm", 1),
    (1, "4 rol", 1),
    (1, "80x30 cm", 1),
    (1, "4 x 1.5 L", 1),
    (1, "1,224 kg", 1),
    (1, "99 korting", 0),
    (3, "500 g", 3),
    ("0.350", "kg", 1),
    ("1.250", "kg", 1),
    ("3.25", "onbekend", 0),
    (2.5, "10 st 5 l", 0),
])
def test_single_shared_quantity_authority(quantity, unit, expected):
    assert checked_stock_quantity(quantity, unit) == expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("4006381333931", "4006381333931"),
    ("04006381333931", "4006381333931"),
    ("5901234123457", "5901234123457"),
    ("4006381333930", None),  # same digits, invalid check digit
    ("400-6381333931", None),  # receipt codes cannot be silently reformatted
    ("4006 381333931", None),
    ("lidl-213", None),  # retailer SKU is never a GTIN
    ("", None),
])
def test_receipt_gtin_key_preserves_strict_source_evidence(raw, expected):
    assert _checked_gtin_key(raw) == expected


def test_receipt_gtin_key_delegates_checksum_to_catalogus_authority(monkeypatch):
    validated = Mock(return_value={"valid": False})
    monkeypatch.setattr(
        "app.services.barcode_identity_service.validate_barcode", validated,
    )
    assert _checked_gtin_key("4006381333931") is None
    validated.assert_called_once_with("4006381333931", "gtin")


def test_confirmed_memory_is_scoped_and_reused_by_both_flows():
    conn = FakeConn(memory={
        "article_id": "article-1", "preferred_location_id": "space-1", "times_confirmed": 3,
    })
    found = get_confirmed_store_memory(
        conn, household_id="house-1", store_provider_code="retailer",
        article_name="  MELK ", brand="Winkel",
    )
    assert found["article_id"] == "article-1"
    assert found["times_confirmed"] == 3
    assert conn.queries[0][1] == {
        "household_id": "house-1",
        "store_provider_code": "retailer",
        "normalized_key": normalized_store_memory_key("  MELK ", "Winkel"),
    }
    assert find_confirmed_household_article_id(
        conn, household_id="house-1", store_provider_code="retailer",
        article_name="MELK", brand="Winkel",
    ) == "article-1"


def test_unconfirmed_same_name_is_not_silently_joined_to_existing_article():
    conn = FakeConn(existing=True)
    module = main()
    result = resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Melk"}, store_provider_code="retailer",
        allow_new_receipt_article=True,
    )
    assert result is None
    module.ensure_household_article.assert_not_called()


def test_pr745_numbered_receipt_must_not_reuse_name_only_store_memory(monkeypatch):
    # A store/name/brand choice is not proof of this *different* retailer SKU.
    monkeypatch.setattr(
        "app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
        lambda *args, **kwargs: None,
    )
    conn = FakeConn(memory={
        "article_id": "unrelated-sku", "preferred_location_id": None,
        "times_confirmed": 5,
    }, existing=True)
    module = main()
    for code_field in ("retailer_sku", "external_article_code"):
        resolved = resolve_stock_household_article(
            conn, main_module=module, household_id="house-1",
            line={"article_name_raw": "MELK", code_field: "sku-2"},
            store_provider_code="lidl", allow_historical_bootstrap=False,
        )
        assert resolved is None
    assert not any("FROM store_import_memory" in sql for sql, _ in conn.queries)
    module.ensure_household_article.assert_not_called()


@pytest.mark.parametrize("historical", [True, False])
def test_pr745_numberless_identity_reuses_only_exact_store_label(monkeypatch, historical):
    monkeypatch.setattr("app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
                        lambda *args, **kwargs: None)
    conn = FakeConn(existing=True, memory={"article_id": "unrelated-sku"}, receipt_lines=[
        {"matched_article_id": "numberless-1", "raw_label": "Verse   melk 0,99 B",
         "barcode": None, "global_product_id": None},
    ])
    module = main()
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "VERSE melk"}, store_provider_code="lidl",
        allow_new_receipt_article=not historical, allow_historical_bootstrap=historical,
    ) == "numberless-1"
    sql, args = next((sql, args) for sql, args in conn.queries if "GROUP BY rtl.matched_article_id" in sql)
    assert "COALESCE(TRIM(rtl.external_article_code), '') = ''" in sql
    assert args["store"] == "lidl" and args["label_key"] == "verse melk"
    assert "other_line.matched_article_id=rtl.matched_article_id" in sql
    assert "other_receipt.household_id=:household_id" in sql
    assert "AS mixed_identity" in sql
    assert len(conn.queries) == 1
    assert not any("FROM store_import_memory" in sql for sql, _ in conn.queries)
    module.ensure_household_article.assert_not_called()


def test_pr745_new_numberless_identity_does_not_reuse_same_name_or_numbered_memory(monkeypatch):
    monkeypatch.setattr("app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
                        lambda *args, **kwargs: None)
    conn = FakeConn(existing=True, memory={"article_id": "numbered-or-other-shop"})
    module = main()
    cache = {}
    for value in ("Melk", "  MELK   "):
        assert resolve_stock_household_article(
            conn, main_module=module, household_id="house-1",
            line={"article_name_raw": value}, store_provider_code="ah",
            allow_new_receipt_article=True, transaction_receipt_identities=cache,
        ) == "article-new"
    module.ensure_household_article.assert_called_once_with(
        conn, "house-1", "Melk", force_distinct_identity=True)
    assert not any("FROM store_import_memory" in sql for sql, _ in conn.queries)
    # A different retailer never uses this transaction's AH identity.
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Melk"}, store_provider_code="jumbo",
        allow_new_receipt_article=True, transaction_receipt_identities=cache,
    ) == "article-new"
    assert module.ensure_household_article.call_count == 2


def test_pr745_numberless_mixed_legacy_source_requires_review(monkeypatch):
    monkeypatch.setattr("app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
                        lambda *args, **kwargs: None)
    conn = FakeConn(existing=True, mixed=True, receipt_lines=[
        {"matched_article_id": "mixed", "raw_label": "Melk", "barcode": None},
    ])
    module = main()
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Melk"}, store_provider_code="ah",
        allow_historical_bootstrap=True,
    ) is None
    module.ensure_household_article.assert_not_called()


def test_pr745_new_sku_creates_distinct_article_even_if_name_exists(monkeypatch):
    monkeypatch.setattr(
        "app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
        lambda *args, **kwargs: None,
    )
    conn = FakeConn(existing=True)
    module = main()
    result = resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "MELK", "retailer_sku": "new-article-123"},
        store_provider_code="lidl", allow_historical_bootstrap=True,
    )
    assert result == "article-new"
    module.ensure_household_article.assert_called_once_with(
        conn, "house-1", "MELK", force_distinct_identity=True,
    )


def test_pr745_conflicting_exact_sku_gtin_never_creates_name_duplicate(monkeypatch):
    monkeypatch.setattr(
        "app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
        lambda *args, **kwargs: None,
    )
    conn = FakeConn(existing=True, receipt_lines=[
        {"matched_article_id": "unrelated", "raw_label": "MELK",
         "barcode": "8712345678906", "global_product_id": None},
    ])
    module = main()
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "MELK", "external_article_code": "old-article-123",
              "barcode": "8712345678913"},
        store_provider_code="lidl", allow_historical_bootstrap=True,
    ) is None
    module.ensure_household_article.assert_not_called()


@pytest.mark.parametrize("historical", [True, False])
def test_pr745_numbered_private_variants_book_separately_and_reuse(monkeypatch, historical):
    monkeypatch.setattr("app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
                        lambda *args, **kwargs: None)
    conn = FakeConn(receipt_lines=[
        {"matched_article_id": "other", "raw_label": "CI kruiden mix",
         "barcode": None, "global_product_id": None},
    ])
    module = main()
    cache = {}
    def resolve(label):
        return resolve_stock_household_article(
            conn, main_module=module, household_id="house-1",
            line={"article_name_raw": label, "retailer_sku": "ci-variant-sku"},
            store_provider_code="lidl", allow_new_receipt_article=not historical,
            allow_historical_bootstrap=historical, transaction_receipt_identities=cache,
        )
    assert resolve("CI kruiden") == "article-new"
    assert resolve("CI kruiden") == "article-new"
    module.ensure_household_article.assert_called_once_with(
        conn, "house-1", "CI kruiden", force_distinct_identity=True)
    conn.receipt_lines.append(
        {"matched_article_id": "article-new", "raw_label": "CI kruiden",
         "barcode": None, "global_product_id": None})
    assert resolve("CI kruiden") == "article-new"
    assert resolve("CI kruiden mix") == "other"
    assert module.ensure_household_article.call_count == 1


@pytest.mark.parametrize("catalog_id,expected", [(None, "private"), ("catalog-1", None)])
def test_pr745_bio_word_order_only_reuses_private_identity(catalog_id, expected):
    conn = FakeConn(receipt_lines=[
        {"matched_article_id": "private", "raw_label": "Bio basilicum",
         "barcode": None, "global_product_id": catalog_id},
    ])
    assert find_proven_store_sku_household_article_id(
        conn, household_id="house-1", store_provider_code="lidl",
        retailer_sku="ci-bio", article_name="Basilicum bio",
    ) == expected
    assert find_proven_store_sku_household_article_id(
        conn, household_id="house-1", store_provider_code="lidl",
        retailer_sku="ci-bio", article_name="Basilicum",
    ) is None


def test_genuinely_new_kassa_article_gets_canonical_id():
    conn = FakeConn(existing=False)
    module = main()
    result = resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Melk"}, store_provider_code="retailer",
        allow_new_receipt_article=True,
    )
    assert result == "article-new"
    module.ensure_household_article.assert_called_once_with(conn, "house-1", "Melk")


def test_invalid_explicit_household_id_does_not_fallback_to_name():
    conn = FakeConn()
    module = main()
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"matched_household_article_id": "other-household", "article_name_raw": "Melk"},
        store_provider_code="retailer", allow_new_receipt_article=True,
    ) is None
    assert conn.queries == []
    module.ensure_household_article.assert_not_called()


def test_confirmed_global_product_reuses_canonical_global_resolver():
    conn = FakeConn()
    module = main()
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"matched_global_product_id": "g-1", "article_name_raw": "Melk"},
        store_provider_code="retailer",
    ) == "article-catalog"
    module.find_household_article_for_global_product.assert_called_once()
    module.ensure_household_article_for_global_product.assert_not_called()


def test_catalog_link_creates_distinct_article_without_overwriting_equal_name():
    conn = FakeConn(existing=True)
    module = main()
    module.find_household_article_for_global_product.return_value = None
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"matched_global_product_id": "global-1", "article_name_raw": "Melk"},
        store_provider_code="retailer",
    ) == "article-catalog"
    module.ensure_household_article_for_global_product.assert_called_once()
    module.ensure_household_article.assert_not_called()


def test_financial_lines_are_excluded_but_missing_stock_quantity_blocks_kassa():
    module = main()
    conn = FakeConn(receipt_lines=[
        {"id": "financial", "inventory_eligible": False, "quantity": None},
        {"id": "stock", "inventory_eligible": True, "quantity": None, "unit": "stuk"},
    ])
    with pytest.raises(HTTPException) as exc:
        _validate_direct_receipt_quantities(module, conn, "receipt-1")
    assert exc.value.status_code == 409
    assert "hoeveelheid" in str(exc.value.detail)


def test_validated_kassa_quantity_passes_before_approval():
    module = main()
    conn = FakeConn(receipt_lines=[
        {"id": "stock", "inventory_eligible": True,
         "quantity": None, "corrected_quantity": 3,
         "unit": "stuk", "corrected_unit": "stuk"},
    ])
    assert _validate_direct_receipt_quantities(module, conn, "receipt-1") is None


def test_proven_lidl_sku_reuses_one_household_identity_across_prices(monkeypatch):
    monkeypatch.setattr("app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt", lambda *a, **kw: None)
    conn = FakeConn(receipt_lines=[
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,88 B",
         "barcode": None, "global_product_id": None},
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,99 B",
         "barcode": None, "global_product_id": None},
    ])
    module = main()
    article_id = resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Verse halfvolle melk", "retailer_sku": "lidl-213"},
        store_provider_code="lidl", allow_historical_bootstrap=True,
    )
    assert article_id == "milk-1"
    module.ensure_household_article.assert_not_called()
    assert any(sql.startswith("SELECT rtl.matched_article_id") and
               args["retailer_sku"] == "lidl-213" and args["store"] == "lidl"
               and args["household_id"] == "house-1"
               for sql, args in conn.queries)


@pytest.mark.parametrize("rows", [
    [
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,88 B",
         "barcode": None},
        {"matched_article_id": "different", "raw_label": "Verse halfvolle melk 0,99 B",
         "barcode": None},
    ],
    [
        {"matched_article_id": "milk-1", "raw_label": "Volle melk 0,88 B",
         "barcode": None},
    ],
    [
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,88 B",
         "barcode": "8712345678906"},
    ],
])
def test_store_sku_does_not_merge_conflicting_identity(rows):
    conn = FakeConn(receipt_lines=rows)
    assert find_proven_store_sku_household_article_id(
        conn, household_id="house-1", store_provider_code="lidl",
        retailer_sku="lidl-213", article_name="Verse halfvolle melk",
        barcode="8712345678913",
    ) is None


def test_unproven_sku_or_cross_household_is_never_article_proof():
    for household_id, provider, sku in (
        ("0", "lidl", "123"), ("house-1", "unknown", "123"),
        ("house-1", "lidl", ""),
    ):
        conn = FakeConn()
        assert find_proven_store_sku_household_article_id(
            conn, household_id=household_id, store_provider_code=provider,
            retailer_sku=sku, article_name="Melk",
        ) is None
        assert not conn.queries


def test_recycled_sku_with_conflicting_valid_gtins_fails_closed_without_new_barcode():
    conn = FakeConn(receipt_lines=[
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,88 B",
         "barcode": "8712345678906"},
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,99 B",
         "barcode": "8712345678913"},
    ])
    assert find_proven_store_sku_household_article_id(
        conn, household_id="house-1", store_provider_code="lidl",
        retailer_sku="lidl-213", article_name="Verse halfvolle melk",
    ) is None


@pytest.mark.parametrize("historical", [True, False])
def test_articlebeheer_confirmed_tuple_reused_in_shared_stock_resolver(monkeypatch, historical):
    reader = Mock(return_value={
        "status": "confirmed", "confirmed_by": "authorized",
        "receipt_text_normalized": "verse halfvolle melk",
        "external_article_code": "213", "global_product_id": "g-milk",
        "primary_gtin": "",
    })
    monkeypatch.setattr(
        "app.services.external_article_product_link_service.get_confirmed_external_article_product_link",
        reader,
    )
    conn = FakeConn()
    module = main()
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Verse halfvolle melk 0,99 B", "retailer_sku": "213"},
        store_provider_code="lidl", allow_historical_bootstrap=historical,
        allow_new_receipt_article=not historical,
    ) == "article-catalog"
    module.find_household_article_for_global_product.assert_called_once_with(
        conn, "house-1", "g-milk",
    )
    module.ensure_household_article.assert_not_called()


@pytest.mark.parametrize("change,barcode", [
    ({"receipt_text_normalized": "volle melk"}, None),
    ({"external_article_code": "999"}, None),
    ({"status": "classification_pending"}, None),
    ({"confirmed_by": None}, None),
    ({"primary_gtin": "8712345678906"}, "8712345678913"),
    ({"primary_gtin": "8712345678906"}, "not-a-gtin"),
])
def test_articlebeheer_does_not_inherit_unconfirmed_or_conflicting_tuple(monkeypatch, change, barcode):
    from app.services.receipt_stock_review_service import _confirmed_catalog_product_for_receipt
    link = {
        "status": "confirmed", "confirmed_by": "authorized",
        "receipt_text_normalized": "melk", "external_article_code": "213",
        "global_product_id": "g-milk", "primary_gtin": "",
    }
    link.update(change)
    monkeypatch.setattr(
        "app.services.external_article_product_link_service.get_confirmed_external_article_product_link",
        Mock(return_value=link),
    )
    assert _confirmed_catalog_product_for_receipt(
        FakeConn(), store="lidl", sku="213", name="Melk", barcode=barcode,
    ) is None


def test_regular_import_uses_existing_articlebeheer_code_without_treating_it_as_barcode(monkeypatch):
    monkeypatch.setattr(
        "app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
        Mock(return_value="g-milk"),
    )
    conn = FakeConn()
    module = main()
    module.find_household_article_for_global_product.return_value = None
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"article_name_raw": "Melk", "external_article_code": "213"},
        store_provider_code="lidl", allow_new_receipt_article=True,
    ) == "article-catalog"
    assert module.ensure_household_article_for_global_product.call_args.kwargs["barcode"] is None


@pytest.mark.parametrize("historical", [False, True])
@pytest.mark.parametrize("retailer_code", ["213", "8712345678906"])
def test_prelinked_catalog_never_promotes_retailer_code_to_gtin(historical, retailer_code):
    """Neither a private SKU nor checksum-valid SKU is a source barcode."""
    conn = FakeConn()
    module = main()
    module.find_household_article_for_global_product.return_value = None
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"matched_global_product_id": "g-milk",
              "external_article_code": retailer_code,
              "article_name_raw": "Melk"},
        store_provider_code="lidl", allow_historical_bootstrap=historical,
        allow_new_receipt_article=not historical,
    ) == "article-catalog"
    assert module.ensure_household_article_for_global_product.call_args.kwargs["barcode"] is None
    module.ensure_household_article.assert_not_called()


@pytest.mark.parametrize("historical", [False, True])
def test_prelinked_catalog_allows_only_checked_global_source_gtin(historical):
    from app.services.gtin_validation_service import calculate_gtin_check_digit
    conn = FakeConn()
    module = main()
    module.find_household_article_for_global_product.return_value = None
    restricted_body = "02" + "0" * 10
    restricted = restricted_body + str(calculate_gtin_check_digit(restricted_body))
    for source_barcode, expected in (
        (None, None),
        ("123", None),
        ("not-a-gtin", None),
        (restricted, None),
        ("8712345678906", "8712345678906"),
    ):
        module.ensure_household_article_for_global_product.reset_mock()
        assert resolve_stock_household_article(
            conn, main_module=module, household_id="house-1",
            line={"matched_global_product_id": "g-milk",
                  "external_article_code": "8712345678906",
                  "barcode": source_barcode,
                  "article_name_raw": "Melk"},
            store_provider_code="ah", allow_historical_bootstrap=historical,
            allow_new_receipt_article=not historical,
        ) == "article-catalog"
        assert module.ensure_household_article_for_global_product.call_args.kwargs["barcode"] == expected


def test_store_sku_proof_queries_unique_confirmed_evidence_not_raw_receipt_limit():
    """PostgreSQL executes the 125-receipt test in receipt_historical_postgresql_selftest."""
    conn = FakeConn(receipt_lines=[
        {"matched_article_id": "milk-1", "raw_label": "Verse halfvolle melk 0,99 B",
         "barcode": None, "global_product_id": None},
    ])
    assert find_proven_store_sku_household_article_id(
        conn, household_id="house-1", store_provider_code="lidl",
        retailer_sku="sku-123", article_name="Verse halfvolle melk",
    ) == "milk-1"
    sql, params = conn.queries[-1]
    assert "GROUP BY rtl.matched_article_id, rtl.raw_label" in sql
    assert "ORDER BY MAX(rt.purchase_at)" in sql
    assert "rtl.article_match_status" in sql
    assert params["retailer_sku"] == "sku-123"


def test_weight_party_is_not_fixed_package():
    assert is_weight_party("0.122", "0.122 kg")
    assert is_weight_party(122, "gram")
    assert not is_weight_party(3, "500 g")
    assert not is_weight_party("0.123", "0.122 kg")


def test_purchase_weight_provenance_is_informational_not_remaining_weight():
    from app.services.receipt_weight_party import original_weight_label
    assert original_weight_label("0.122", "kg") == "0.122 kg"
    assert original_weight_label("122", "g") == "122 g"
    assert original_weight_label("122", "122 g") == "122 g"
    assert original_weight_label("3", "500 g") is None
    assert original_weight_label("-3", "g") is None
    assert original_weight_label("3", "onbekend") is None


def test_explicit_source_mass_description_is_not_unproven_fixed_party():
    from app.services.receipt_weight_party import source_mass_description, original_weight_label
    assert source_mass_description(1, "1,224 kg") == "1,224 kg"
    assert source_mass_description(1, "500 g") is None
    assert source_mass_description(3, "500 g") is None
    assert source_mass_description(1, "1 kg") is None
    assert source_mass_description(1, "onbekend") is None
    assert original_weight_label(1, "1,224 kg") is None


def test_historical_exact_catalog_proofs_are_reused_only_for_exact_source_tuple(monkeypatch):
    from app.services import receipt_stock_review_service as service
    calls = []
    def lookup(conn, *, store, sku, name, barcode):
        calls.append((store, sku, name, barcode))
        return "product" if name == "MILK" and not barcode else None
    monkeypatch.setattr(service, "_confirmed_catalog_product_for_receipt", lookup)
    proofs = {}
    def read(name="MILK", sku="123", barcode=None, store="ah", cache=proofs):
        return service._transaction_catalog_product(
            object(), store=store, sku=sku, name=name, barcode=barcode, proofs=cache)
    for _ in range(3770):
        assert read() == "product"
    assert len(calls) == 1
    assert read(name="OTHER") is None
    assert read(name="OTHER") is None
    assert read(barcode="12345678") is None
    assert read(store="lidl") == "product"
    assert read(sku="124") == "product"
    assert len(calls) == 5
    assert read(cache={}) == "product"
    assert read(cache=None) == "product"
    assert len(calls) == 7


def test_historical_lock_reuse_never_reuses_identity_evidence(monkeypatch):
    monkeypatch.setattr("app.services.receipt_stock_review_service._confirmed_catalog_product_for_receipt",
                        lambda *args, **kwargs: None)
    classify = Mock(return_value=False)
    monkeypatch.setattr("app.services.household_consumable_review.apply_confirmed_catalog_consumable", classify)
    conn = FakeConn(receipt_lines=[
        {"matched_article_id": "milk", "raw_label": "Melk", "barcode": None, "global_product_id": None},
    ])
    conn.dialect = SimpleNamespace(name="postgresql")
    module = main()
    locks = set()

    def resolve(owner="house-1", sku="sku-1", store="ah", held=locks, historical=True):
        return resolve_stock_household_article(
            conn, main_module=module, household_id=owner, store_provider_code=store,
            line={"article_name_raw": "Melk", "retailer_sku": sku},
            allow_historical_bootstrap=historical, allow_new_receipt_article=not historical,
            transaction_identity_locks=held,
        )

    assert resolve() == "milk"
    assert resolve() == "milk"
    assert sum("pg_advisory_xact_lock" in sql for sql, _ in conn.queries) == 1
    assert sum("GROUP BY rtl.matched_article_id" in sql for sql, _ in conn.queries) == 2
    assert classify.call_count == 2
    # Changed evidence still blocks reuse inside the same locked pass.
    conn.receipt_lines.append({"matched_article_id": "conflict", "raw_label": "Melk"})
    assert resolve() is None
    module.ensure_household_article.assert_not_called()
    conn.receipt_lines.pop()
    assert resolve(owner="house-2") == "milk"
    assert resolve(sku="sku-2") == "milk"
    assert resolve(store="jumbo") == "milk"
    assert resolve(held=set()) == "milk"
    assert resolve(historical=False) == "milk"
    assert sum("pg_advisory_xact_lock" in sql for sql, _ in conn.queries) == 6


def test_catalog_cache_reuses_only_equivalent_central_tuple_keys(monkeypatch):
    from app.services import receipt_stock_review_service as service

    lookup = Mock(return_value="central-product")
    monkeypatch.setattr(service, "_confirmed_catalog_product_for_receipt", lookup)
    proofs = {}
    conn = object()
    def read(name, sku, *, store="ah", barcode=None):
        return service._transaction_catalog_product(
            conn, store=store, sku=sku, name=name, barcode=barcode, proofs=proofs)

    assert read("Verse melk", "AB12") == "central-product"
    assert read(" VERSE   MELK ", " ab 12 ") == "central-product"
    assert lookup.call_count == 1
    assert read("Verse melk 2", "AB12") == "central-product"
    assert read("Verse melk", "AB13") == "central-product"
    assert read("Verse melk", "AB12", store="jumbo") == "central-product"
    assert read("Verse melk", "AB12", barcode="4006381333931") == "central-product"
    assert lookup.call_count == 5
    proofs.clear()
    assert read("Verse melk", "AB12") == "central-product"
    assert lookup.call_count == 6


@pytest.mark.parametrize("retailer", ["ah", "jumbo", "lidl", "manual_upload"])
def test_direct_receipt_uses_persisted_retailer_not_generic_batch(monkeypatch, retailer):
    from app.services import receipt_direct_inventory_approval_patch as direct
    from app.services.purchase_import_store_identity import read_receipt_batch_retailer

    digital = retailer != "manual_upload"
    class Conn:
        def __init__(self):
            self.queries = []
        def execute(self, statement, params):
            sql = " ".join(str(statement).split())
            self.queries.append((sql, params))
            if "SELECT rs.type AS source_type" in sql:
                assert params == {"batch_id": "batch", "household_id": "house-1"}
                assert "rs.household_id = rr.household_id" in sql
                return Rows([{"source_type": "retailer_api" if digital else retailer,
                              "source_path": retailer}])
            if "SELECT pil.id" in sql:
                return Rows([{
                    "id": "line", "article_name_raw": "Product",
                    "quantity_raw": 1, "unit_raw": "", "external_article_code": "123",
                    "matched_household_article_id": "unproved-prefill",
                    "receipt_line_id": "receipt-line-id", "receipt_sku": "123",
                    "receipt_line_role": "product", "receipt_inventory_eligible": True,
                    "receipt_barcode": None, "article_override_mode": "auto",
                }])
            return Rows()

    conn = Conn()
    assert read_receipt_batch_retailer(conn, household_id="house-1", batch_id="batch") == (retailer if digital else "")
    resolver = Mock(return_value="canonical")
    monkeypatch.setattr(direct, "resolve_stock_household_article", resolver)
    m = SimpleNamespace(update_batch_status=Mock())
    assert direct._prepare_receipt_batch_for_direct_inventory(
        m, conn, batch_id="batch", household_id="house-1",
        configuration=SimpleNamespace(location_tracking_level="none"),
        store_provider_code="receipt",
    ) == 1
    args = resolver.call_args.kwargs
    assert args["store_provider_code"] == (retailer if digital else "receipt")
    assert args["allow_new_receipt_article"] is True
    assert args["line"]["matched_household_article_id"] == (None if digital else "unproved-prefill")
    assert any("UPDATE receipt_table_lines" in sql for sql, _ in conn.queries) == digital


def _assert_booked_event_proof_query(statement, params):
    sql = " ".join(str(statement).split())
    assert sql.startswith("SELECT ie.id FROM purchase_import_lines pil")
    assert "ie.id = pil.processed_event_id" in sql
    assert "ie.household_id = b.household_id" in sql
    assert "ie.event_type = 'purchase'" in sql
    assert "ha.id = pil.matched_household_article_id" in sql
    assert "ha.household_id = b.household_id" in sql
    assert "ha.id = COALESCE(NULLIF(ie.household_article_id, ''), ie.article_id)" in sql
    assert "b.id = :batch_id AND b.household_id = :household_id" in sql
    assert "pil.id = :line_id AND pil.processing_status = 'processed'" in sql
    assert "NOT EXISTS (SELECT 1 FROM purchase_import_lines other" in sql
    assert "other.processed_event_id = ie.id AND other.id <> pil.id" in sql
    assert params == {"batch_id": "batch", "household_id": "house-1", "line_id": "line"}


def test_direct_receipt_resume_never_resolves_or_rewrites_booked_event(monkeypatch):
    from app.services import receipt_direct_inventory_approval_patch as direct
    proof = Mock(return_value=SimpleNamespace(scalar=lambda: "event"))

    class Conn:
        def execute(self, statement, params):
            sql = str(statement)
            if "SELECT rs.type" in sql:
                return Rows([{"source_type": "retailer_api", "source_path": "ah"}])
            if "SELECT pil.id" in sql:
                return Rows([{"id": "line", "processing_status": "processed", "processed_event_id": "event", "booked_event_id": "event"}])
            if sql.lstrip().startswith("SELECT ie.id"):
                _assert_booked_event_proof_query(statement, params)
                return proof()
            raise AssertionError("Previously booked line was changed")

    resolver = Mock(side_effect=AssertionError("Already booked line was resolved again"))
    monkeypatch.setattr(direct, "resolve_stock_household_article", resolver)
    assert direct._prepare_receipt_batch_for_direct_inventory(
        SimpleNamespace(update_batch_status=Mock()), Conn(), batch_id="batch",
        household_id="house-1", configuration=SimpleNamespace(location_tracking_level="none"),
        store_provider_code="receipt",
    ) == 1
    proof.assert_called_once_with()
    resolver.assert_not_called()


@pytest.mark.parametrize("booked_event_id", [None, "event"])
def test_direct_receipt_resume_refuses_unproven_existing_event(monkeypatch, booked_event_id):
    from app.services import receipt_direct_inventory_approval_patch as direct
    proof = Mock(return_value=SimpleNamespace(scalar=lambda: None))

    class Conn:
        def execute(self, statement, params):
            sql = str(statement)
            if "SELECT rs.type" in sql:
                return Rows([{"source_type": "retailer_api", "source_path": "ah"}])
            if "SELECT pil.id" in sql:
                return Rows([{"id": "line", "article_name_raw": "Product",
                              "processing_status": "processed",
                              "processed_event_id": booked_event_id or "missing",
                              "booked_event_id": booked_event_id}])
            if sql.lstrip().startswith("SELECT ie.id"):
                _assert_booked_event_proof_query(statement, params)
                return proof()
            raise AssertionError("An inconsistent event must not be changed")

    resolver = Mock(side_effect=AssertionError("Must not rebook an inconsistent event"))
    monkeypatch.setattr(direct, "resolve_stock_household_article", resolver)
    with pytest.raises(HTTPException) as exc:
        direct._prepare_receipt_batch_for_direct_inventory(
            SimpleNamespace(update_batch_status=Mock()), Conn(), batch_id="batch",
            household_id="house-1", configuration=SimpleNamespace(location_tracking_level="none"),
            store_provider_code="receipt",
        )
    assert exc.value.status_code == 409
    assert "boekt niets dubbel" in exc.value.detail
    proof.assert_called_once_with()
    resolver.assert_not_called()


def test_numbered_mixed_legacy_source_is_not_private_identity_proof():
    conn = FakeConn(mixed=True, receipt_lines=[
        {"matched_article_id": "shared", "raw_label": "Product",
         "barcode": None, "global_product_id": None},
    ])
    assert find_proven_store_sku_household_article_id(
        conn, household_id="house-1", store_provider_code="ah",
        retailer_sku="code-a", article_name="Product",
    ) is None
    assert "other_line.external_article_code" in conn.queries[0][0]


def test_mixed_identity_repair_is_read_only():
    from app.services.receipt_stock_review_service import read_mixed_receipt_article_repair_candidates
    class Conn:
        def execute(self, statement, params):
            if str(statement).lstrip().startswith("WITH source_identities"):
                assert params == {"household_id": "house-1"}
                return Rows([{"article_id": "shared", "distinct_store_sku_count": 2,
                              "event_count": 3, "other_event_count": 1}])
            assert params == {"household_id": "house-1", "article_id": "shared"}
            return Rows()
    result = read_mixed_receipt_article_repair_candidates(Conn(), household_id="house-1")
    assert result[0]["repair_status"] == "allocation_review_required"

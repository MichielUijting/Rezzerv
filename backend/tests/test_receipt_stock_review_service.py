"""Targeted receipt/stock shared-authority tests (no runtime/database mutation)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.services.receipt_stock_review_service import (
    checked_stock_quantity,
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
    def __init__(self, *, memory=None, existing=False, receipt_lines=None):
        self.memory = memory
        self.existing = existing
        self.receipt_lines = receipt_lines or []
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
        if "FROM receipt_table_lines" in sql:
            return Rows(self.receipt_lines)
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
    (1000, "g", 1),
    (3, "onbekend", 3),
    (6, "10 st 5 l", 6),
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


def test_catalog_link_cannot_overwrite_existing_same_name_household_article():
    conn = FakeConn(existing=True)
    module = main()
    module.find_household_article_for_global_product.return_value = None
    assert resolve_stock_household_article(
        conn, main_module=module, household_id="house-1",
        line={"matched_global_product_id": "global-1", "article_name_raw": "Melk"},
        store_provider_code="retailer",
    ) is None
    module.ensure_household_article_for_global_product.assert_not_called()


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

def test_repeated_identical_store_sku_evidence_is_not_truncated_by_receipt_count():
    """Over 100 purchases of ONE proven tuple must not lose the article link.

    The 101-tuple safety cap still guards ambiguous evidence, not how often
    an unchanged physical product was purchased. This uses isolated SQLite
    SQL execution only; PostgreSQL is covered by the PR732 CI authority.
    """
    from sqlalchemy import create_engine, text

    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as conn:
        for ddl in (
            "CREATE TABLE household_articles (id TEXT, household_id TEXT, global_product_id TEXT, status TEXT)",
            "CREATE TABLE receipt_sources (id TEXT, household_id TEXT, type TEXT, source_path TEXT)",
            "CREATE TABLE raw_receipts (id TEXT, household_id TEXT, source_id TEXT, deleted_at TEXT, duplicate_of_raw_receipt_id TEXT)",
            "CREATE TABLE receipt_tables (id TEXT, raw_receipt_id TEXT, household_id TEXT, deleted_at TEXT, purchase_at TEXT)",
            "CREATE TABLE receipt_table_lines (id TEXT, receipt_table_id TEXT, matched_article_id TEXT, raw_label TEXT, corrected_raw_label TEXT, barcode TEXT, external_article_code TEXT, is_deleted BOOLEAN, article_match_status TEXT)",
        ):
            conn.execute(text(ddl))
        conn.execute(text(
            "INSERT INTO household_articles VALUES ('article-1', 'house-1', NULL, 'active')"
        ))
        conn.execute(text(
            "INSERT INTO receipt_sources VALUES ('src', 'house-1', 'retailer_api', 'lidl')"
        ))
        receipts = [dict(id=str(i), owner="house-1") for i in range(125)]
        conn.execute(text(
            "INSERT INTO raw_receipts (id, household_id, source_id) VALUES (:id, :owner, 'src')"
        ), receipts)
        conn.execute(text(
            "INSERT INTO receipt_tables (id, raw_receipt_id, household_id, purchase_at) "
            "VALUES (:id, :id, :owner, '2026-10-01')"
        ), receipts)
        conn.execute(text(
            "INSERT INTO receipt_table_lines "
            "(id, receipt_table_id, matched_article_id, raw_label, external_article_code, is_deleted, article_match_status) "
            "VALUES (:id, :id, 'article-1', 'Crème fraîche 30%', 'sku-123', 0, 'matched')"
        ), receipts)

        def resolve():
            return find_proven_store_sku_household_article_id(
                conn, household_id="house-1", store_provider_code="lidl",
                retailer_sku="sku-123", article_name="Crème fraîche 30%",
            )

        assert resolve() == "article-1"

        # An unconfirmed/pending row cannot serve as the historical SKU proof.
        conn.execute(text(
            "UPDATE receipt_table_lines SET article_match_status='classification_pending'"
        ))
        assert resolve() is None
        conn.execute(text(
            "UPDATE receipt_table_lines SET article_match_status='matched'"
        ))
        assert resolve() == "article-1"

        # Any distinct contradictory original name must still prevent reuse.
        conn.execute(text(
            "UPDATE receipt_table_lines SET raw_label='Crème fraîche 15%' WHERE id='124'"
        ))
        assert resolve() is None
    engine.dispose()

"""Regression gates: never recreate a deleted household identity from a receipt name.

The legacy FastAPI module also owns application startup. Extract only the real
production functions under test from its AST to exercise their branch decisions
without booting Docker, invoking a scheduler or touching user data.
"""
from __future__ import annotations

import ast
import copy
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


MAIN = Path(__file__).resolve().parents[1] / "app" / "main.py"


def production_function(name: str, **dependencies):
    source = ast.parse(MAIN.read_text(encoding="utf-8"))
    matches = [node for node in source.body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
               and node.name == name]
    assert len(matches) == 1, name
    node = copy.deepcopy(matches[0])
    node.decorator_list = []
    helpers = []
    if name in {"ensure_household_article_for_global_product", "set_household_article_global_product_id"}:
        helper = next(n for n in source.body if isinstance(n, ast.FunctionDef)
                      and n.name == "_apply_owned_catalog_consumable")
        helpers.append(copy.deepcopy(helper))
    module = ast.fix_missing_locations(ast.Module(
        body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")],
                             level=0), *helpers, node],
        type_ignores=[],
    ))
    env = {
        "HTTPException": HTTPException,
        "text": lambda statement: statement,
        "uuid": uuid,
        **dependencies,
    }
    exec(compile(module, str(MAIN), "exec"), env)
    return env[name]


def _same_name(value):
    return " ".join(str(value or "").strip().split())


class Scalar:
    def __init__(self, value=None):
        self.value = value

    def scalar(self):
        return self.value


class Mapping:
    def __init__(self, value=None):
        self.value = value

    def mappings(self):
        return self

    def first(self):
        return self.value


class FakeConn:
    def __init__(self, handler, dialect="sqlite"):
        self.handler = handler
        self.dialect = SimpleNamespace(name=dialect)
        self.statements = []

    def execute(self, statement, values=None):
        self.statements.append((str(statement), dict(values or {})))
        return self.handler(str(statement), values or {})


def test_receipt_description_cannot_prove_catalogus_identity():
    lookups = []
    def get_identity(_conn, _value, identity_types=None):
        lookups.append(tuple(identity_types or ()))
        return None
    fn = production_function(
        "find_global_product_match_for_receipt_line",
        normalize_barcode_value=_same_name,
        normalize_identity_lookup_value=_same_name,
        build_retailer_article_identity_value=lambda retailer, article: None,
        get_global_product_row_by_identity=get_identity,
    )
    # Even if a Catalogus product shares this exact name, name alone is not a key.
    assert fn(object(), None, "Rode bieten gekookt", None) is None
    assert fn(object(), None, "Broccoli", "Mijn merk",
              external_article_code="0082904") is None
    assert all("store_sku" not in types for types in lookups)


@pytest.mark.parametrize("status,expected", [
    ("scope_required", None),
    ("conflict", None),
    ("not_found", None),
    ("invalid_gtin", None),
    ("matched", "catalog-validated"),
])
def test_receipt_barcode_requires_scope_aware_active_catalog_identity(status, expected):
    """A Lidl/restricted or conflicting code may not bypass the phase-1 GTIN authority."""
    recognized = []
    queries = []

    def lookup(_conn, *, gtin):
        recognized.append(gtin)
        return {"status": status, "global_product_id": "catalog-validated" if status == "matched" else None}

    def execute(sql, params):
        queries.append((sql, params))
        assert "LOWER(COALESCE(status, 'active')) = 'active'" in sql
        return Mapping({
            "id": "catalog-validated", "primary_gtin": "8718452504435",
            "name": "Catalogusartikel", "brand": None, "category": None,
        })

    fn = production_function(
        "find_global_product_match_for_receipt_line",
        normalize_barcode_value=_same_name,
        resolve_catalog_identity=lookup,
    )
    result = fn(FakeConn(execute), "8718452504435", "Andere kassabonomschrijving")
    assert recognized == ["8718452504435"]
    assert (result or {}).get("id") == expected
    assert len(queries) == (1 if expected else 0)
    if expected:
        assert result["match_method"] == "confirmed:global_gtin"


def test_lidl_restricted_barcode_never_auto_creates_global_catalog_product():
    from app.services.barcode_scope_service import classify_barcode_scope
    fn = production_function(
        "lookup_product_catalog_by_barcode",
        normalize_barcode_value=_same_name,
        classify_barcode_scope=classify_barcode_scope,
    )
    # No database reader/creator may be used for a restricted Lidl code.
    result = fn(object(), "2008234600001", product_name_hint="Lidl product")
    assert result["lookup_status"] == "scope_required"
    assert result["global_product_id"] is None
    assert result["barcode"] == "2008234600001"

    purchase = (MAIN.read_text(encoding="utf-8").split('@app.post("/api/purchases/barcode")', 1)[1]
                .split("@app.", 1)[0])
    assert "if classify_barcode_scope(payload.barcode)['scope'] != 'restricted':" in purchase
    assert purchase.index("if classify_barcode_scope(payload.barcode)['scope'] != 'restricted':") < purchase.index(
        "upsert_product_identity(conn, article_id, 'gtin', payload.barcode"
    )


def test_restricted_household_barcode_does_not_claim_global_identity():
    from app.services.barcode_scope_service import classify_barcode_scope
    calls = []

    def execute(sql, params):
        calls.append(sql)
        if "FROM household_articles" in sql:
            return Mapping({"id": "household-article-1", "global_product_id": None,
                            "barcode": "2008234600001", "naam": "Lidl product"})
        raise AssertionError("Restricted code must never query or create a central product")

    fn = production_function(
        "ensure_household_article_global_product_link",
        normalize_barcode_value=_same_name,
        classify_barcode_scope=classify_barcode_scope,
    )
    assert fn(FakeConn(execute), "household-article-1", "2008234600001") is None
    assert len(calls) == 1


def test_receipt_store_code_is_never_masqueraded_as_gtin_during_sync():
    identity_calls = []
    def execute(sql, values):
        if "FROM purchase_import_lines" in sql:
            return Mapping({
                "id": "line1", "article_name_raw": "Aardappel iets kruimig",
                "brand_raw": None, "external_article_code": "0083242",
                "matched_household_article_id": None,
                "matched_global_product_id": None,
            })
        return Mapping()
    conn = FakeConn(execute)
    def resolve(_conn, *_args, **kwargs):
        identity_calls.append(kwargs)
        return {"matched_global_product_id": None, "matched_household_article_id": None}
    fn = production_function(
        "sync_purchase_import_line_product_links",
        resolve_receipt_line_product_links=resolve,
    )
    result = fn(conn, "line1", "household-1")
    assert result["matched_global_product_id"] is None
    assert len(identity_calls) == 1
    assert identity_calls[0]["barcode"] is None
    assert identity_calls[0]["external_article_code"] == "0083242"


def test_deleted_household_id_cannot_be_recreated_from_inventory_name():
    def execute(sql, _values):
        if "SELECT id FROM household_articles" in sql:
            return Scalar(None)
        raise AssertionError("After missing canonical ID no fallback SQL is permitted")
    conn = FakeConn(execute)
    fn = production_function(
        "resolve_or_create_inventory_household_article",
        normalize_household_article_name=_same_name,
    )
    with pytest.raises(HTTPException) as error:
        fn(conn, household_id="household-1", article_name="Broccoli",
           preferred_household_article_id="deleted-article-id")
    assert error.value.status_code == 409
    assert len(conn.statements) == 1
    assert not any("INSERT" in sql for sql, _ in conn.statements)


def test_deleted_id_with_stale_name_cannot_be_reconstructed_by_article_reference():
    created = []
    inventory_lookups = []

    def reject_name_lookup(*_):
        raise AssertionError("A stale explicit ID may not fall back to a name")

    fn = production_function(
        "resolve_household_article_reference",
        normalize_household_article_name=_same_name,
        get_household_article_row_by_id=lambda *_: None,
        get_inventory_household_article_id_by_id=lambda _conn, household_id, inventory_id:
            inventory_lookups.append((household_id, inventory_id)),
        get_household_article_row_by_name=reject_name_lookup,
        ensure_household_article=lambda *_: created.append(True),
    )
    with pytest.raises(HTTPException) as error:
        fn(object(), "household-1", article_id="deleted-record",
           article_name="Aardappel iets kruimig", create_if_missing=True)
    assert error.value.status_code == 409
    assert inventory_lookups == [("household-1", "deleted-record")]
    assert created == []


def test_deleted_live_alias_cannot_be_recreated():
    created = []
    fn = production_function(
        "resolve_household_article_reference",
        normalize_household_article_name=_same_name,
        get_household_article_row_by_name=lambda *_: None,
        ensure_household_article=lambda *_: created.append(True),
    )
    with pytest.raises(HTTPException) as error:
        fn(object(), "household-1", article_id="live::Broccoli",
           create_if_missing=True)
    assert error.value.status_code == 409
    assert not created


def test_existing_household_article_with_different_product_is_not_reassigned_by_name():
    calls = []
    created = []
    linked = []
    old_article = {"id": "article-old", "global_product_id": "catalog-OTHER"}
    def execute(sql, values):
        calls.append((sql, values))
        if "FROM global_products" in sql:
            return Mapping({
                "id": "catalog-1", "name": "Broccoli", "primary_gtin": None,
                "brand": None, "category": None,
            })
        assert "UPDATE household_articles" in sql
        assert values["id"] == "article-new"
        return Mapping()
    conn = FakeConn(execute)
    def create(_conn, household, name, **kwargs):
        assert household == "household-1"
        assert name == "Broccoli"
        assert kwargs["force_distinct_identity"] is True
        created.append("article-new")
        return "article-new"
    def link(_conn, article, product):
        linked.append((article, product))
        return product
    fn = production_function(
        "ensure_household_article_for_global_product",
        find_household_article_for_global_product=lambda *_: None,
        normalize_household_article_name=_same_name,
        normalize_barcode_value=_same_name,
        get_household_article_row_by_name=lambda *_: old_article,
        ensure_household_article=create,
        infer_consumable_from_name=lambda *_: True,
        get_household_article_row_by_id=lambda _conn, household, article: (
            {"id": article, "global_product_id": None} if
            household == "household-1" and article == "article-new" else None
        ),
        set_household_article_global_product_id=link,
        normalize_optional_text_field=lambda value: value,
    )
    assert fn(conn, "household-1", "catalog-1") == "article-new"
    assert created == ["article-new"]
    assert linked == [("article-new", "catalog-1")]
    assert old_article["global_product_id"] == "catalog-OTHER"
    assert len(calls) == 2

def test_existing_product_is_reused_before_another_household_article_is_created():
    calls = []
    def execute(sql, _values):
        calls.append(sql)
        return Mapping()
    conn = FakeConn(execute, dialect="postgresql")
    fn = production_function(
        "ensure_household_article_for_global_product",
        find_household_article_for_global_product=lambda *_: {"id": "canonical-id"},
    )
    assert fn(conn, "household-1", "catalog-1") == "canonical-id"
    assert len(calls) == 2
    assert "pg_advisory_xact_lock" in calls[0]
    assert "global_product_consumable_decisions" in calls[1]
    assert not any("INSERT INTO" in sql or "UPDATE household_articles" in sql for sql in calls)


def test_canonical_product_barcode_mismatch_rejected_before_insert():
    def execute(sql, _values):
        if "FROM global_products" in sql:
            return Mapping({
                "id": "catalog-1", "name": "Broccoli",
                "primary_gtin": "8712345678906", "brand": None, "category": None,
            })
        raise AssertionError("Mismatch must stop before any mutation")
    conn = FakeConn(execute)
    fn = production_function(
        "ensure_household_article_for_global_product",
        find_household_article_for_global_product=lambda *_: None,
        normalize_household_article_name=_same_name,
        normalize_barcode_value=_same_name,
    )
    with pytest.raises(HTTPException) as error:
        fn(conn, "household-1", "catalog-1", barcode="8712345678901")
    assert error.value.status_code == 409


@pytest.mark.parametrize("resolved_existing", [None, "canonical-article"])
def test_stale_import_match_is_cleared_or_relinked_to_real_household_article(resolved_existing):
    def execute(sql, values):
        if "FROM purchase_import_lines" in sql:
            return Mapping({
                "id": "line1", "article_name_raw": "Broccoli",
                "brand_raw": None, "external_article_code": "0082904",
                "matched_household_article_id": "deleted-article",
                "matched_global_product_id": "catalog-1",
            })
        return Mapping()
    conn = FakeConn(execute)
    def canonical_by_catalog(_conn, household, product):
        assert household == "household-1"
        assert product == "catalog-1"
        return {"id": resolved_existing} if resolved_existing else None
    fn = production_function(
        "sync_purchase_import_line_product_links",
        resolve_household_article_selection_to_id=lambda *_args, **kwargs: None,
        ensure_household_article_global_product_link=lambda *_args:
            (_ for _ in ()).throw(AssertionError("Deleted household IDs must not be used")),
        find_household_article_for_global_product=canonical_by_catalog,
    )
    result = fn(conn, "line1", "household-1")
    assert result["matched_household_article_id"] == resolved_existing
    assert result["matched_global_product_id"] == "catalog-1"
    updates = [params for statement, params in conn.statements
               if "UPDATE purchase_import_lines" in statement]
    assert len(updates) == 1
    assert updates[0]["matched_household_article_id"] == resolved_existing
    assert not any("INSERT INTO household_articles" in sql for sql, _ in conn.statements)


def test_import_create_article_reuses_a_valid_existing_source_and_never_recreates_deleted_id():
    source = MAIN.read_text(encoding="utf-8")
    start = source.index('@app.post("/api/purchase-import-lines/{line_id}/create-article")')
    stop = source.index("\n\n@app.post(", start + 1)
    route = source[start:stop]
    assert "pil.matched_household_article_id, pil.matched_global_product_id" in route
    assert "resolve_household_article_selection_to_id(" in route
    assert "create_if_missing=False" in route
    assert 'if not article_option_id:' in route
    # The canonical ensure authority itself acquires the identity lock and
    # reuses an existing product before allocating another household ID.
    assert "ensure_household_article_for_global_product(" in route
    ensure_start = source.index("def ensure_household_article_for_global_product(")
    ensure_end = source.index("\n\ndef ", ensure_start + 1)
    ensure = source[ensure_start:ensure_end]
    assert ensure.index("find_household_article_for_global_product(") < ensure.index("ensure_household_article(")
    assert "Het bronartikel bestaat niet meer" in route
    assert route.index("if stored_article_id:") < route.index("ensure_household_article(")


def test_competing_catalog_link_does_not_overwrite_and_uses_shared_postgresql_lock():
    def execute(sql, _values):
        if "SELECT household_id, global_product_id FROM household_articles" in sql:
            return Mapping({"household_id": "household-1", "global_product_id": None})
        if "pg_advisory_xact_lock" in sql:
            return Mapping()
        if "FROM household_articles" in sql:
            return Mapping({"id": "already-linked-article"})
        raise AssertionError("Must not UPDATE when another article owns this product")
    conn = FakeConn(execute, dialect="postgresql")
    fn = production_function("set_household_article_global_product_id")
    assert fn(conn, "article-new", "catalog-1") is None
    locks = [params for sql, params in conn.statements if "pg_advisory_xact_lock" in sql]
    assert locks == [{"key": "household_catalog:household-1:catalog-1"}]
    assert not any("UPDATE household_articles" in sql for sql, _ in conn.statements)


@pytest.mark.parametrize("scanned,valid", [
    ("8712345678906", True),
    ("8712345678901", False),
])
def test_reusing_existing_catalog_identity_still_verifies_physical_gtin(scanned, valid):
    def execute(sql, _values):
        if "SELECT primary_gtin FROM global_products" in sql:
            return Mapping({"primary_gtin": "8712345678906"})
        raise AssertionError("No write is allowed when reusing an existing household ID")
    conn = FakeConn(execute)
    fn = production_function(
        "ensure_household_article_for_global_product",
        find_household_article_for_global_product=lambda *_: {
            "id": "canonical-id", "barcode": "8712345678906",
        },
        normalize_barcode_value=_same_name,
    )
    if valid:
        assert fn(conn, "household-1", "catalog-1", barcode=scanned) == "canonical-id"
    else:
        with pytest.raises(HTTPException) as error:
            fn(conn, "household-1", "catalog-1", barcode=scanned)
        assert error.value.status_code == 409
    assert not any("UPDATE" in sql or "INSERT" in sql for sql, _ in conn.statements)


@pytest.mark.parametrize("receipt,stored,expected", [
    ("aardappel iets kruimig", "aardappel iets kruimig", "catalog-1"),
    ("rode bieten gekookt", "aardappel iets kruimig", None),
    ("jonge bladsla", "", None),
])
def test_retailer_receipt_code_only_links_exact_confirmed_description(receipt, stored, expected):
    found = []
    def execute(sql, values):
        found.append((sql, values))
        if "FROM global_products" in sql:
            return Mapping({
                "id": "catalog-1", "primary_gtin": "20847586",
                "name": "Aardappelen", "brand": None, "category": None,
            })
        raise AssertionError("Only a confirmed full receipt identity may fetch the product")
    conn = FakeConn(execute)
    calls = []
    def confirmed(_conn, **kwargs):
        calls.append(kwargs)
        return {"global_product_id": "catalog-1", "receipt_text_normalized": stored}
    fn = production_function(
        "find_global_product_match_for_receipt_line",
        normalize_barcode_value=_same_name,
        get_confirmed_external_article_product_link=confirmed,
        normalize_external_link_receipt_text=lambda value: _same_name(value).lower(),
    )
    result = fn(conn, None, receipt, external_article_code="0083242", retailer_code="lidl")
    assert (result or {}).get("id") == expected
    assert len(calls) == 1
    assert calls[0] == {
        "retailer_code": "lidl", "receipt_text": receipt,
        "external_article_code": "0083242",
    }
    assert len(found) == (1 if expected else 0)
    if expected:
        assert result["match_method"] == "confirmed:retailer_receipt_text_code"

def test_household_zero_browser_fixture_never_substitutes_inventory_id_for_household_article():
    """The real PR253 fixture must seed canonical references before events."""
    source = (MAIN.parent.parent / "tests" / "household_zero_regression_fixture.py").read_text(
        encoding="utf-8"
    )
    start = source.index("def _portable_ensure_regression_inventory_fixture(")
    end = source.index("def _portable_cleanup_regression_inventory_state", start)
    fixture = source[start:end]
    assert "if not household_article_id:" in fixture
    assert "(id, naam, aantal, household_id, household_article_id, space_id" in fixture
    assert "(:id, :naam, 1, :household_id, :household_article_id, :space_id" in fixture
    assert '"household_article_id": household_article_id' in fixture
    assert "article_id=household_article_id," in fixture
    assert "article_id=inventory_id," not in fixture
    assert '"articleId": household_article_id,' in fixture
    assert '"inventoryId": str(inventory_id),' in fixture

"""Automatic consumable classification must preserve unknown versus manual no."""
from __future__ import annotations

import pytest

from app import main as legacy


class _Conn:
    def __init__(self):
        self.writes = []

    def execute(self, query, params=None):
        self.writes.append((str(query), dict(params or {})))
        return self

    def mappings(self):
        return self

    def first(self):
        return {"naam": "Onbekend huishoudartikel", "consumable": None}


@pytest.mark.parametrize(("name", "explicit", "expected"), [
    ("Onbekend huishoudartikel", None, None),
    ("Verse halfvolle melk", None, 1),
    ("Wasmiddel", None, 1),
    ("Wijnglas", None, 0),
    ("Wijnglas", True, 1),
    ("Verse halfvolle melk", False, 0),
    ("Onbekend huishoudartikel", False, 0),
    ("Onbekend huishoudartikel", True, 1),
])
def test_new_household_article_retains_classification_provenance(
    monkeypatch, name, explicit, expected,
):
    monkeypatch.setattr(legacy, "find_existing_household_article_name",
                        lambda conn, household_id, article_name: None)
    monkeypatch.setattr(legacy, "ensure_household_article_global_product_link",
                        lambda conn, article_id: None)
    conn = _Conn()
    article_id = legacy.ensure_household_article(
        conn, "house-1", name, consumable=explicit,
    )
    assert article_id
    inserts = [(sql, args) for sql, args in conn.writes
               if "INSERT INTO household_articles" in sql]
    assert len(inserts) == 1
    assert inserts[0][1]["consumable"] is expected
    assert inserts[0][1]["household_id"] == "house-1"
    origins = [args for sql, args in conn.writes
               if "INSERT INTO household_article_settings" in sql]
    if expected is None:
        assert origins == []
    else:
        import json
        assert len(origins) == 1
        assert json.loads(origins[0]["value"])["kind"] == (
            ("automatic_positive" if expected else "automatic_negative") if explicit is None else "caller_supplied"
        )


def test_catalog_creation_can_keep_a_distinct_same_name_household_identity(monkeypatch):
    def forbid_legacy_name_lookup(*_args):
        pytest.fail("A proven Catalogus identity must never resolve by display name")

    monkeypatch.setattr(legacy, "find_existing_household_article_name",
                        forbid_legacy_name_lookup)
    monkeypatch.setattr(legacy, "ensure_household_article_global_product_link",
                        lambda conn, article_id: None)
    conn = _Conn()
    article_id = legacy.ensure_household_article(
        conn, "house-1", "Melk", force_distinct_identity=True,
    )
    inserts = [args for sql, args in conn.writes if "INSERT INTO household_articles" in sql]
    assert len(inserts) == 1
    assert inserts[0]["id"] == article_id
    assert inserts[0]["naam"] == "Melk"


@pytest.mark.parametrize("matched_ids", [
    [], ["other-1", "other-2"],
])
def test_pr745_name_only_legacy_article_update_fails_closed_when_ambiguous(monkeypatch, matched_ids):
    from fastapi import HTTPException
    from unittest.mock import Mock

    monkeypatch.setattr(legacy, "find_existing_household_article_name",
                        lambda *_: "Melk")
    conn = Mock()
    conn.execute.return_value.scalars.return_value.all.return_value = matched_ids
    with pytest.raises(HTTPException) as error:
        legacy.ensure_household_article(conn, "house-1", "Melk")
    assert error.value.status_code == 409
    assert conn.execute.call_count == 1
    assert "SELECT id FROM household_articles" in str(conn.execute.call_args.args[0])


def test_pr745_single_name_article_is_updated_only_by_its_owned_id(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(legacy, "find_existing_household_article_name",
                        lambda *_: "Melk")
    monkeypatch.setattr(legacy, "ensure_household_article_global_product_link",
                        lambda *_: None)
    conn = Mock()
    conn.execute.return_value.scalars.return_value.all.return_value = ["only-article"]
    assert legacy.ensure_household_article(conn, "house-1", "Melk") == "only-article"
    assert conn.execute.call_count == 2
    update_query, params = conn.execute.call_args.args
    assert "WHERE household_id = :household_id AND id = :article_id" in str(update_query)
    assert params["article_id"] == "only-article"
    assert "lower(trim(naam))" not in str(update_query)


def test_unknown_existing_classification_is_not_persisted_as_manual_false(monkeypatch):
    monkeypatch.setattr(legacy, "infer_consumable_classification", lambda name: None)
    conn = _Conn()
    assert legacy.get_article_consumable_state(
        conn, "house-1", "ha-1", "Onbekend huishoudartikel",
    ) is None  # Unknown must retain tri-state for household automation (14A).
    assert len(conn.writes) == 1
    assert conn.writes[0][0].lstrip().startswith("SELECT")


def test_new_positive_evidence_fills_only_null_not_an_existing_user_decision(monkeypatch):
    monkeypatch.setattr(legacy, "infer_consumable_classification", lambda name: True)
    conn = _Conn()
    conn.rowcount = 1
    assert legacy.get_article_consumable_state(
        conn, "house-1", "ha-1", "Verse halfvolle melk",
    ) is True
    assert len(conn.writes) == 3
    sql, params = conn.writes[1]
    assert "consumable IS NULL" in sql
    assert "SET consumable = :consumable" in sql
    assert params["consumable"] == 1
    assert params["household_id"] == "house-1"


class _Scalars:
    def all(self):
        return []


class _InventoryConn:
    def __init__(self):
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append((str(query), dict(params or {})))
        return self

    def scalars(self):
        return _Scalars()


@pytest.mark.parametrize(("name", "expected"), [
    ("Verse halfvolle melk", 1),
    ("Tandpasta", 1),
    ("Wijnglas", 0),
    ("Onbekend huishoudartikel", None),
])
def test_inventory_created_article_never_persists_unknown_as_nonconsumable(name, expected):
    conn = _InventoryConn()
    article_id = legacy.resolve_or_create_inventory_household_article(
        conn, household_id="house-1", article_name=name,
    )
    assert article_id
    inserts = [(sql, params) for sql, params in conn.calls
               if "INSERT INTO household_articles" in sql]
    assert len(inserts) == 1
    assert inserts[0][1]["consumable"] is expected
    assert inserts[0][1]["household_id"] == "house-1"
    origins = [args for sql, args in conn.calls
               if "INSERT INTO household_article_settings" in sql]
    if expected is None:
        assert origins == []
    else:
        import json
        assert len(origins) == 1
        assert json.loads(origins[0]["value"])["kind"] == (
            "automatic_positive" if expected else "automatic_negative"
        )



class _ArticleScopedConn:
    """Synthetic same-label rows must never share one classification write."""
    def __init__(self, records):
        self.records = records
        self.writes = []

    def execute(self, statement, params=None):
        sql = str(statement)
        args = dict(params or {})
        assert args["household_id"] == "home-1"
        if sql.lstrip().upper().startswith("SELECT"):
            assert "id = :article_id" in sql
            assert "lower(trim(naam))" not in sql
            self.current = self.records.get(args["article_id"])
            return self
        if "INSERT INTO household_article_settings" in sql:
            return self
        assert "UPDATE household_articles" in sql
        assert "id = :article_id" in sql
        assert "consumable IS NULL" in sql
        assert "lower(trim(naam))" not in sql
        self.writes.append(args["article_id"])
        assert self.records[args["article_id"]]["consumable"] is None
        self.records[args["article_id"]]["consumable"] = args["consumable"]
        self.rowcount = 1
        return self

    def mappings(self):
        return self

    def first(self):
        return self.current


def test_same_name_articles_keep_independent_consumable_classification(monkeypatch):
    """Canonical ID, not display name, is the classification authority."""
    monkeypatch.setattr(legacy, "infer_consumable_classification",
                        lambda name: True if "melk" in str(name or "").lower() else None)
    conn = _ArticleScopedConn({
        "auto": {"id": "auto", "naam": "Halfvolle melk", "consumable": None},
        "manual-no": {"id": "manual-no", "naam": "Halfvolle melk", "consumable": 0},
        "manual-yes": {"id": "manual-yes", "naam": "Halfvolle melk", "consumable": 1},
    })
    assert legacy.get_article_consumable_state(conn, "home-1", "auto", "Halfvolle melk") is True
    assert legacy.get_article_consumable_state(conn, "home-1", "manual-no", "Halfvolle melk") is False
    assert legacy.get_article_consumable_state(conn, "home-1", "manual-yes", "Halfvolle melk") is True
    assert conn.writes == ["auto"]
    assert conn.records["manual-no"]["consumable"] == 0
    assert conn.records["manual-yes"]["consumable"] == 1


def test_missing_canonical_article_id_never_falls_back_to_same_name(monkeypatch):
    monkeypatch.setattr(legacy, "infer_consumable_classification",
                        lambda name: True)
    conn = _ArticleScopedConn({
        "owned": {"id": "owned", "naam": "Halfvolle melk", "consumable": 1},
    })
    assert legacy.get_article_consumable_state(
        conn, "home-1", "foreign-or-deleted-id", "Halfvolle melk",
    ) is False
    assert conn.writes == []


def test_legacy_emergency_creation_never_persists_false_for_unknown():
    """The secondary create-if-missing path must follow the same tri-state contract."""
    import inspect
    source = inspect.getsource(legacy.resolve_household_article_reference)
    assert "'consumable': None if resolved_consumable is None else int(resolved_consumable)" in source
    assert "'consumable': 1 if resolved_consumable else 0" not in source


def test_live_unknown_durable_is_persisted_without_overwriting_other_articles():
    conn = _ArticleScopedConn({
        "new": {"id": "new", "naam": "Wijnglas", "consumable": None},
        "manual": {"id": "manual", "naam": "Wijnglas", "consumable": 1},
        "protected": {"id": "protected", "naam": "Wijnglas", "consumable": None, "protected_classification": True},
        "linked": {"id": "linked", "naam": "Wijnglas", "consumable": None, "global_product_id": "g", "active_product_id": "g", "product_name": "Tandpasta"},
        "dangling": {"id": "dangling", "naam": "Wijnglas", "consumable": None, "global_product_id": "missing"},
        "confirmed": {"id": "confirmed", "naam": "Wijnglas", "consumable": None, "confirmed_classification": True},
    })
    assert legacy.get_article_consumable_state(conn, "home-1", "new") is False
    assert legacy.get_article_consumable_state(conn, "home-1", "manual") is True
    assert legacy.get_article_consumable_state(conn, "home-1", "protected") is None
    assert legacy.get_article_consumable_state(conn, "home-1", "linked") is True
    assert legacy.get_article_consumable_state(conn, "home-1", "dangling") is None
    assert legacy.get_article_consumable_state(conn, "home-1", "confirmed") is None
    assert conn.writes == ["new", "linked"]


@pytest.mark.parametrize(("dialect_name", "has_lock"), [("postgresql", True), ("sqlite", False)])
def test_owned_classification_read_locks_only_on_postgresql(dialect_name, has_lock):
    from types import SimpleNamespace
    conn = _Conn()
    conn.dialect = SimpleNamespace(name=dialect_name)
    conn.first = lambda: {"naam": "Wijnglas", "consumable": 0}
    assert legacy.get_article_consumable_state(conn, "house-1", "article-1") is False
    assert len(conn.writes) == 1
    assert ("FOR UPDATE OF ha" in conn.writes[0][0]) is has_lock
    assert conn.writes[0][1] == {"household_id": "house-1", "article_id": "article-1"}

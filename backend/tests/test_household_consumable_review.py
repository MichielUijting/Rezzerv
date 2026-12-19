"""Protection of historical classification decisions and inferred review hints."""
from __future__ import annotations

import json
import pytest

from app.services.household_consumable_review import (
    ReviewConflict, ReviewNotFound, _state,
    list_consumable_review_candidates, record_explicit_consumable_review,
    ORIGIN_KEY, HISTORY_KEY,
)


def test_state_does_not_conflate_unknown_and_explicit_false():
    assert _state(None) == "unknown"
    assert _state(0) == "false"
    assert _state(False) == "false"
    assert _state(True) == "true"


class _Rows:
    def __init__(self, one=None, many=(), scalar=None, rowcount=1):
        self.one, self.many, self.value, self.rowcount = one, many, scalar, rowcount

    def mappings(self):
        return self

    def first(self):
        return self.one

    def all(self):
        return list(self.many)

    def scalar_one(self):
        return self.value


class _ReviewConn:
    def __init__(self, articles, settings=None):
        self.articles = dict(articles)
        self.settings = dict(settings or {})
        self.calls = []

    def execute(self, query, params):
        sql = str(query)
        self.calls.append((sql, dict(params)))
        if "FROM household_articles" in sql and "FOR UPDATE" in sql:
            assert params["household_id"] == "home-1"
            row = self.articles.get(params["article_id"])
            return _Rows(one=row)
        if "FROM household_article_settings" in sql and "FOR UPDATE" in sql:
            key = (params["article_id"], params["setting_key"])
            content = self.settings.get(key)
            return _Rows(one={"setting_value": content} if content is not None else None)
        if "UPDATE household_articles" in sql:
            assert params["household_id"] == "home-1"
            self.articles[params["article_id"]]["consumable"] = params["consumable"]
            return _Rows(rowcount=1)
        if "INSERT INTO household_article_settings" in sql:
            self.settings[(params["article_id"], params["setting_key"])] = params["setting_value"]
            return _Rows(rowcount=1)
        raise AssertionError("Unrecognized SQL: " + sql[:200])


def test_explicit_choice_persists_audit_and_preserves_other_articles():
    conn = _ReviewConn({
        "a": {"id": "a", "consumable": False},
        "b": {"id": "b", "consumable": False},
    })
    result = record_explicit_consumable_review(
        conn, household_id="home-1", article_id="a", actor_id="user-1",
        consumable=True, expected_state="false",
    )
    assert result["status"] == "reviewed"
    assert conn.articles["a"]["consumable"] == 1  # legacy PostgreSQL storage is integer
    assert conn.articles["b"]["consumable"] is False
    assert next(params for sql, params in conn.calls if "UPDATE household_articles" in sql)["consumable"] == 1
    origin = json.loads(conn.settings[("a", ORIGIN_KEY)])
    assert origin["kind"] == "explicit_user"
    assert origin["actor_id"] == "user-1"
    history = json.loads(conn.settings[("a", HISTORY_KEY)])
    assert len(history) == 1
    assert history[0]["old"] is False and history[0]["new"] is True
    result = record_explicit_consumable_review(
        conn, household_id="home-1", article_id="a", actor_id="user-1",
        consumable=True, expected_state="true",
    )
    assert result["status"] == "unchanged"
    assert len(json.loads(conn.settings[("a", HISTORY_KEY)])) == 1


def test_stale_state_fails_before_any_classification_or_setting_write():
    conn = _ReviewConn({"a": {"id": "a", "consumable": False}})
    with pytest.raises(ReviewConflict):
        record_explicit_consumable_review(
            conn, household_id="home-1", article_id="a", actor_id="user-1",
            consumable=True, expected_state="unknown",
        )
    assert not any("UPDATE household_articles" in sql for sql, _ in conn.calls)
    assert not conn.settings


def test_cross_household_article_rejected_without_fallback_by_name():
    conn = _ReviewConn({})
    with pytest.raises(ReviewNotFound):
        record_explicit_consumable_review(
            conn, household_id="home-1", article_id="foreign",
            actor_id="user-1", consumable=True, expected_state="false",
        )
    assert not any("UPDATE household_articles" in sql for sql, _ in conn.calls)


def test_invalid_preexisting_history_refuses_to_erase_evidence():
    conn = _ReviewConn(
        {"a": {"id": "a", "consumable": False}},
        {("a", HISTORY_KEY): "broken-json"},
    )
    with pytest.raises(ReviewConflict):
        record_explicit_consumable_review(
            conn, household_id="home-1", article_id="a", actor_id="user-1",
            consumable=True, expected_state="false",
        )
    assert conn.articles["a"]["consumable"] is False


def test_review_list_preserves_original_values_and_household_filter(monkeypatch):
    class PreviewConn:
        def __init__(self):
            self.statements = []
        def execute(self, statement, params):
            sql = str(statement)
            self.statements.append(sql)
            assert "ha.household_id = :household_id" in sql
            assert "hs.id IS NULL" in sql
            assert "ha.consumable = 0" in sql
            return _Rows(
                scalar=2,
                many=[
                    {"id": "a", "naam": "Melk", "consumable": False},
                    {"id": "b", "naam": "Onbekend", "consumable": None},
                ],
            )
    monkeypatch.setattr(
        "app.services.household_consumable_review.infer_food_consumable_from_seed",
        lambda name: True if name == "Melk" else None,
    )
    conn = PreviewConn()
    result = list_consumable_review_candidates(
        conn, household_id="home-1", limit=10, offset=0,
    )
    assert result["total"] == 2
    assert result["items"][0]["food_hint"] is True
    assert result["items"][1]["consumable"] is None
    assert len(conn.statements) == 2
    assert all(not sql.lstrip().startswith(("UPDATE", "DELETE", "INSERT"))
               for sql in conn.statements)


def test_proven_auto_origin_is_owned_and_cannot_override_explicit_user_choice():
    from app.services.household_consumable_review import record_classification_origin

    class RecordingConnection:
        def __init__(self):
            self.calls = []
        def execute(self, statement, params):
            self.calls.append((str(statement), params))

    conn = RecordingConnection()
    record_classification_origin(
        conn, household_id="home-1", article_id="article-1",
        kind="automatic_positive",
    )
    assert len(conn.calls) == 1
    sql, args = conn.calls[0]
    assert "ha.household_id = :household_id AND ha.id = :article_id" in sql
    assert "ON CONFLICT (household_article_id, setting_key) DO NOTHING" in sql
    assert args["household_id"] == "home-1"
    assert args["key"] == ORIGIN_KEY
    assert json.loads(args["value"])["kind"] == "automatic_positive"


def test_automatic_origin_requires_known_kind():
    from app.services.household_consumable_review import record_classification_origin
    with pytest.raises(ValueError):
        record_classification_origin(
            object(), household_id="home-1", article_id="article-1",
            kind="explicit_user",
        )


def test_catalog_food_fills_unknown_only(monkeypatch):
    from app.services import household_consumable_review as review

    class Result:
        rowcount = 1
        def mappings(self):
            return self
        def all(self):
            return [{"id": "food", "product_name": "Halfvolle melk"},
                    {"id": "other", "product_name": "Koekenpan"}]

    class Conn:
        def __init__(self):
            self.writes = []
        def execute(self, query, params):
            sql = str(query)
            if "SELECT ha.id" in sql:
                assert "ha.consumable IS NULL" in sql
                assert "consumable_review_history" in sql
                return Result()
            self.writes.append(params)
            return Result()

    origin = []
    monkeypatch.setattr(review, "infer_consumable_classification",
                        lambda name: True if name == "Halfvolle melk" else None)
    monkeypatch.setattr(review, "record_classification_origin",
                        lambda conn, **kw: origin.append(kw))
    conn = Conn()
    assert review.fill_unknown_catalog_consumables(conn, household_id="home") == 1
    assert conn.writes == [{"household_id": "home", "article_id": "food", "consumable": 1}]
    assert origin[0]["kind"] == "automatic_positive"


def test_catalog_linked_unknowns_are_prioritized_with_catalog_food_hints(monkeypatch):
    from app.services import household_consumable_review as review

    class PreviewConn:
        def execute(self, statement, params):
            sql = str(statement)
            assert "ha.household_id = :household_id" in sql
            assert "LEFT JOIN global_products gp" in sql
            assert "gp.id = ha.global_product_id" in sql
            assert "gp.status, 'active'" in sql
            if "COUNT(*)" in sql:
                return _Rows(scalar=2)
            assert "CASE WHEN gp.id IS NOT NULL THEN 0 ELSE 1 END" in sql
            return _Rows(many=[
                {
                    "id": "linked", "naam": "Oude prive naam",
                    "consumable": False, "catalog_product_id": "gp-1",
                    "catalog_product_name": "Halfvolle melk",
                },
                {
                    "id": "unknown", "naam": "Onzekere omschrijving",
                    "consumable": None, "catalog_product_id": None,
                    "catalog_product_name": None,
                },
            ])

    monkeypatch.setattr(
        review, "infer_food_consumable_from_seed",
        lambda name: True if name == "Halfvolle melk" else None,
    )
    result = review.list_consumable_review_candidates(
        PreviewConn(), household_id="home-1", limit=10,
    )
    assert result["total"] == 2
    assert result["items"][0]["id"] == "linked"
    assert result["items"][0]["consumable"] is False
    assert result["items"][0]["catalog_linked"] is True
    assert result["items"][0]["food_hint"] is True
    assert result["items"][1]["catalog_linked"] is False
    assert result["items"][1]["food_hint"] is False
    assert result["items"][1]["consumable"] is None


def test_historical_repair_classifies_only_unknown_proven_food_in_one_household(monkeypatch):
    from app.services import household_consumable_review as review

    candidates = [
        {"id": "catalog-food", "global_product_id": "gp-food",
         "active_product_id": "gp-food", "article_name": "Legacy label",
         "product_name": "Kaneel"},
        {"id": "private-food", "global_product_id": None,
         "active_product_id": None, "article_name": "Leverworst",
         "product_name": None},
        {"id": "kitchen-tool", "global_product_id": None,
         "active_product_id": None, "article_name": "Melkopschuimer",
         "product_name": None},
        {"id": "ambiguous", "global_product_id": None,
         "active_product_id": None, "article_name": "AH MINI",
         "product_name": None},
        {"id": "not-exact", "global_product_id": None,
         "active_product_id": None, "article_name": "Fusilli bewaarpot",
         "product_name": None},
        {"id": "inactive-catalog", "global_product_id": "gp-retired",
         "active_product_id": None, "article_name": "Halfvolle melk",
         "product_name": None},
    ]
    class Results:
        def __init__(self, rows=(), count=1):
            self.rows = rows
            self.rowcount = count
        def mappings(self):
            return self
        def all(self):
            return self.rows

    class Conn:
        def __init__(self):
            self.writes = []
            self.read_sql = ""
        def execute(self, query, params):
            sql = str(query)
            assert params["household_id"] == "home-1"
            if "SELECT ha.id" in sql:
                self.read_sql = sql
                return Results(candidates)
            assert "UPDATE household_articles" in sql
            assert "consumable IS NULL" in sql
            self.writes.append(params["article_id"])
            return Results()

    recorded = []
    monkeypatch.setattr(
        review, "record_classification_origin",
        lambda conn, **kw: recorded.append(kw),
    )
    conn = Conn()
    assert review.fill_unknown_catalog_consumables(conn, household_id="home-1") == 3
    assert conn.writes == ["catalog-food", "private-food", "kitchen-tool"]
    assert {item["article_id"]: item["kind"] for item in recorded} == {
        "catalog-food": "automatic_positive", "private-food": "automatic_positive",
        "kitchen-tool": "automatic_negative",
    }
    assert "LEFT JOIN global_products gp" in conn.read_sql
    assert "ha.consumable IS NULL" in conn.read_sql
    assert "consumable_origin" in conn.read_sql
    assert "consumable_review_history" in conn.read_sql
    assert "FOR UPDATE OF ha" in conn.read_sql


def test_confirmed_catalog_reuses_locked_article_without_redundant_read():
    from app.services.household_consumable_review import apply_confirmed_catalog_consumable

    class CatalogConn(_ReviewConn):
        def __init__(self):
            super().__init__({"a": {"id": "a", "consumable": False}})
            self.version = 1
            self.decision = True

        def execute(self, query, params):
            sql = str(query)
            if "JOIN global_product_consumable_decisions d" in sql:
                self.calls.append((sql, dict(params)))
                assert "FOR UPDATE OF ha" in sql
                assert params["household_id"] == "home-1"
                assert params["article_id"] == "a"
                return _Rows(one={
                    **self.articles["a"], "household_id": "home-1",
                    "product_id": "p", "version": self.version,
                    "consumable": self.articles["a"]["consumable"],
                    # The central decision is selected separately from the
                    # household article's own current value.
                    "catalog_consumable": self.decision,
                    "confirmed_by": "reviewer", "confirmed_at": "2026-12-01",
                })
            return super().execute(query, params)

    conn = CatalogConn()
    assert apply_confirmed_catalog_consumable(conn, household_id="home-1", article_id="a")
    assert conn.articles["a"]["consumable"] == 1
    assert not apply_confirmed_catalog_consumable(conn, household_id="home-1", article_id="a")
    assert len(json.loads(conn.settings[("a", HISTORY_KEY)])) == 1
    assert len([sql for sql, _ in conn.calls if "FROM household_articles" in sql and "FOR UPDATE" in sql]) == 2
    conn.version = 2
    conn.decision = False
    assert apply_confirmed_catalog_consumable(conn, household_id="home-1", article_id="a")
    assert conn.articles["a"]["consumable"] == 0
    assert len(json.loads(conn.settings[("a", HISTORY_KEY)])) == 2


def test_automatic_negative_writer_is_guarded_and_idempotent(monkeypatch):
    from app.services import household_consumable_review as review
    class Conn:
        def __init__(self):
            self.params = []
        def execute(self, query, params):
            sql = str(query)
            assert "consumable IS NULL" in sql
            assert "consumable_review_history" in sql
            assert "global_product_consumable_decisions" in sql
            assert "household_id = :household_id AND id = :article_id" in sql
            self.params.append(params)
            return _Rows(rowcount=int(len(self.params) == 1))
    recorded = []
    monkeypatch.setattr(review, "record_classification_origin", lambda conn, **kw: recorded.append(kw))
    conn = Conn()
    assert review.persist_unknown_consumable(conn, household_id="home-1", article_id="a", decision=False)
    assert not review.persist_unknown_consumable(conn, household_id="home-1", article_id="a", decision=False)
    assert conn.params[0]["consumable"] == 0
    assert recorded == [{"household_id": "home-1", "article_id": "a", "kind": "automatic_negative"}]


def test_integral_consumable_quality_separates_safe_candidates_from_review(monkeypatch):
    from app.services import household_consumable_review as review

    base = {"consumable": None, "article_name": "UNKNOWN", "global_product_id": None,
            "active_product_id": None, "product_name": None, "catalog_version": None,
            "origin_present": False, "history_present": False}
    catalog = {"global_product_id": "private-product", "active_product_id": "private-product",
               "catalog_version": 2, "catalog_consumable": 1,
               "catalog_confirmed_by": "private-actor", "catalog_confirmed_at": "date"}
    matching_origin = {"kind": "confirmed_catalog", "global_product_id": "private-product",
                       "catalog_version": 2, "catalog_confirmed_at": "date"}
    rows = [
        dict(base, article_name="SOAP"),
        dict(base, article_name="TOOL"),
        dict(base),
        dict(base, article_name="SOAP", history_present=True),
        dict(base, article_name="SOAP", global_product_id="inactive"),
        dict(base, **catalog),
        dict(base, **catalog, consumable=0),
        dict(base, **catalog, consumable=1),
        dict(base, **catalog, consumable=1, origin_present=True, origin_value=json.dumps(matching_origin)),
        dict(base, consumable=0, origin_present=True, origin_value='{"kind":"explicit_user"}'),
        dict(base, consumable=1, origin_present=True, origin_value='{"kind":"automatic_positive"}'),
        dict(base, consumable=0, origin_present=True, origin_value='{"kind":"automatic_positive"}'),
        dict(base, consumable=1),
        dict(base, origin_present=True, origin_value="invalid"),
    ]

    class Conn:
        def execute(self, query, params):
            sql = str(query).strip()
            assert sql.startswith("SELECT")
            assert "ha.household_id = :household_id" in sql
            assert "MAX(v.version)" in sql
            assert "FOR UPDATE" not in sql
            assert params["household_id"] == "home"
            return _Rows(many=rows)

    monkeypatch.setattr(review, "infer_consumable_classification",
                        lambda name: {"SOAP": True, "TOOL": False}.get(name))
    result = review.read_consumable_quality_evidence(Conn(), household_id="home")
    assert result["active_articles_examined"] == len(rows)
    assert sum(result["evidence_outcome_counts"].values()) == len(rows)
    assert result["classification_counts"] == {"unknown": 7, "yes": 4, "no": 3}
    assert result["evidence_outcome_counts"] == {
        "unknown_safe_automatic_yes": 1, "unknown_safe_automatic_no": 1,
        "unknown_insufficient_taxonomy_evidence": 1, "unknown_protected_history_review": 1,
        "inactive_or_missing_catalog_review": 1, "confirmed_catalog_value_sync_needed": 2,
        "confirmed_catalog_provenance_sync_needed": 1,
        "confirmed_catalog_value_and_origin_match": 1,
        "known_explicit_or_supplied_value_retained": 1, "known_automatic_value_retained": 1,
        "automatic_origin_value_disagreement_review": 1, "known_legacy_origin_unproven": 1,
        "invalid_origin_review": 1,
    }
    assert not result["writes_database"]
    assert "private-product" not in str(result) and "private-actor" not in str(result)
    assert "SOAP" not in str(result)

"""PR745 identity contracts using the existing isolated SQL-stub pattern.

These are cheap unit/source contracts, not database integration evidence.
The normal PostgreSQL authorities remain mandatory.
"""
import ast
import unittest
from pathlib import Path
from typing import Any

APP = Path(__file__).resolve().parents[1] / "app"


def definitions(path, names, env=None):
    nodes = ast.parse(path.read_text(encoding="utf-8")).body
    picked = []
    for node in nodes:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            picked.append(node)
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
            picked.append(node)
    namespace = dict(env or {})
    exec(compile(ast.Module(body=picked, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


class Result:
    def __init__(self, rows=(), scalar=None):
        self.rows = list(rows)
        self.value = scalar

    def scalar(self):
        return self.value

    def mappings(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


def stock(row_id, article_id, name, amount, alias=None, product=None):
    return dict(id=row_id, household_article_id=article_id, artikel=name,
                aantal=amount, household_article_name=alias or name,
                product_name=product or name, locatie="", sublocatie="")


def event(event_id, article, name, quantity, barcode=None):
    return dict(id=event_id, article_id=article, article_name=name,
                location_id=None, location_label="", event_type="purchase",
                quantity=quantity, old_quantity=0, new_quantity=quantity,
                source="store_import", note=None, created_at=None, barcode=barcode,
                article_number=None)


class ReadConnection:
    """Return adversarial fixture results only for the exact expected query."""
    def __init__(self):
        self.calls = []
        self.product_active = True
        self.replay_proven = {"valid"}

    def execute(self, query, params):
        sql = " ".join(str(query).split())
        self.calls.append((sql, params))
        assert sql.startswith("SELECT"), "Read changed data"
        if "FROM purchase_import_lines pil" in sql:
            assert "ie.household_id = b.household_id" in sql
            assert "ha.household_id = b.household_id" in sql
            assert "ha.id = COALESCE(NULLIF(ie.household_article_id, ''), ie.article_id)" in sql
            assert "pil.processing_status = 'processed'" in sql
            assert "other.processed_event_id = ie.id AND other.id <> pil.id" in sql
            assert params["household_id"] == "h"
            return Result(scalar="e1" if params["line_id"] in self.replay_proven else None)
        if "FROM inventory i JOIN household_articles ha" in sql:
            assert "ha.id = i.household_article_id AND ha.household_id = i.household_id" in sql
            assert "i.household_id = :household_id AND i.id = :inventory_id" in sql
            return Result(scalar={"i2":"a"}.get(params["inventory_id"]))
        if "FROM inventory i" in sql:
            assert "i.household_id = :household_id" in sql
            assert "i.household_article_id = :household_article_id" in sql
            assert "lower(trim(i.naam))" not in sql
            assert params == {"household_id":"h","household_article_id":"a"}
            return Result([dict(id=i, article_name=n, quantity=q, household_id="h",
                                space_id=None, sublocation_id=None, space_name="",
                                sublocation_name="", status="active") for i,n,q in
                           (("i1","Melk",2),("i2","Andere snapshot",3))])
        if "FROM inventory_events" in sql:
            assert "household_id = :household_id" in sql
            assert "lower(trim(article_name))" not in sql
            if "SELECT barcode, article_number, source" in sql:
                assert "COALESCE(NULLIF(household_article_id, ''), article_id) = :article_id" in sql
                barcode = {"a":"1234","b":"5678"}[params["article_id"]]
                return Result([dict(barcode=barcode, article_number=None, source="store_import")])
            assert "COALESCE(NULLIF(household_article_id, ''), article_id) = :household_article_id" in sql
            assert params == {"household_id":"h","household_article_id":"a"}
            return Result([event("e1","a","Melk",2),event("e3","a","Andere snapshot",3)])
        if "FROM household_articles ha JOIN global_products gp" in sql:
            assert "COALESCE(gp.status, 'active') = 'active'" in sql
            return Result(scalar="gp-a" if self.product_active else None)
        raise AssertionError("Unexpected query: " + sql)


class TestPR745InventoryIdentity(unittest.TestCase):
    def setUp(self):
        self.conn = ReadConnection()
        self.mobile = definitions(APP / "api/inventory_pagination_routes.py", {
            "_OWNED_ARTICLE_JOIN", "_IDENTITY_SQL", "_DISPLAY_NAME_SQL",
            "_ACTIVE_SQL", "_STOCK_SQL", "_FAST_GROUP_OPTIONS_SQL", "_FAST_PAGE_KEYS_SQL",
            "_fold", "_group_rows", "_project_page",
        }, {"unicodedata": __import__("unicodedata")})
        self.desktop = definitions(APP / "api/inventory_desktop_pagination_routes.py", {
            "_DESKTOP_GROUP_KEY", "_DESKTOP_WHERE", "_GROUPED_SQL",
            "_DESKTOP_COUNT_SQL", "_DESKTOP_PAGE_KEYS_SQL", "_DESKTOP_VISIBLE_ROWS_SQL",
        }, self.mobile)

        def by_id(conn, hh, aid):
            if hh == "h" and aid in {"a","b"}:
                return dict(id=aid, household_id=hh, naam="Melk")
            return None

        def forbidden(*args, **kwargs):
            raise AssertionError("Exact identity must never resolve by name")

        self.detail = definitions(APP / "main.py", {
            "get_inventory_household_article_id_by_id", "resolve_household_article_reference",
            "get_household_article_inventory_rows", "get_household_article_event_rows",
            "get_latest_external_article_link", "read_active_household_catalog_link",
        }, {"text":lambda q:q, "HTTPException":RuntimeError, "get_household_article_row_by_id":by_id,
             "get_household_article_row_by_name":forbidden, "normalize_household_article_name":lambda s:s,
             "normalize_datetime":lambda s:s, "Any":Any})

    def test_equal_names_distinct_ids_and_all_locations(self):
        key = self.mobile["_IDENTITY_SQL"]
        assert key == self.desktop["_DESKTOP_GROUP_KEY"]
        assert "i.naam" not in key
        assert "ha.id IS NOT NULL" in key
        assert "CAST(ha.id AS TEXT)" in key
        for sql in (self.desktop["_GROUPED_SQL"], self.desktop["_DESKTOP_VISIBLE_ROWS_SQL"],
                    self.mobile["_FAST_PAGE_KEYS_SQL"], self.mobile["_FAST_GROUP_OPTIONS_SQL"],
                    self.mobile["_STOCK_SQL"]):
            assert "ha.id = i.household_article_id AND ha.household_id = i.household_id" in sql
            assert "i.household_id = :household_id" in sql
            assert "COALESCE(ha.status, 'active') = 'active'" in sql
        assert "ha.id AS household_article_id" in self.mobile["_STOCK_SQL"]
        assert "ha.id AS household_article_id" in self.desktop["_DESKTOP_VISIBLE_ROWS_SQL"]
        rows = [stock("i1","a","Melk",2,"Eigen naam","Volle melk"),
                stock("i2","a","Andere snapshot",3,"Eigen naam","Volle melk"),
                stock("i3","b","Melk",7),stock("i4",None,"Melk",4),
                stock("i5",None,"Melk",6),stock("i7",None,"Oud",1)]
        groups = self.mobile["_group_rows"](rows)
        a = next(g for g in groups if g["key"]=="household:a")
        assert {r["id"] for r in a["rows"]} == {"i1","i2"}
        assert sum(r["aantal"] for r in a["rows"]) == 5
        assert {g["key"] for g in groups} == {"household:a","household:b","inventory:i4","inventory:i5","inventory:i7"}
        for query in ("volle melk","eigen naam"):
            result = self.mobile["_project_page"](rows,query=query)
            assert result["total"] == 1
            assert {r["id"] for r in result["source_rows"]} == {"i1","i2"}

    def test_detail_and_legacy_inventory_reference_are_exact(self):
        d = self.detail
        c = self.conn
        assert d["resolve_household_article_reference"](c,"h",article_id="i2")["id"] == "a"
        assert d["resolve_household_article_reference"](c,"h",article_id="i5") is None
        assert d["resolve_household_article_reference"](c,"h",article_id="i4") is None
        assert {r["id"] for r in d["get_household_article_inventory_rows"](c,"h","a")} == {"i1","i2"}
        assert {r["id"] for r in d["get_household_article_event_rows"](c,"h","a")} == {"e1","e3"}
        assert d["get_latest_external_article_link"](c,"h","Melk",article_id="a")["barcode"] == "1234"
        assert d["get_latest_external_article_link"](c,"h","Melk",article_id="b")["barcode"] == "5678"

    def test_replay_rejects_missing_foreign_or_mismatched_event(self):
        c = self.conn
        replay = definitions(APP / "services/canonical_inventory_identity_service.py", {
            "require_processed_purchase_import_event",
        }, {"text":lambda x:x, "HTTPException":lambda **kwargs: RuntimeError(kwargs["detail"])})["require_processed_purchase_import_event"]
        replay(c, household_id="h", batch_id="batch", line_id="valid")
        for line in ("wrong", "foreign", "missing", "unowned"):
            with self.assertRaises(RuntimeError):
                replay(c, household_id="h", batch_id="batch", line_id=line)
        c.replay_proven.clear()
        with self.assertRaises(RuntimeError):
            replay(c, household_id="h", batch_id="batch", line_id="valid")

    def test_deleted_catalog_does_not_count_as_active_link(self):
        d = self.detail
        c = self.conn
        assert d["read_active_household_catalog_link"](c,"a") == "gp-a"
        c.product_active = False
        assert d["read_active_household_catalog_link"](c,"a") is None


if __name__ == "__main__":
    unittest.main()

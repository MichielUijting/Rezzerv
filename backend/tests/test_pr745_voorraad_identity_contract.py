"""PR745 inventory identity regression: actual SQL, no application data."""
import ast
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace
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
    def __init__(self, cursor):
        self.cursor = cursor
    def scalar(self):
        row = self.cursor.fetchone()
        return row[0] if row else None
    def mappings(self):
        return self
    def first(self):
        row = self.cursor.fetchone()
        return dict(row) if row else None
    def all(self):
        return [dict(row) for row in self.cursor.fetchall()]

class Connection:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE household_articles(id TEXT, household_id TEXT, naam TEXT, custom_name TEXT, status TEXT, global_product_id TEXT, article_group_id TEXT);
        CREATE TABLE inventory(id TEXT, household_id TEXT, household_article_id TEXT, naam TEXT, aantal INT, status TEXT, space_id TEXT, sublocation_id TEXT, updated_at TEXT, created_at TEXT);
        CREATE TABLE inventory_events(id TEXT, household_id TEXT, household_article_id TEXT, article_id TEXT, article_name TEXT, location_id TEXT, location_label TEXT, event_type TEXT, quantity INT, old_quantity INT, new_quantity INT, source TEXT, note TEXT, created_at TEXT, barcode TEXT, article_number TEXT);
        CREATE TABLE spaces(id TEXT, naam TEXT);
        CREATE TABLE sublocations(id TEXT, naam TEXT);
        CREATE TABLE article_groups(id TEXT, household_id TEXT, name TEXT);
        CREATE TABLE global_products(id TEXT, name TEXT, status TEXT);
        INSERT INTO household_articles VALUES
        ('a','h','Melk','Eigen naam','active','gp-a',NULL),
        ('b','h','Melk',NULL,'active',NULL,NULL),
        ('f','other','Melk','Geheim','active',NULL,NULL),
        ('d','h','Oud',NULL,'archived',NULL,NULL);
        INSERT INTO global_products VALUES ('gp-a','Volle melk','active');
        INSERT INTO inventory VALUES
        ('i1','h','a','Melk',2,'active',NULL,NULL,NULL,NULL),
        ('i2','h','a','Andere snapshot',3,'active',NULL,NULL,NULL,NULL),
        ('i3','h','b','Melk',7,'active',NULL,NULL,NULL,NULL),
        ('i4','h','missing','Melk',4,'active',NULL,NULL,NULL,NULL),
        ('i5','h','f','Melk',6,'active',NULL,NULL,NULL,NULL),
        ('i6','other','f','Melk',99,'active',NULL,NULL,NULL,NULL),
        ('i7','h','d','Oud',1,'active',NULL,NULL,NULL,NULL),
        ('i8','h','b','Melk',0,'active',NULL,NULL,NULL,NULL);
        INSERT INTO inventory_events VALUES
        ('e1','h','a','a','Melk',NULL,NULL,'purchase',2,0,2,'store_import',NULL,'2026-01-01','1234',NULL),
        ('e2','h','b','a','Melk',NULL,NULL,'purchase',7,0,7,'store_import',NULL,'2026-01-02','5678',NULL),
        ('e3','h',NULL,'a','Andere snapshot',NULL,NULL,'purchase',3,2,5,'store_import',NULL,'2026-01-03',NULL,NULL),
        ('e4','other','a','a','Melk',NULL,NULL,'purchase',99,0,99,'store_import',NULL,'2026-01-04','9999',NULL);
        """)
    def execute(self, query, params):
        assert str(query).lstrip().upper().startswith(("SELECT", "WITH")), "Read changed data"
        return Result(self.db.execute(query, params))

class TestPR745InventoryIdentity(unittest.TestCase):
    def setUp(self):
        self.conn = Connection()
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
            row = conn.execute("SELECT * FROM household_articles WHERE household_id=:hh AND id=:aid", {"hh":hh,"aid":aid}).first()
            return row
        def forbidden(*args, **kwargs):
            raise AssertionError("Exact identity must never resolve by name")
        self.detail = definitions(APP / "main.py", {
            "get_inventory_household_article_id_by_id", "resolve_household_article_reference",
            "get_household_article_inventory_rows", "get_household_article_event_rows",
            "get_latest_external_article_link", "read_active_household_catalog_link",
        }, {"text":lambda q:q, "HTTPException": RuntimeError, "get_household_article_row_by_id":by_id,
             "get_household_article_row_by_name":forbidden, "normalize_household_article_name":lambda s:s,
             "normalize_datetime":lambda s:s, "Any":Any})

    def test_equal_names_distinct_ids_and_all_locations(self):
        params={"household_id":"h","page_size":10,"offset":0}
        total=self.conn.execute(self.desktop["_DESKTOP_COUNT_SQL"],params).scalar()
        assert total == 5
        keys={r["group_key"] for r in self.conn.execute(self.desktop["_DESKTOP_PAGE_KEYS_SQL"],params).all()}
        mobile_keys={r["identity_key"] for r in self.conn.execute(self.mobile["_FAST_PAGE_KEYS_SQL"],params).all()}
        assert keys == mobile_keys == {"household:a","household:b","inventory:i4","inventory:i5","inventory:i7"}
        rows=self.conn.execute(self.mobile["_STOCK_SQL"],params).all()
        groups=self.mobile["_group_rows"](rows)
        a=next(g for g in groups if g["key"]=="household:a")
        assert {r["id"] for r in a["rows"]} == {"i1","i2"}
        assert sum(r["aantal"] for r in a["rows"]) == 5
        assert all(r["household_article_id"] is None for r in rows if r["id"] in {"i4","i5","i7"})
        assert all(r["household_article_name"] != "Geheim" for r in rows)
        # Exact Catalogus name and household alias searches happen before slicing.
        for query in ("volle melk","eigen naam"):
            result=self.mobile["_project_page"](rows,query=query)
            assert result["total"] == 1
            assert {r["id"] for r in result["source_rows"]} == {"i1","i2"}

    def test_detail_and_legacy_inventory_reference_are_exact(self):
        d=self.detail;c=self.conn
        assert d["resolve_household_article_reference"](c,"h",article_id="i2")["id"] == "a"
        assert d["resolve_household_article_reference"](c,"h",article_id="i5") is None
        assert d["resolve_household_article_reference"](c,"h",article_id="i4") is None
        inv=d["get_household_article_inventory_rows"](c,"h","a")
        assert {r["id"] for r in inv} == {"i1","i2"}
        events=d["get_household_article_event_rows"](c,"h","a")
        assert {r["id"] for r in events} == {"e1","e3"}
        assert d["get_latest_external_article_link"](c,"h","Melk",article_id="a")["barcode"] == "1234"
        assert d["get_latest_external_article_link"](c,"h","Melk",article_id="b")["barcode"] == "5678"

    def test_replay_rejects_missing_foreign_or_mismatched_event(self):
        c = self.conn
        c.db.executescript("""
            CREATE TABLE purchase_import_batches(id TEXT, household_id TEXT);
            CREATE TABLE purchase_import_lines(id TEXT, batch_id TEXT, matched_household_article_id TEXT,
                processed_event_id TEXT, processing_status TEXT);
            INSERT INTO purchase_import_batches VALUES ('batch','h');
            INSERT INTO purchase_import_lines VALUES ('valid','batch','a','e1','processed'),
              ('wrong','batch','a','e2','processed'),
              ('foreign','batch','a','e4','processed'),
              ('missing','batch','a','missing','processed'),
              ('unowned','batch','f','e3','processed');
        """)
        replay=definitions(APP / "services/canonical_inventory_identity_service.py", {
            "require_processed_purchase_import_event",
        }, {"text":lambda x:x, "HTTPException":lambda **kwargs: RuntimeError(kwargs["detail"])})["require_processed_purchase_import_event"]
        replay(c, household_id="h", batch_id="batch", line_id="valid")
        for line in ("wrong", "foreign", "missing", "unowned"):
            with self.assertRaises(RuntimeError):
                replay(c, household_id="h", batch_id="batch", line_id=line)
        c.db.execute("INSERT INTO purchase_import_lines VALUES ('duplicate','batch','a','e1','processed')")
        with self.assertRaises(RuntimeError):
            replay(c, household_id="h", batch_id="batch", line_id="valid")

    def test_deleted_catalog_does_not_count_as_active_link(self):
        d=self.detail;c=self.conn
        assert d["read_active_household_catalog_link"](c,"a") == "gp-a"
        c.db.execute("UPDATE global_products SET status='deleted' WHERE id='gp-a'")
        assert d["read_active_household_catalog_link"](c,"a") is None
        assert c.db.execute("SELECT status FROM global_products").fetchone()[0] == "deleted"

if __name__ == "__main__":
    unittest.main()

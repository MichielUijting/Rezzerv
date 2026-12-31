"""Real PostgreSQL contract for exact Superuser barcode conflict correction.

Runs ONLY on a deliberately isolated *_identity_test database. Temporary tables
shadow the application schema. Always rolls back, never touches actual user data.
"""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.services.ed2_barcode_conflict_resolution_service import (
    confirm_barcode_conflict_resolution, preview_barcode_conflict_resolution,
)

SOURCE = {
    "retailer_code": "Albert Heijn",
    "receipt_text": "RISOTTORIJST",
    "external_article_code": "24827",
}
ID = "receipt-table-line:risotto"
CATALOG = "8712345678906"
MANUAL = "8722800072026"
NEW = "8711111111111"


@pytest.fixture
def isolated_pg():
    url = os.environ.get("INHUIS_IDENTITY_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("Only isolated PostgreSQL identity database is permitted")
    parsed = make_url(url)
    if (parsed.get_backend_name() != "postgresql"
            or not str(parsed.database or "").endswith("_identity_test")):
        raise RuntimeError("No production or operator database may be used in this test")
    engine = create_engine(url)
    conn = engine.connect()
    try:
        ddl = [
            """CREATE TEMP TABLE global_products (
                id TEXT PRIMARY KEY, name TEXT, status TEXT,
                primary_gtin TEXT, brand TEXT, variant TEXT, category TEXT,
                size_value NUMERIC, size_unit TEXT, product_fingerprint TEXT,
                source TEXT, created_at TIMESTAMP, updated_at TIMESTAMP
            )""",
            """CREATE TEMP TABLE product_identities (
                id TEXT, household_article_id TEXT, global_product_id TEXT,
                identity_type TEXT, identity_value TEXT, source TEXT,
                confidence_score NUMERIC, is_primary BOOLEAN,
                created_at TIMESTAMP, updated_at TIMESTAMP
            )""",
            """CREATE TEMP TABLE ed2_manual_barcodes (
                retailer_code TEXT, receipt_text_normalized TEXT,
                external_article_code TEXT, gtin TEXT,
                barcode_scope TEXT, global_product_id TEXT,
                confirmed_by TEXT, confirmed_at TIMESTAMP,
                created_at TIMESTAMP, updated_at TIMESTAMP
            )""",
            """CREATE TEMP TABLE external_article_product_links (
                id TEXT, retailer_code TEXT, receipt_text_normalized TEXT,
                external_article_code TEXT, global_product_id TEXT,
                status TEXT, confirmed_by TEXT, confirmed_at TIMESTAMP,
                source_candidate_id TEXT, created_at TIMESTAMP,
                updated_at TIMESTAMP
            )""",
            """CREATE TEMP TABLE receipt_tables (
                id TEXT, household_id TEXT, store_chain TEXT,
                store_name TEXT, deleted_at TIMESTAMP
            )""",
            """CREATE TEMP TABLE receipt_table_lines (
                id TEXT, receipt_table_id TEXT, external_article_code TEXT,
                corrected_raw_label TEXT, normalized_label TEXT, raw_label TEXT,
                is_deleted BOOLEAN
            )""",
            """CREATE TEMP TABLE household_articles (
                id TEXT, household_id TEXT, global_product_id TEXT
            )""",
            """CREATE TEMP TABLE inventory (
                id TEXT, household_id TEXT, household_article_id TEXT,
                quantity NUMERIC
            )""",
            """CREATE TEMP TABLE auth_audit_log (
                id TEXT, actor_user_id TEXT, actor_type TEXT,
                household_id TEXT, support_session_id TEXT,
                action TEXT, object_type TEXT, object_id TEXT,
                old_value TEXT, new_value TEXT, reason TEXT,
                ticket_reference TEXT, created_at TEXT
            )""",
        ]
        for statement in ddl:
            conn.execute(text(statement))
        for id_, name, gtin in [
            ("catalog", "RISOTTO", CATALOG),
            ("manual", "RISOTTORIJST", MANUAL),
            ("other", "Risotto alternatieve GTIN", NEW),
        ]:
            conn.execute(text("""
                INSERT INTO global_products(id,name,status,primary_gtin)
                VALUES (:id,:name,'active',:gtin)
            """), {"id": id_, "name": name, "gtin": gtin})
            conn.execute(text("""
                INSERT INTO product_identities
                    (id,household_article_id,global_product_id,identity_type,identity_value)
                VALUES (:id,'',:product,'gtin',:value)
            """), {"id": "pi-" + id_, "product": id_, "value": gtin})
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (id,retailer_code,receipt_text_normalized,external_article_code,
                 global_product_id,status,confirmed_by,confirmed_at,created_at,updated_at)
            VALUES ('central','ah','risottorijst','24827',
                    'catalog','confirmed','historical',CURRENT_TIMESTAMP,
                    CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """))
        conn.execute(text("""
            INSERT INTO ed2_manual_barcodes
                (retailer_code,receipt_text_normalized,external_article_code,gtin,
                 barcode_scope,global_product_id,confirmed_by,confirmed_at,
                 created_at,updated_at)
            VALUES ('ah','risottorijst','24827',:gtin,
                    'global_candidate','manual','superuser',CURRENT_TIMESTAMP,
                    CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """), {"gtin": MANUAL})
        conn.execute(text("""
            INSERT INTO receipt_tables VALUES
              ('r1','h1','Albert Heijn','AH',NULL),
              ('r2','h2','Albert Heijn','AH',NULL)
        """))
        conn.execute(text("""
            INSERT INTO receipt_table_lines VALUES
              ('l1','r1','24827',NULL,NULL,'RISOTTORIJST',FALSE),
              ('l2','r2','24827',NULL,NULL,'RISOTTORIJST',FALSE)
        """))
        conn.execute(text("""
            INSERT INTO household_articles VALUES
              ('a1','h1','catalog'), ('a2','h2','manual')
        """))
        conn.execute(text("""
            INSERT INTO inventory VALUES
              ('i1','h1','a1',3), ('i2','h2','a2',5)
        """))
        yield conn
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def _rows(conn, table, order):
    return conn.execute(text("SELECT * FROM " + table + " ORDER BY " + order)).all()


@pytest.mark.parametrize("mode,other,expected,product", [
    ("keep_catalog", "", CATALOG, "catalog"),
    ("keep_manual", "", MANUAL, "manual"),
    ("use_other", NEW, NEW, "other"),
])
def test_postgresql_conflict_correction_is_atomic_and_preserves_household_data(
        isolated_pg, mode, other, expected, product):
    conn = isolated_pg
    protected = {
        table: _rows(conn, table, order)
        for table, order in [
            ("global_products", "id"),
            ("product_identities", "id"),
            ("receipt_tables", "id"),
            ("receipt_table_lines", "id"),
            ("household_articles", "id"),
            ("inventory", "id"),
        ]
    }
    pre = preview_barcode_conflict_resolution(
        conn, source=SOURCE, receipt_item_id=ID, mode=mode, new_gtin=other,
    )
    assert pre["can_confirm"] is True, pre
    assert pre["catalog_gtin"] == CATALOG and pre["old_manual_gtin"] == MANUAL
    assert conn.execute(text("SELECT COUNT(*) FROM auth_audit_log")).scalar_one() == 0
    after = confirm_barcode_conflict_resolution(
        conn, source=SOURCE, receipt_item_id=ID, mode=mode, new_gtin=other,
        preview_fingerprint=pre["preview_fingerprint"], actor_user_id="platform-superuser",
    )
    assert after == {
        "corrected": True, "mode": mode, "gtin": expected,
        "global_product_id": product, "receipt_changes": 0,
        "household_changes": 0, "stock_changes": 0,
    }
    central = conn.execute(text("""
        SELECT status FROM external_article_product_links WHERE id = 'central'
    """)).scalar_one()
    assert central == ("confirmed" if mode == "keep_catalog" else "inactive")
    saved = conn.execute(text("""
        SELECT gtin, global_product_id FROM ed2_manual_barcodes
    """)).all()
    assert saved == ([] if mode == "keep_catalog" else [(expected, product)])
    for table, order in [
        ("global_products", "id"), ("product_identities", "id"),
        ("receipt_tables", "id"), ("receipt_table_lines", "id"),
        ("household_articles", "id"), ("inventory", "id"),
    ]:
        assert _rows(conn, table, order) == protected[table]
    logs = conn.execute(text("""
        SELECT actor_type, action FROM auth_audit_log
    """)).all()
    assert logs == [("platform_user", "catalog.ed2.barcode_conflict.resolved")]
    with pytest.raises(ValueError):
        confirm_barcode_conflict_resolution(
            conn, source=SOURCE, receipt_item_id=ID, mode=mode, new_gtin=other,
            preview_fingerprint=pre["preview_fingerprint"],
            actor_user_id="platform-superuser",
        )


def test_other_household_same_code_different_receipt_name_blocks_reassignment(isolated_pg):
    conn = isolated_pg
    conn.execute(text("""
        UPDATE receipt_table_lines SET raw_label = 'AH ANDERE RIJST'
        WHERE id = 'l2'
    """))
    before_link = _rows(conn, "external_article_product_links", "id")
    before_manual = _rows(conn, "ed2_manual_barcodes", "retailer_code")
    pre = preview_barcode_conflict_resolution(
        conn, source=SOURCE, receipt_item_id=ID, mode="keep_manual",
    )
    assert not pre["can_confirm"]
    assert any("andere artikelnamen" in z for z in pre["blocked_reasons"])
    with pytest.raises(ValueError, match="Correctie"):
        confirm_barcode_conflict_resolution(
            conn, source=SOURCE, receipt_item_id=ID, mode="keep_manual",
            new_gtin="", preview_fingerprint=pre["preview_fingerprint"],
            actor_user_id="platform-superuser",
        )
    assert _rows(conn, "external_article_product_links", "id") == before_link
    assert _rows(conn, "ed2_manual_barcodes", "retailer_code") == before_manual
    assert conn.execute(text("SELECT COUNT(*) FROM auth_audit_log")).scalar_one() == 0


@pytest.mark.parametrize("count,total", [("1", 330), ("6", 1980), ("12", 3960)])
def test_sale_package_confirmation_preserves_all_existing_receipt_identity_and_inventory(isolated_pg, count, total):
    from app.services.catalog_sale_package_service import (
        SalePackageConfirmation, catalog_package_summary, confirm_catalog_sale_package,
    )
    from app.services.package_content_service import normalized_total
    from app.services.almost_out_group_service import content
    conn = isolated_pg
    conn.execute(text("ALTER TABLE global_products ADD COLUMN sale_package_json TEXT"))
    conn.execute(text("ALTER TABLE receipt_table_lines ADD COLUMN quantity NUMERIC"))
    conn.execute(text("UPDATE receipt_table_lines SET quantity = 2"))
    protected_tables = [("product_identities", "id"), ("receipt_tables", "id"),
                        ("receipt_table_lines", "id"), ("household_articles", "id"),
                        ("inventory", "id"), ("ed2_manual_barcodes", "retailer_code"),
                        ("external_article_product_links", "id")]
    before = {table: _rows(conn, table, order) for table, order in protected_tables}
    before_products = conn.execute(text(
        "SELECT id, primary_gtin, name FROM global_products ORDER BY id"
    )).all()
    def confirm(n, amount="330", unit="ml", code=CATALOG):
        return confirm_catalog_sale_package(conn, product_id="catalog", gtin=code,
            composition=SalePackageConfirmation(units_per_pack=n, amount_per_unit=amount, unit=unit),
            actor_id="platform-superuser", source="verified_test")
    info = confirm(count)
    assert info["state"] == "confirmed" and int(info["total"]) == total
    row = conn.execute(text("SELECT * FROM global_products WHERE id='catalog'")).mappings().one()
    assert catalog_package_summary(row) == info
    assert normalized_total(row["size_value"], row["size_unit"]) == ("volume", total)
    assert content(row["size_value"], row["size_unit"]) == (total / 1000, "l")
    assert 2 * total == 2 * normalized_total(row["size_value"], row["size_unit"])[1]
    assert confirm(count, "0.330", "l") == info  # equivalent, no new audit
    with pytest.raises(ValueError):
        confirm("12" if count != "12" else "1")
    with pytest.raises(ValueError):
        confirm(count, code=MANUAL)
    assert _rows(conn, "auth_audit_log", "id")[0].action == "catalog.sale_package.confirmed"
    assert len(_rows(conn, "auth_audit_log", "id")) == 1
    for table, order in protected_tables:
        assert _rows(conn, table, order) == before[table]
    assert conn.execute(text("SELECT id, primary_gtin, name FROM global_products ORDER BY id")).all() == before_products


def test_sale_package_cannot_replace_different_legacy_total(isolated_pg):
    from app.services.catalog_sale_package_service import SalePackageConfirmation, confirm_catalog_sale_package
    conn = isolated_pg
    conn.execute(text("ALTER TABLE global_products ADD COLUMN sale_package_json TEXT"))
    conn.execute(text("UPDATE global_products SET size_value=500, size_unit='ml' WHERE id='catalog'"))
    before = _rows(conn, "global_products", "id")
    with pytest.raises(ValueError, match="totale inhoud"):
        confirm_catalog_sale_package(conn, product_id="catalog", gtin=CATALOG,
            composition=SalePackageConfirmation(units_per_pack="6", amount_per_unit="330", unit="ml"),
            actor_id="platform-superuser", source="verified_test")
    assert _rows(conn, "global_products", "id") == before
    assert not _rows(conn, "auth_audit_log", "id")


def test_confirmed_component_sale_pack_keeps_gtin_and_historical_quantities_separate(isolated_pg):
    from app.services.catalog_sale_package_service import (
        ComponentSalePackageConfirmation, confirm_component_sale_package, catalog_package_summary,
    )
    from app.services.proven_exact_receipt_name_service import confirm_component_package_receipt
    conn = isolated_pg
    conn.execute(text("ALTER TABLE global_products ADD COLUMN sale_package_json TEXT"))
    conn.execute(text("ALTER TABLE global_products ADD COLUMN sale_package_component_id TEXT"))
    conn.execute(text("""CREATE TEMP TABLE ed2_receipt_family_links (
        retailer_code TEXT, receipt_text_normalized TEXT, external_article_code TEXT,
        global_product_id TEXT, match_mode TEXT, confirmed_by TEXT, confirmed_at TIMESTAMP,
        PRIMARY KEY (retailer_code, receipt_text_normalized, external_article_code)
    )"""))
    preserved = {table: _rows(conn, table, order) for table, order in (
        ("receipt_table_lines", "id"), ("household_articles", "id"), ("inventory", "id"),
        ("external_article_product_links", "id"), ("ed2_manual_barcodes", "retailer_code"))}
    def confirm(count, number, name="Test drank", amount="300"):
        data = ComponentSalePackageConfirmation(component_gtin="8712000057428", component_name=name,
            units_per_pack=str(count), amount_per_unit=amount, unit="ml")
        result = confirm_component_sale_package(conn, composition=data, actor_id="superuser", source="test")
        confirm_component_package_receipt(conn, source={"retailer_code": "ah", "receipt_text": "DRANK " + number,
            "external_article_code": number}, product_id=result["global_product_id"], actor_id="superuser")
        return result
    six = confirm(6, "111")
    twelve = confirm(12, "222")
    again = confirm(6, "333")
    assert six["component_product_id"] == twelve["component_product_id"]
    assert six["global_product_id"] != twelve["global_product_id"]
    assert again["global_product_id"] == six["global_product_id"]
    assert again["catalog_product_created"] is False
    rows = conn.execute(text("SELECT * FROM global_products WHERE sale_package_component_id=:id ORDER BY size_value"),
                        {"id": six["component_product_id"]}).mappings().all()
    assert [r["size_value"] for r in rows] == [1800, 3600]
    assert all(r["primary_gtin"] is None and catalog_package_summary(r)["state"] == "confirmed" for r in rows)
    assert conn.execute(text("SELECT count(*) FROM global_products WHERE primary_gtin='8712000057428'")).scalar_one() == 1
    assert conn.execute(text("SELECT count(*) FROM product_identities WHERE identity_value='8712000057428'")).scalar_one() == 1
    with pytest.raises(ValueError), conn.begin_nested():
        confirm(6, "444", amount="330")
    for table, order in (("receipt_table_lines", "id"), ("household_articles", "id"), ("inventory", "id"),
                         ("external_article_product_links", "id"), ("ed2_manual_barcodes", "retailer_code")):
        assert _rows(conn, table, order) == preserved[table]
    assert conn.execute(text("SELECT count(*) FROM ed2_receipt_family_links")).scalar_one() == 3

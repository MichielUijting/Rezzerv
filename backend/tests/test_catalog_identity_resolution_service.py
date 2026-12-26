"""Catalogus identity must be exact, unique and classification-independent."""
import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.services.catalog_identity_resolution_service import resolve_catalog_identity


def _conn():
    url = os.environ.get("INHUIS_IDENTITY_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("Dedicated PostgreSQL identity test database not configured")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or not (parsed.database or "").endswith("_identity_test"):
        raise RuntimeError("Refusing non-isolated identity test database")
    engine = create_engine(url)
    conn = engine.connect()
    conn.execute(text("CREATE TEMP TABLE global_products (id TEXT PRIMARY KEY, primary_gtin TEXT, status TEXT, name TEXT)"))
    conn.execute(text("CREATE TEMP TABLE product_identities (id TEXT, global_product_id TEXT, identity_type TEXT, identity_value TEXT)"))
    conn.execute(text("CREATE TEMP TABLE external_article_product_links (global_product_id TEXT, retailer_code TEXT, external_article_code TEXT, status TEXT, confirmed_by TEXT DEFAULT NULL, id TEXT, receipt_text_normalized TEXT, confirmed_at TIMESTAMP, source_candidate_id TEXT, created_at TIMESTAMP, updated_at TIMESTAMP)"))
    conn.execute(text("INSERT INTO global_products (id, primary_gtin, status) VALUES ('p1', '8712345678906', 'active'), ('p2', NULL, 'active'), ('p3', NULL, 'inactive')"))
    return engine, conn


def test_confirmed_store_code_matches_without_classification():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p1','lidl','abc-123','confirmed')"))
        result = resolve_catalog_identity(conn, retailer_code="Lidl", external_article_code="ABC-123")
        assert result["status"] == "matched", result
        assert result["global_product_id"] == "p1"
    finally:
        conn.close()
        engine.dispose()


def test_pending_classification_is_not_confirmation():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p1','lidl','abc-123','classification_pending')"))
        assert resolve_catalog_identity(conn, retailer_code="lidl", external_article_code="ABC-123")["status"] == "not_found"
    finally:
        conn.close()
        engine.dispose()


def test_ambiguous_code_fails_closed():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p1','lidl','abc-123','confirmed')"))
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p2','lidl','abc-123','confirmed')"))
        assert resolve_catalog_identity(conn, retailer_code="lidl", external_article_code="ABC-123")["status"] == "conflict"
    finally:
        conn.close()
        engine.dispose()


def test_same_code_in_other_shop_does_not_match():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p1','lidl','abc-123','confirmed')"))
        assert resolve_catalog_identity(conn, retailer_code="jumbo", external_article_code="ABC-123")["status"] == "not_found"
        assert resolve_catalog_identity(conn, external_article_code="ABC-123")["status"] == "retailer_required"
    finally:
        conn.close()
        engine.dispose()


def test_gtin_and_retailer_identity_must_agree():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p2','lidl','abc-123','confirmed')"))
        result = resolve_catalog_identity(conn, gtin="8712345678906", retailer_code="lidl", external_article_code="ABC-123")
        assert result["status"] == "conflict", result
        assert result["global_product_id"] is None
    finally:
        conn.close()
        engine.dispose()


def test_inactive_products_are_not_candidates():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO external_article_product_links (global_product_id,retailer_code,external_article_code,status) VALUES ('p3','lidl','abc-123','confirmed')"))
        assert resolve_catalog_identity(conn, retailer_code="lidl", external_article_code="ABC-123")["status"] == "not_found"
    finally:
        conn.close()
        engine.dispose()


def test_unknown_or_invalid_gtin_cannot_be_assigned():
    engine, conn = _conn()
    try:
        assert resolve_catalog_identity(conn, gtin="0000")["status"] == "invalid_gtin"
        assert resolve_catalog_identity(conn)["status"] == "no_identity"
    finally:
        conn.close()
        engine.dispose()


def test_user_confirmed_identity_can_be_pending_classification():
    engine, conn = _conn()
    try:
        conn.execute(text("INSERT INTO product_identities VALUES ('i1','p1','gtin','8712345678906')"))
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status,confirmed_by)
            VALUES ('p1','lidl','abc-123','classification_pending','external_databases_off_pending_gpc')
        """))
        result = resolve_catalog_identity(conn, retailer_code="lidl", external_article_code="ABC-123")
        assert result["status"] == "matched", result
        assert result["global_product_id"] == "p1"
    finally:
        conn.close()
        engine.dispose()


def test_scanned_gtin_confirmation_creates_idempotent_store_identity_without_classification():
    from app.services.catalog_identity_confirmation_service import (
        confirm_scanned_retailer_identity,
    )
    engine, conn = _conn()
    try:
        result = confirm_scanned_retailer_identity(
            conn, retailer_code="Lidl", external_article_code="0082346",
            scanned_gtin="8712345678906", confirmed_by="authenticated-user-test",
        )
        assert result["status"] == "confirmed", result
        assert result["changes"] == 1
        assert resolve_catalog_identity(conn, retailer_code="lidl",
                                        external_article_code="0082346")["global_product_id"] == "p1"
        again = confirm_scanned_retailer_identity(
            conn, retailer_code="Lidl", external_article_code="0082346",
            scanned_gtin="8712345678906", confirmed_by="authenticated-user-test",
        )
        assert again["status"] == "already_confirmed"
        assert again["changes"] == 0
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_scanned_gtin_confirmation_rejects_unverified_and_conflicting_code():
    from app.services.catalog_identity_confirmation_service import (
        confirm_scanned_retailer_identity,
    )
    engine, conn = _conn()
    try:
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status)
            VALUES ('p2','lidl','0082346','confirmed')
        """))
        with pytest.raises(ValueError, match="tegenstrijdige"):
            confirm_scanned_retailer_identity(
                conn, retailer_code="lidl", external_article_code="0082346",
                scanned_gtin="8712345678906", confirmed_by="tester",
            )
        with pytest.raises(ValueError, match="geldige barcode"):
            confirm_scanned_retailer_identity(
                conn, retailer_code="lidl", external_article_code="0083006",
                scanned_gtin="8712345678900", confirmed_by="tester",
            )
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_ah_chain_alias_is_same_retailer_but_never_other_store():
    engine, conn = _conn()
    try:
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status)
            VALUES ('p1','albert-heijn','n001','confirmed')
        """))
        assert resolve_catalog_identity(
            conn, retailer_code="AH", external_article_code="N001",
        )["global_product_id"] == "p1"
        assert resolve_catalog_identity(
            conn, retailer_code="Jumbo", external_article_code="N001",
        )["status"] == "not_found"
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status)
            VALUES ('p2','ah','n001','confirmed')
        """))
        assert resolve_catalog_identity(
            conn, retailer_code="Albert Heijn", external_article_code="n001",
        )["status"] == "conflict"
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_confirmed_retailer_alias_conflict_blocks_scanned_identity():
    from app.services.catalog_identity_confirmation_service import (
        confirm_scanned_retailer_identity,
    )
    engine, conn = _conn()
    try:
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status)
            VALUES ('p2','lidl-nederland-gmbh','0082346','confirmed')
        """))
        with pytest.raises(ValueError, match="tegenstrijdige"):
            confirm_scanned_retailer_identity(
                conn, retailer_code="Lidl", external_article_code="0082346",
                scanned_gtin="8712345678906", confirmed_by="tester",
            )
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_operational_reader_accepts_proven_code_without_any_gpc_classification():
    from app.services.external_article_product_link_service import (
        get_confirmed_external_article_product_link,
    )
    engine, conn = _conn()
    try:
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status)
            VALUES ('p1','lidl-nederland-gmbh','abc-123','confirmed')
        """))
        result = get_confirmed_external_article_product_link(
            conn, retailer_code="Lidl", external_article_code="ABC-123",
        )
        assert result and result["global_product_id"] == "p1", result
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_operational_reader_requires_off_pending_gtin_evidence():
    from app.services.external_article_product_link_service import (
        get_confirmed_external_article_product_link,
    )
    engine, conn = _conn()
    try:
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,status,confirmed_by)
            VALUES ('p1','lidl','abc-123','classification_pending',
                    'external_databases_off_pending_gpc')
        """))
        assert get_confirmed_external_article_product_link(
            conn, retailer_code="lidl", external_article_code="abc-123",
        ) is None
        conn.execute(text(
            "INSERT INTO product_identities VALUES ('i1','p1','gtin','8712345678906')"
        ))
        matched = get_confirmed_external_article_product_link(
            conn, retailer_code="lidl", external_article_code="abc-123",
        )
        assert matched and matched["global_product_id"] == "p1", matched
        assert matched["status"] == "classification_pending"
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_operational_reader_never_falls_back_to_name_for_unknown_store_code():
    from app.services.external_article_product_link_service import (
        get_confirmed_external_article_product_link,
    )
    engine, conn = _conn()
    try:
        conn.execute(text("""
            INSERT INTO external_article_product_links
                (global_product_id,retailer_code,external_article_code,
                 receipt_text_normalized,status)
            VALUES ('p1','lidl','abc-123','the product','confirmed')
        """))
        assert get_confirmed_external_article_product_link(
            conn, retailer_code="lidl", external_article_code="unknown",
            receipt_text="the product",
        ) is None
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()



def test_exact_approved_receipt_tuple_reuses_identity_without_barcode():
    engine, conn = _conn()
    try:
        conn.execute(text("""
            CREATE TEMP TABLE ed2_receipt_family_links (
                retailer_code TEXT, receipt_text_normalized TEXT,
                external_article_code TEXT, global_product_id TEXT,
                confirmed_by TEXT
            ) ON COMMIT DROP
        """))
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
              VALUES ('lidl', 'courgette groen', '0082346', 'p1', 'superuser')
        """))
        match = resolve_catalog_identity(
            conn, retailer_code="Lidl", external_article_code="0082346",
            receipt_text="Courgette groen",
        )
        assert match["status"] == "matched", match
        assert match["global_product_id"] == "p1"
        assert "confirmed_receipt_tuple" in match["evidence"]
        assert resolve_catalog_identity(
            conn, retailer_code="Lidl", external_article_code="0082346",
            receipt_text="Courgette geel",
        )["status"] == "not_found"
        assert resolve_catalog_identity(
            conn, retailer_code="Jumbo", external_article_code="0082346",
            receipt_text="Courgette groen",
        )["status"] == "not_found"
        assert resolve_catalog_identity(
            conn, retailer_code="Lidl", external_article_code="0082346",
        )["status"] == "not_found"
        assert resolve_catalog_identity(
            conn, retailer_code="Lidl", external_article_code="",
            receipt_text="Courgette groen",
        )["status"] == "no_identity"
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_confirmed_receipt_tuple_never_overrides_conflicting_gtin_or_code():
    engine, conn = _conn()
    try:
        conn.execute(text("""
            CREATE TEMP TABLE ed2_receipt_family_links (
                retailer_code TEXT, receipt_text_normalized TEXT,
                external_article_code TEXT, global_product_id TEXT,
                confirmed_by TEXT
            ) ON COMMIT DROP
        """))
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
              VALUES ('lidl', 'courgette groen', '0082346', 'p2', 'superuser')
        """))
        conn.execute(text("""
            INSERT INTO external_article_product_links
              (global_product_id, retailer_code, external_article_code, status)
            VALUES ('p1','lidl','0082346','confirmed')
        """))
        claim = resolve_catalog_identity(
            conn, retailer_code="Lidl", external_article_code="0082346",
            receipt_text="Courgette groen",
        )
        assert claim["status"] == "conflict"
        assert claim["global_product_id"] is None
        conn.execute(text("DELETE FROM external_article_product_links"))
        claim = resolve_catalog_identity(
            conn, gtin="8712345678906", retailer_code="Lidl",
            external_article_code="0082346", receipt_text="Courgette groen",
        )
        assert claim["status"] == "conflict"
        assert claim["global_product_id"] is None
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()



def test_operational_reader_reuses_exact_barcode_free_receipt_without_fabricated_gtin():
    from app.services.external_article_product_link_service import (
        get_confirmed_external_article_product_link,
    )
    engine, conn = _conn()
    try:
        conn.execute(text("""
            CREATE TEMP TABLE ed2_receipt_family_links (
                retailer_code TEXT, receipt_text_normalized TEXT,
                external_article_code TEXT, global_product_id TEXT,
                confirmed_by TEXT, confirmed_at TIMESTAMP
            ) ON COMMIT DROP
        """))
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
              VALUES ('lidl', 'courgette groen', '0082346', 'p1',
                      'frontteam-authorized', CURRENT_TIMESTAMP)
        """))
        result = get_confirmed_external_article_product_link(
            conn, retailer_code="Lidl", external_article_code="0082346",
            receipt_text="Courgette groen",
        )
        assert result and result["global_product_id"] == "p1"
        assert result["source"] == "confirmed_receipt_tuple"
        assert result["primary_gtin"] == ""
        assert get_confirmed_external_article_product_link(
            conn, retailer_code="Lidl", external_article_code="0082346",
            receipt_text="Courgette geel",
        ) is None
        assert get_confirmed_external_article_product_link(
            conn, retailer_code="Jumbo", external_article_code="0082346",
            receipt_text="Courgette groen",
        ) is None
        assert get_confirmed_external_article_product_link(
            conn, retailer_code="Lidl", external_article_code="0082346",
        ) is None
        conn.execute(text("""
            INSERT INTO external_article_product_links
              (global_product_id, retailer_code, external_article_code, status)
            VALUES ('p2', 'lidl', '0082346', 'confirmed')
        """))
        assert get_confirmed_external_article_product_link(
            conn, retailer_code="Lidl", external_article_code="0082346",
            receipt_text="Courgette groen",
        ) is None
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


@pytest.mark.parametrize(("link_change", "barcode", "expected"), [
    ({}, None, "catalog-milk"),
    ({"primary_gtin": "8712345678906"}, "8712345678906", "catalog-milk"),
    ({"primary_gtin": "8712345678906"}, "8712345678913", None),
    ({"primary_gtin": "8712345678906"}, "not-a-gtin", None),
    ({"receipt_text_normalized": "volle melk"}, None, None),
    ({"external_article_code": "999"}, None, None),
    ({"confirmed_by": None}, None, None),
    ({"status": "classification_pending"}, None, None),
])
def test_strict_receipt_catalog_authority_never_inherits_just_a_store_code(
    monkeypatch, link_change, barcode, expected,
):
    from unittest.mock import ANY, Mock
    from app.services.catalog_identity_resolution_service import (
        resolve_strict_confirmed_receipt_identity,
    )

    recorded = {
        "status": "confirmed",
        "confirmed_by": "authorized",
        "receipt_text_normalized": "verse halfvolle melk",
        "external_article_code": "213",
        "global_product_id": "catalog-milk",
        "primary_gtin": "",
    }
    recorded.update(link_change)
    reader = Mock(return_value=recorded)
    monkeypatch.setattr(
        "app.services.external_article_product_link_service.get_confirmed_external_article_product_link",
        reader,
    )
    actual = resolve_strict_confirmed_receipt_identity(
        object(), retailer_code="lidl", external_article_code="213",
        receipt_text="Verse halfvolle melk", gtin=barcode,
    )
    assert actual == expected
    reader.assert_called_once_with(
        ANY, retailer_code="lidl",
        receipt_text="Verse halfvolle melk", external_article_code="213",
    )


def test_strict_receipt_catalog_authority_rejects_missing_context(monkeypatch):
    from unittest.mock import Mock
    from app.services.catalog_identity_resolution_service import (
        resolve_strict_confirmed_receipt_identity,
    )
    reader = Mock()
    monkeypatch.setattr(
        "app.services.external_article_product_link_service.get_confirmed_external_article_product_link",
        reader,
    )
    for store, code, name in (
        ("unknown", "213", "Melk"),
        ("lidl", "213", ""),
    ):
        assert resolve_strict_confirmed_receipt_identity(
            object(), retailer_code=store, external_article_code=code,
            receipt_text=name,
        ) is None
    reader.assert_not_called()


def test_pr745_numberless_catalog_identity_requires_its_own_confirmed_tuple():
    from app.services.catalog_identity_resolution_service import resolve_strict_confirmed_receipt_identity
    engine, conn = _conn()
    try:
        conn.execute(text("""
            CREATE TEMP TABLE ed2_receipt_family_links (
                retailer_code TEXT, receipt_text_normalized TEXT,
                external_article_code TEXT, global_product_id TEXT, confirmed_by TEXT
            ) ON COMMIT DROP
        """))
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
            VALUES ('lidl','melk','213','p1','reviewer')
        """))
        def resolve(store='lidl', barcode=None):
            return resolve_strict_confirmed_receipt_identity(
                conn, retailer_code=store, external_article_code="",
                receipt_text="Melk", gtin=barcode)
        assert resolve() is None
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
            VALUES ('lidl','melk','','p2','reviewer')
        """))
        assert resolve() == 'p2'
        assert resolve('jumbo') is None
        assert resolve(barcode='8712345678906') is None
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
            VALUES ('lidl','melk','','p1','reviewer')
        """))
        assert resolve() is None
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_pr745_postgresql_numberless_household_source_proof_is_exact_and_isolated():
    from app.services.receipt_stock_review_service import _find_proven_store_receipt_article
    engine, conn = _conn()
    try:
        for ddl in (
            "CREATE TEMP TABLE household_articles (id TEXT PRIMARY KEY, household_id TEXT, global_product_id TEXT, status TEXT)",
            "CREATE TEMP TABLE receipt_sources (id TEXT PRIMARY KEY, household_id TEXT, type TEXT, source_path TEXT)",
            "CREATE TEMP TABLE raw_receipts (id TEXT PRIMARY KEY, household_id TEXT, source_id TEXT, deleted_at TIMESTAMPTZ, duplicate_of_raw_receipt_id TEXT)",
            "CREATE TEMP TABLE receipt_tables (id TEXT PRIMARY KEY, household_id TEXT, raw_receipt_id TEXT, deleted_at TIMESTAMPTZ, purchase_at TIMESTAMPTZ)",
            """CREATE TEMP TABLE receipt_table_lines (
                id TEXT PRIMARY KEY, receipt_table_id TEXT, matched_article_id TEXT,
                raw_label TEXT, corrected_raw_label TEXT, barcode TEXT, external_article_code TEXT,
                article_match_status TEXT, is_deleted BOOLEAN)""",
        ):
            conn.execute(text(ddl))
        for sql in (
            "INSERT INTO household_articles VALUES ('a1','h1',NULL,'active'),('a2','h2',NULL,'active'),('a3','h1',NULL,'active'),('a4','h1',NULL,'active')",
            "INSERT INTO receipt_sources VALUES ('s1','h1','retailer_api','lidl'),('s2','h2','retailer_api','lidl'),('s3','h1','retailer_api','jumbo')",
            "INSERT INTO raw_receipts VALUES ('rr1','h1','s1',NULL,NULL),('rr2','h2','s2',NULL,NULL),('rr3','h1','s3',NULL,NULL)",
            "INSERT INTO receipt_tables VALUES ('r1','h1','rr1',NULL,CURRENT_TIMESTAMP),('r2','h2','rr2',NULL,CURRENT_TIMESTAMP),('r3','h1','rr3',NULL,CURRENT_TIMESTAMP)",
            """INSERT INTO receipt_table_lines VALUES
                ('l1','r1','a1','Verse melk 0,99 B',NULL,NULL,NULL,'matched',FALSE),
                ('l2','r2','a2','Verse melk',NULL,NULL,'','matched',FALSE),
                ('l3','r3','a3','Verse melk',NULL,NULL,'','matched',FALSE),
                ('l4','r1','a4','Verse melk',NULL,NULL,'213','matched',FALSE)""",
        ):
            conn.execute(text(sql))
        def proof(home='h1', store='lidl', name='VERSE  MELK', sku=''):
            evidence = {}
            result = _find_proven_store_receipt_article(
                conn, household_id=home, store_provider_code=store, retailer_sku=sku,
                article_name=name, evidence=evidence)
            return result, evidence.get("observed")
        assert proof() == ('a1', True)
        assert proof(home='h2') == ('a2', True)
        assert proof(store='jumbo') == ('a3', True)
        assert proof(sku='213') == ('a4', True)
        assert proof(name='Volle melk') == (None, False)
        conn.execute(text("UPDATE receipt_table_lines SET matched_article_id='a1' WHERE id='l4'"))
        assert proof() == (None, True)
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_ed2_overview_reuses_confirmed_exact_barcode_without_legacy_link():
    """Real PostgreSQL: saved barcode -> existing resolver -> same overview link."""
    from app.services.catalog_identity_resolution_service import resolve_strict_confirmed_receipt_identity
    from app.services.external_unlinked_articles_service import list_all_external_articles

    engine, conn = _conn()
    try:
        # Temporary tables are local to the guarded, isolated identity database.
        for statement in (
            "ALTER TABLE global_products ADD COLUMN brand TEXT",
            """CREATE TEMP TABLE ed2_manual_barcodes (
                retailer_code TEXT, receipt_text_normalized TEXT, external_article_code TEXT,
                gtin TEXT, barcode_scope TEXT, global_product_id TEXT,
                confirmed_by TEXT, confirmed_at TIMESTAMP)""",
            """CREATE TEMP TABLE ed2_receipt_family_links (
                retailer_code TEXT, receipt_text_normalized TEXT, external_article_code TEXT,
                global_product_id TEXT, confirmed_by TEXT, confirmed_at TIMESTAMP)""",
            """CREATE TEMP TABLE ed2_removed_articles (
                retailer_code TEXT, receipt_text TEXT, external_article_code TEXT)""",
            """CREATE TEMP TABLE product_group_memberships (
                global_product_id TEXT, inventory_group_key TEXT, active INTEGER,
                created_at TIMESTAMP, updated_at TIMESTAMP)""",
            """CREATE TEMP TABLE product_inventory_groups (
                inventory_group_key TEXT, active INTEGER, gpc_brick_code TEXT, display_name TEXT)""",
            """CREATE TEMP TABLE gpc_product_groups (
                gpc_brick_code TEXT, gpc_brick_name TEXT, gpc_brick_name_en TEXT, source_version TEXT)""",
            "UPDATE global_products SET name='Voorbeeld koffie' WHERE id='p1'",
            "UPDATE global_products SET name='Voorbeeld groente' WHERE id='p2'",
            """INSERT INTO ed2_manual_barcodes VALUES
                ('ah','voorbeeld koffie','00001','8712345678906','global_candidate','p1',
                 'platform-test',CURRENT_TIMESTAMP),
                ('ah','voorbeeld thee','00003','8712345678906',NULL,NULL,NULL,NULL)""",
            """INSERT INTO ed2_receipt_family_links VALUES
                ('ah','voorbeeld groente','00005','p2','platform-test',CURRENT_TIMESTAMP)""",
        ):
            conn.execute(text(statement))

        def source(ref, label, sku, retailer="Albert Heijn"):
            return dict(receipt_item_id=ref, receipt_item_type="receipt_table_line",
                        receipt_line_text=label, retailer_code=retailer,
                        external_article_code=sku, gtin="", quantity_label="1")

        sources = [
            source("confirmed", "Voorbeeld koffie", "00001"),
            source("variant", "Andere koffie", "00001"),
            source("other-code", "Voorbeeld koffie", "00002"),
            source("other-shop", "Voorbeeld koffie", "00001", "Lidl"),
            source("saved-only", "Voorbeeld thee", "00003"),
            source("family", "Voorbeeld groente", "00005"),
        ]
        # The strict receipt authority already recognises this exact stored tuple;
        # neither official classification nor an external_article_product_links row
        # needs to be invented to make it visible.
        assert resolve_strict_confirmed_receipt_identity(
            conn, retailer_code="ah", receipt_text="Voorbeeld koffie",
            external_article_code="00001") == "p1"
        assert resolve_strict_confirmed_receipt_identity(
            conn, retailer_code="ah", receipt_text="Andere koffie",
            external_article_code="00001") is None
        before = conn.execute(text("SELECT * FROM ed2_manual_barcodes ORDER BY external_article_code")).all()
        overview = list_all_external_articles(conn=conn, source_rows=sources)
        rows = {r["id"]: r for r in overview["items"]}
        assert overview["counts"] == {"linked": 2, "classification_pending": 0, "unlinked": 4}
        assert rows["confirmed"]["identity_status"] == "catalog_linked"
        assert rows["confirmed"]["catalog_product_id"] == rows["confirmed"]["identity_catalog_product_id"] == "p1"
        assert rows["confirmed"]["article_code"] == "8712345678906"
        assert not rows["confirmed"]["off_link_id"]
        assert rows["family"]["catalog_product_id"] == "p2"
        assert rows["family"]["barcode_free_catalog_link"]
        assert rows["family"]["article_code"] == ""
        assert rows["saved-only"]["identity_status"] == "saved_only"
        for ref in ("variant", "other-code", "other-shop", "saved-only"):
            assert rows[ref]["link_status"] == "unlinked"
            assert not rows[ref]["catalog_product_id"]
        # Repeated GET projection remains read-only, with no legacy link or
        # classification introduced for the already proven receipt tuples.
        assert list_all_external_articles(conn=conn, source_rows=sources) == overview
        assert conn.execute(text("SELECT * FROM ed2_manual_barcodes ORDER BY external_article_code")).all() == before
        assert conn.execute(text("SELECT count(*) FROM external_article_product_links")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM product_group_memberships")).scalar_one() == 0
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_numberless_saved_barcode_is_exact_operational_identity():
    """A saved global barcode and the same exact numberless tuple suffice."""
    from app.services.catalog_identity_resolution_service import resolve_strict_confirmed_receipt_identity
    engine, conn = _conn()
    try:
        conn.execute(text("""CREATE TEMP TABLE ed2_manual_barcodes (
            retailer_code TEXT, receipt_text_normalized TEXT, external_article_code TEXT,
            gtin TEXT, barcode_scope TEXT, global_product_id TEXT,
            confirmed_by TEXT, confirmed_at TIMESTAMP)"""))
        conn.execute(text("""CREATE TEMP TABLE ed2_receipt_family_links (
            retailer_code TEXT, receipt_text_normalized TEXT, external_article_code TEXT,
            global_product_id TEXT, confirmed_by TEXT)"""))
        def read(store="jumbo", label="VOORBEELD RIJST", number="", barcode=None):
            return resolve_strict_confirmed_receipt_identity(
                conn, retailer_code=store, receipt_text=label, external_article_code=number,
                gtin=barcode)
        conn.execute(text("""INSERT INTO ed2_manual_barcodes VALUES
            ('jumbo','voorbeeld rijst','123','8712345678906','global_candidate','p1','reviewer',CURRENT_TIMESTAMP)"""))
        assert read() is None
        assert read(number="123") == "p1"
        conn.execute(text("""INSERT INTO ed2_manual_barcodes VALUES
            ('jumbo','voorbeeld rijst','','8712345678906','global_candidate','p1','reviewer',CURRENT_TIMESTAMP)"""))
        assert read() == "p1"
        assert read(label="  Voorbeeld  rijst ") == "p1"
        assert read(store="ah") is None
        assert read(label="Andere rijst") is None
        assert read(number="456") is None
        assert read(barcode="08712345678906") == "p1"
        assert read(barcode="8712345678907") is None
        assert read(barcode="8722800072026") is None
        conn.execute(text("""INSERT INTO ed2_receipt_family_links VALUES
            ('jumbo','voorbeeld rijst','','p2','reviewer')"""))
        assert read() is None
        conn.execute(text("UPDATE ed2_receipt_family_links SET global_product_id='p1'"))
        assert read() == "p1"
        conn.execute(text("DELETE FROM ed2_receipt_family_links"))
        conn.execute(text("UPDATE ed2_manual_barcodes SET confirmed_by='' WHERE external_article_code=''"))
        assert read() is None
        conn.execute(text("UPDATE ed2_manual_barcodes SET confirmed_by='reviewer' WHERE external_article_code=''"))
        conn.execute(text("""INSERT INTO ed2_manual_barcodes VALUES
            ('jumbo','voorbeeld rijst','','8712345678906','global_candidate','p1','reviewer',CURRENT_TIMESTAMP)"""))
        assert read() is None
        conn.execute(text("DELETE FROM ed2_manual_barcodes WHERE external_article_code=''"))
        assert read() is None
        assert read(number="123") == "p1"
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()

"""Issue #648: isolated PostgreSQL authority, identity and read-only contract.

Never connect to a user's Inhuis database. The test requires an explicitly
configured separate database whose name ends in '_article_workqueue_test' or '_cbs_test'.
"""
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.services.article_workqueue_service import load_classification_workqueue


@pytest.fixture
def workqueue_database():
    url = os.environ.get("INHUIS_ARTICLE_WORKQUEUE_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("Afzonderlijke PostgreSQL-artikelwerkvoorraad-testdatabase niet ingesteld.")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or not (parsed.database or "").endswith(("_article_workqueue_test", "_cbs_test")):
        raise RuntimeError("Weiger niet-geisoleerde PostgreSQL-database.")
    owner = create_engine(url)
    schema = "article_workqueue_" + uuid4().hex
    with owner.begin() as conn:
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE global_products (id TEXT PRIMARY KEY, name TEXT NOT NULL, brand TEXT, primary_gtin TEXT, status TEXT)")
            conn.exec_driver_sql("CREATE TABLE global_product_gpc_bricks (global_product_id TEXT PRIMARY KEY, brick_code TEXT)")
            conn.exec_driver_sql("CREATE TABLE global_product_cbs_classifications (global_product_id TEXT PRIMARY KEY, cbs_code TEXT, reference_version TEXT, version INTEGER, is_active BOOLEAN)")
            conn.exec_driver_sql("CREATE TABLE cbs_ecoicop_categories (cbs_code TEXT, reference_version TEXT, name_nl TEXT, PRIMARY KEY(cbs_code, reference_version))")
            conn.exec_driver_sql("CREATE TABLE external_article_product_links (id TEXT PRIMARY KEY, global_product_id TEXT, status TEXT, retailer_code TEXT, receipt_text_normalized TEXT, external_article_code TEXT)")
            conn.exec_driver_sql("CREATE TABLE article_synonym_links (left_product_id TEXT, right_product_id TEXT, PRIMARY KEY(left_product_id, right_product_id))")
            conn.exec_driver_sql("""INSERT INTO global_products (id, name, status) VALUES
                ('p1', 'Melk A', 'active'), ('p2', 'Melk B', 'active'),
                ('p3', 'Melk C', 'active'), ('p4', 'Verwijderd', 'deleted')""")
            conn.exec_driver_sql("INSERT INTO global_product_gpc_bricks VALUES ('p2', '10000001')")
            conn.exec_driver_sql("INSERT INTO global_product_cbs_classifications VALUES ('p3', '011420', 'CBS-2026', 2, TRUE)")
            conn.exec_driver_sql("INSERT INTO cbs_ecoicop_categories VALUES ('011420','CBS-2026','Melk')")
            conn.exec_driver_sql("""INSERT INTO external_article_product_links VALUES
                ('l1','p1','confirmed','ah','melk a','1'),
                ('l2','p1','confirmed','jumbo','melk a','2'),
                ('l3','p1','classification_pending','lidl','melk a','3')""")
            conn.exec_driver_sql("INSERT INTO article_synonym_links VALUES ('p1','p2')")
        yield engine
    finally:
        engine.dispose()
        with owner.begin() as conn:
            conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        owner.dispose()


def test_postgresql_unique_two_system_tasks_with_proven_links(workqueue_database):
    with workqueue_database.connect() as conn:
        before = conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one()
        result = load_classification_workqueue(conn)
        after = conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one()
    assert before == after == 4
    assert result["total"] == 3  # soft-deleted products excluded
    assert len(result["items"]) == 3
    assert {task["key"] for task in result["tasks"]} == {
        "p1:gpc", "p1:cbs", "p2:cbs", "p3:gpc"
    }
    p1 = next(row for row in result["items"] if row["id"] == "p1")
    assert p1["confirmed_source_links"] == 2
    assert p1["confirmed_synonyms"] == 1
    assert not any("household" in task["key"] for task in result["tasks"])
    assert next(row for row in result["items"] if row["id"] == "p3")["cbs_version"] == 2


def test_route_denies_nonplatform_role_before_database_access(monkeypatch):
    from app.api import cbs_classification_routes as routes

    def viewer(_permission):
        return SimpleNamespace(is_platform_superuser=False, is_frontteam=False,
                               context_type="regular", user_id="household-owner")
    monkeypatch.setattr(routes, "require_platform_permission_from_session", viewer)
    with pytest.raises(HTTPException) as exc:
        routes.classification_workqueue()
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as exc:
        routes.identification_workqueue()
    assert exc.value.status_code == 403


def test_superuser_context_must_be_system_context(monkeypatch):
    from app.api import cbs_classification_routes as routes

    def invalid_context(_permission):
        return SimpleNamespace(is_platform_superuser=True, is_frontteam=False,
                               context_type="regular", user_id="superuser")
    monkeypatch.setattr(routes, "require_platform_permission_from_session", invalid_context)
    with pytest.raises(HTTPException) as exc:
        routes.classification_workqueue()
    assert exc.value.status_code == 403


def test_postgresql_classification_server_paging_filters_summary_and_export(workqueue_database):
    """Execute the real SQL, not only a stub string contract, on isolated PG."""
    import csv
    from io import StringIO
    from app.services.classification_server_paging_service import (
        load_server_classification_page, load_server_classification_ids,
        load_classification_counts, build_selected_classification_csv,
    )

    with workqueue_database.connect() as conn:
        before = conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one()
        first = load_server_classification_page(conn, limit=2, offset=0)
        second = load_server_classification_page(conn, limit=2, offset=2)
        assert first["total"] == second["total"] == 3
        assert [item["id"] for item in first["items"]] == ["p1", "p2"]
        assert [item["id"] for item in second["items"]] == ["p3"]
        assert {task["key"] for task in first["tasks"]} == {
            "p1:gpc", "p1:cbs", "p2:cbs",
        }
        p1 = first["items"][0]
        assert p1["confirmed_source_links"] == 2
        assert p1["confirmed_synonyms"] == 1

        by_name = load_server_classification_page(
            conn, limit=8, filters={"name": "Melk B"},
        )
        assert by_name["total"] == 1
        assert [item["id"] for item in by_name["items"]] == ["p2"]

        missing_gpc = load_server_classification_page(
            conn, limit=8, filters={"gpc_status": "Niet geclassificeerd"},
        )
        assert [item["id"] for item in missing_gpc["items"]] == ["p1", "p3"]
        classified_cbs = load_server_classification_page(
            conn, limit=8, filters={"cbs_status": "011420 Melk"},
        )
        assert [item["id"] for item in classified_cbs["items"]] == ["p3"]

        count = load_classification_counts(conn)
        assert count == {
            "product_total": 3, "task_total": 4,
            "task_count_scope": "global", "product_count_scope": "global",
        }

        all_ids = load_server_classification_ids(conn, limit=10)
        assert all_ids["ids"] == ["p1", "p2", "p3"]
        assert all_ids["total"] == 3

        exported = build_selected_classification_csv(conn, ["p3", "p1"])
        contents = list(csv.reader(
            StringIO(exported.decode("utf-8-sig")), delimiter=";",
        ))
        assert contents[0][:4] == ["product_id", "Artikel", "Merk", "Barcode"]
        assert [entry[0] for entry in contents[1:]] == ["p3", "p1"]
        after = conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one()
        assert before == after == 4  # No actual writes; soft-deleted stays stored.



def test_postgresql_selected_cbs_bulk_snapshots_are_bounded_read_only(workqueue_database):
    """Real SQL in the existing disposable PostgreSQL schema, never production."""
    from app.services.classification_server_paging_service import load_selected_cbs_snapshots

    with workqueue_database.connect() as conn:
        before = conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one()
        selected = load_selected_cbs_snapshots(conn, ["p3", "p1"])
        assert selected == {"total": 2, "items": [
            {"id": "p3", "name": "Melk C", "version": 2, "classified": True},
            {"id": "p1", "name": "Melk A", "version": 0, "classified": False},
        ]}
        with pytest.raises(ValueError, match="veranderd"):
            load_selected_cbs_snapshots(conn, ["p1", "p4"])
        with pytest.raises(ValueError, match="Dubbele"):
            load_selected_cbs_snapshots(conn, ["p1", "p1"])
        after = conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one()
        assert before == after == 4


def test_product_research_context_accepts_single_household_and_keeps_source_data_private(workqueue_database):
    """Actual PostgreSQL query, isolated fixture. No household/source mutation."""
    from app.services.external_unlinked_articles_service import list_article_purchase_context
    with workqueue_database.begin() as conn:
        for ddl in (
            "CREATE TABLE raw_receipts (id TEXT PRIMARY KEY, household_id TEXT, deleted_at TIMESTAMP)",
            """CREATE TABLE receipt_tables (id TEXT PRIMARY KEY, raw_receipt_id TEXT,
                household_id TEXT, store_chain TEXT, store_name TEXT, purchase_at TIMESTAMP,
                currency TEXT, workflow_state TEXT, deleted_at TIMESTAMP)""",
            """CREATE TABLE receipt_table_lines (id TEXT PRIMARY KEY, receipt_table_id TEXT,
                raw_label TEXT, corrected_raw_label TEXT, normalized_label TEXT,
                external_article_code TEXT, quantity NUMERIC, unit TEXT, unit_price NUMERIC(12,4),
                discount_amount NUMERIC(12,2), is_deleted BOOLEAN,
                line_role TEXT, inventory_eligible BOOLEAN)""",
        ):
            conn.exec_driver_sql(ddl)
        def add(source, household, *, number="00042", shop="ah", label="AH TEST", raw=None,
                date="2026-03-15", price="2.49", discount="0.50", unit="stuk", quantity=1,
                deleted=False, role="product", eligible=True, receipt_deleted=False,
                receipt_household=None, currency="EUR"):
            values = dict(id=source, household=household, receipt_household=receipt_household or household,
                          number=number, shop=shop, label=label, raw=label if raw is None else raw,
                          date=date, price=price, discount=discount, unit=unit,
                          quantity=quantity, deleted=deleted, role=role, eligible=eligible,
                          receipt_deleted=receipt_deleted, currency=currency)
            conn.execute(text("""INSERT INTO raw_receipts
                VALUES (:id, :receipt_household, CASE WHEN :receipt_deleted THEN CURRENT_TIMESTAMP ELSE NULL END)"""), values)
            conn.execute(text("""INSERT INTO receipt_tables
                VALUES (:id, :id, :household, :shop, NULL, CAST(:date AS TIMESTAMP),
                        :currency, 'active', NULL)"""), values)
            conn.execute(text("""INSERT INTO receipt_table_lines
                VALUES (:id, :id, :raw, :label, NULL, :number, :quantity, :unit,
                        CAST(:price AS NUMERIC), CAST(:discount AS NUMERIC), :deleted, :role, :eligible)"""), values)

        # One household, one recorded price and no explicit unit designation.
        # This is common on real AH receipts and must not suppress the export.
        add("single", "PRIVATE-H1", unit=None)
        ref = "receipt-table-line:single"
        expected = {"purchase_month": "2026-03", "unit_price": "2.4900",
                    "article_discount": "0.50", "original_receipt_label": "AH TEST"}
        assert list_article_purchase_context([ref], conn=conn) == {ref: expected}

        # Ineligible, deleted, incorrectly scoped and different identities
        # can never contaminate the selected product, including newer rows.
        add("deleted-line", "PRIVATE-H2", deleted=True, date="2026-07-01", price="99.99")
        add("deleted-receipt", "PRIVATE-H2", receipt_deleted=True, date="2026-07-01", price="99.99")
        add("deposit", "PRIVATE-H2", role="deposit", date="2026-07-01", price="99.99")
        add("ineligible", "PRIVATE-H2", eligible=False, date="2026-07-01", price="99.99")
        add("wrong-household", "PRIVATE-H2", receipt_household="PRIVATE-H3", date="2026-07-01", price="99.99")
        add("variant", "PRIVATE-H2", label="AH ANDER", date="2026-07-01", price="99.99")
        add("different-code", "PRIVATE-H2", number="00043", date="2026-07-01", price="99.99")
        add("different-shop", "PRIVATE-H2", shop="jumbo", date="2026-07-01", price="99.99")
        add("numberless", "PRIVATE-H1", number="", unit=None, price="1.25", discount=None)
        add("weight", "PRIVATE-H1", number="00044", unit="kg", quantity="0.5")
        add("multi", "PRIVATE-H1", number="00045", unit=None, quantity=6)
        add("not-eur", "PRIVATE-H1", number="00046", currency="GBP")
        add("no-price", "PRIVATE-H1", number="00047", price=None, discount=None)
        add("private-raw", "PRIVATE-H1", number="00048", raw="PRIVATE RAW TEXT")
        add("no-date", "PRIVATE-H1", number="00049", date=None, discount="0.00")
        assert list_article_purchase_context([ref], conn=conn) == {ref: expected}

        # Select a second exact identity. Both references receive the same
        # deterministic product observation, not their individual purchases.
        add("later", "PRIVATE-H2", date="2026-04-15", price="3.19", discount=None)
        later_ref = "receipt-table-line:later"
        before = conn.execute(text("SELECT * FROM receipt_table_lines ORDER BY id")).all()
        found = list_article_purchase_context([
            ref, later_ref, "receipt-table-line:deleted-line",
            "receipt-table-line:wrong-household", "receipt-table-line:numberless",
            "receipt-table-line:weight", "receipt-table-line:multi", "receipt-table-line:not-eur",
            "receipt-table-line:no-price", "receipt-table-line:private-raw", "receipt-table-line:no-date",
            "purchase-import-line:1", "receipt-table-line:missing",
        ], conn=conn)
        after = conn.execute(text("SELECT * FROM receipt_table_lines ORDER BY id")).all()
        assert before == after
        assert found[ref] == found[later_ref] == {
            "purchase_month": "2026-04", "unit_price": "3.1900",
            "article_discount": "", "original_receipt_label": "AH TEST",
        }
        assert found["receipt-table-line:numberless"]["unit_price"] == "1.2500"
        assert found["receipt-table-line:weight"] == {
            "purchase_month": "2026-03", "unit_price": "", "article_discount": "",
            "original_receipt_label": "AH TEST",
        }
        assert found["receipt-table-line:multi"]["unit_price"] == "2.4900"
        assert found["receipt-table-line:multi"]["article_discount"] == ""
        assert found["receipt-table-line:not-eur"]["unit_price"] == ""
        assert found["receipt-table-line:not-eur"]["purchase_month"] == "2026-03"
        assert found["receipt-table-line:no-price"]["purchase_month"] == "2026-03"
        assert found["receipt-table-line:private-raw"]["original_receipt_label"] == ""
        assert found["receipt-table-line:no-date"]["purchase_month"] == ""
        assert found["receipt-table-line:no-date"]["article_discount"] == "0.00"
        assert "PRIVATE" not in repr(found) and "99.99" not in repr(found)
        for missing in ("deleted-line", "wrong-household", "missing"):
            assert f"receipt-table-line:{missing}" not in found
        assert "purchase-import-line:1" not in found

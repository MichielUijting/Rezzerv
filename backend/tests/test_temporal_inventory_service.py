from datetime import datetime, timezone
from decimal import Decimal
import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.services.canonical_inventory_identity_service import (
    apply_inventory_purchase_by_identity,
    bind_receipt_purchase_event,
    ensure_locationless_inventory_identity_guard,
)
from app.services.temporal_inventory_service import (
    TemporalInventoryEvent,
    ensure_temporal_inventory_schema,
    insert_temporal_event,
    ordered_events,
    reconcile_inventory_total,
    replay_article,
)


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "20260828_03_inventory_temporal_schema_authority.py"
)


def _upgrade_temporal_schema(conn) -> None:
    spec = importlib.util.spec_from_file_location("inventory_temporal_authority", MIGRATION_PATH)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    context = MigrationContext.configure(conn)
    with Operations.context(context):
        migration.upgrade()


@pytest.fixture
def temporal_connection():
    """Use only the explicitly selected disposable PostgreSQL test database.

    Each scenario owns its own randomly named schema and connection. The
    runtime schema and any operator database are never selected by default.
    """
    url = os.environ.get("INHUIS_TEMPORAL_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("Afzonderlijke PostgreSQL temporal-testdatabase niet ingesteld")
    parsed = make_url(url)
    if (parsed.get_backend_name() != "postgresql"
            or not (parsed.database or "").endswith("_temporal_test")):
        raise RuntimeError("Weiger niet-geisoleerde PostgreSQL temporal-testdatabase")
    owner = create_engine(url)
    resources = []

    def connect(*, migrate=True):
        schema = "temporal_" + uuid4().hex
        with owner.begin() as conn:
            conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        engine = None
        conn = None
        try:
            engine = create_engine(
                url, connect_args={"options": f"-csearch_path={schema} -ctimezone=UTC"},
            )
            conn = engine.connect()
            resources.append((schema, engine, conn))
            return _initialize_connection(conn, migrate=migrate)
        except BaseException:
            if conn is None:
                if engine is not None:
                    engine.dispose()
                with owner.begin() as cleanup:
                    cleanup.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
            raise

    try:
        yield connect
    finally:
        try:
            for schema, engine, conn in reversed(resources):
                try:
                    conn.close()  # Rolls back all fixture DDL and data.
                finally:
                    engine.dispose()
                    with owner.begin() as cleanup:
                        cleanup.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        finally:
            owner.dispose()


def _initialize_connection(conn, *, migrate: bool = True):
    conn.execute(text(
        """
        CREATE TABLE inventory_events (
            id TEXT PRIMARY KEY,
            household_id TEXT NOT NULL,
            article_id TEXT,
            household_article_id TEXT,
            article_name TEXT NOT NULL,
            location_id TEXT,
            location_label TEXT,
            event_type TEXT NOT NULL,
            quantity NUMERIC NOT NULL,
            old_quantity NUMERIC,
            new_quantity NUMERIC,
            source TEXT NOT NULL,
            note TEXT,
            purchase_date TEXT,
            supplier_name TEXT,
            article_number TEXT,
            price NUMERIC,
            currency TEXT,
            barcode TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        )
        """
    ))
    conn.execute(text(
        """
        CREATE TABLE inventory (
            id TEXT PRIMARY KEY,
            naam TEXT NOT NULL,
            aantal NUMERIC NOT NULL,
            household_id TEXT NOT NULL,
            household_article_id TEXT,
            space_id TEXT,
            sublocation_id TEXT,
            status TEXT DEFAULT 'active',
            updated_at TIMESTAMP WITH TIME ZONE
        )
        """
    ))
    conn.execute(text(
        """
        CREATE UNIQUE INDEX uq_inventory_active_locationless_household_article
        ON inventory (household_id, household_article_id)
        WHERE COALESCE(status, 'active') = 'active'
          AND household_article_id IS NOT NULL
          AND space_id IS NULL
          AND sublocation_id IS NULL
        """
    ))
    if migrate:
        _upgrade_temporal_schema(conn)
    return conn


def _event(moment: str, quantity: str, *, event_type: str = "purchase", ref: str):
    return TemporalInventoryEvent(
        household_id="H1",
        household_article_id="A1",
        article_name="Melk",
        event_type=event_type,
        quantity=Decimal(quantity),
        effective_at=moment,
        source="test",
        source_reference=ref,
    )


def _scenario(temporal_connection, import_order):
    conn = temporal_connection()
    ensure_temporal_inventory_schema(conn)
    events = {
        "A": _event("2026-08-01T10:00:00+00:00", "3", ref="A"),
        "B": _event("2026-08-03T10:00:00+00:00", "2", ref="B"),
        "C": _event("2026-08-04T10:00:00+00:00", "1", event_type="consume", ref="C"),
        "D": _event("2026-08-06T10:00:00+00:00", "4", ref="D"),
    }
    for key in import_order:
        insert_temporal_event(conn, events[key])
    report = replay_article(conn, household_id="H1", household_article_id="A1")
    rows = ordered_events(conn, household_id="H1", household_article_id="A1")
    balances = conn.execute(text(
        """
        SELECT source_reference, old_quantity, new_quantity
        FROM inventory_events
        WHERE household_id='H1'
        ORDER BY effective_at, event_priority, source_reference, id
        """
    )).mappings().all()
    return report, [row["source_reference"] for row in rows], [
        (row["source_reference"], Decimal(str(row["old_quantity"])), Decimal(str(row["new_quantity"])))
        for row in balances
    ]


def test_import_order_does_not_change_inventory_history_or_result(temporal_connection):
    chronological = _scenario(temporal_connection, ["A", "B", "C", "D"])
    reverse = _scenario(temporal_connection, ["D", "C", "B", "A"])
    mixed = _scenario(temporal_connection, ["C", "A", "D", "B"])

    for result in (chronological, reverse, mixed):
        report, order, balances = result
        assert order == ["A", "B", "C", "D"]
        assert report["current_quantity"] == Decimal("8")
        assert balances == [
            ("A", Decimal("0"), Decimal("3")),
            ("B", Decimal("3"), Decimal("5")),
            ("C", Decimal("5"), Decimal("4")),
            ("D", Decimal("4"), Decimal("8")),
        ]


def test_late_receipt_is_inserted_before_later_consumption(temporal_connection):
    conn = temporal_connection()
    ensure_temporal_inventory_schema(conn)

    insert_temporal_event(conn, _event("2026-08-06T12:00:00+00:00", "2", ref="newer-receipt"))
    insert_temporal_event(conn, _event("2026-08-07T08:00:00+00:00", "1", event_type="consume", ref="consumption"))
    first = replay_article(conn, household_id="H1", household_article_id="A1")
    assert first["current_quantity"] == Decimal("1")

    insert_temporal_event(conn, _event("2026-08-04T18:00:00+00:00", "3", ref="late-old-receipt"))
    second = replay_article(conn, household_id="H1", household_article_id="A1")
    assert second["current_quantity"] == Decimal("4")

    rows = conn.execute(text(
        """
        SELECT source_reference, old_quantity, new_quantity
        FROM inventory_events
        ORDER BY effective_at, event_priority, source_reference, id
        """
    )).mappings().all()
    assert [(row["source_reference"], int(row["old_quantity"]), int(row["new_quantity"])) for row in rows] == [
        ("late-old-receipt", 0, 3),
        ("newer-receipt", 3, 5),
        ("consumption", 5, 4),
    ]


def test_existing_purchase_date_is_backfilled_by_alembic_as_effective_time(temporal_connection):
    conn = temporal_connection(migrate=False)
    conn.execute(text(
        """
        INSERT INTO inventory_events (
            id, household_id, article_id, household_article_id, article_name,
            event_type, quantity, source, purchase_date, created_at
        ) VALUES (
            'legacy', 'H1', 'A1', 'A1', 'Melk', 'purchase', 2,
            'legacy', '2026-08-02', '2026-08-08 12:00:00'
        )
        """
    ))
    _upgrade_temporal_schema(conn)
    row = conn.execute(text(
        "SELECT effective_at, recorded_at, effective_at_precision, event_priority FROM inventory_events WHERE id='legacy'"
    )).mappings().one()
    assert row["effective_at"] == datetime(2026, 8, 2, tzinfo=timezone.utc)
    assert row["recorded_at"] == datetime(2026, 8, 8, 12, tzinfo=timezone.utc)
    assert row["effective_at_precision"] == "date"
    assert int(row["event_priority"]) == 10


def test_legacy_dutch_date_is_normalized_by_alembic_for_temporal_ordering(temporal_connection):
    conn = temporal_connection(migrate=False)
    conn.execute(text(
        """
        INSERT INTO inventory_events (
            id, household_id, article_id, household_article_id, article_name,
            event_type, quantity, source, purchase_date, created_at
        ) VALUES (
            'legacy-nl', 'H1', 'A1', 'A1', 'Melk', 'purchase', 2,
            'legacy', '02-08-2026', '2026-08-08 12:00:00'
        )
        """
    ))
    _upgrade_temporal_schema(conn)
    row = conn.execute(text(
        "SELECT effective_at, effective_at_precision FROM inventory_events WHERE id='legacy-nl'"
    )).mappings().one()
    assert row["effective_at"] == datetime(2026, 8, 2, tzinfo=timezone.utc)
    assert row["effective_at_precision"] == "date"


def _schema_snapshot(conn):
    columns = conn.execute(text("""
        SELECT table_name, ordinal_position, column_name, data_type,
               is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = current_schema()
        ORDER BY table_name, ordinal_position
    """)).all()
    indexes = conn.execute(text("""
        SELECT tablename, indexname, indexdef
        FROM pg_indexes WHERE schemaname = current_schema()
        ORDER BY tablename, indexname
    """)).all()
    return tuple(columns), tuple(indexes)


def test_runtime_temporal_guard_is_validation_only_and_does_not_mutate_legacy_schema(temporal_connection):
    conn = temporal_connection(migrate=False)
    before = _schema_snapshot(conn)
    with pytest.raises(RuntimeError, match="niet gemigreerd"):
        ensure_temporal_inventory_schema(conn)
    assert _schema_snapshot(conn) == before


def _create_projection_tables(conn):
    conn.execute(text(
        """
        CREATE TABLE household_articles (
            id TEXT PRIMARY KEY,
            household_id TEXT NOT NULL,
            naam TEXT NOT NULL,
            status TEXT DEFAULT 'active'
        )
        """
    ))
    conn.execute(text("INSERT INTO household_articles (id, household_id, naam) VALUES ('A1','H1','Melk')"))


def test_canonical_purchase_flow_reconciles_visible_stock_after_late_receipt(temporal_connection):
    conn = temporal_connection()
    _create_projection_tables(conn)
    conn.execute(text(
        "INSERT INTO inventory (id, naam, aantal, household_id, household_article_id, space_id, status) "
        "VALUES ('I1','Melk',1,'H1','A1','S1','active')"
    ))

    conn.execute(text(
        """
        INSERT INTO inventory_events (
            id, household_id, article_id, household_article_id, article_name,
            event_type, quantity, source, purchase_date, created_at,
            effective_at, recorded_at, effective_at_precision, event_priority
        ) VALUES
            ('newer', 'H1', 'A1', 'A1', 'Melk', 'purchase', 2, 'receipt', '06-08-2026', '2026-08-06 12:00:00',
             '2026-08-06T00:00:00+00:00', '2026-08-06T12:00:00+00:00', 'date', 10),
            ('consume', 'H1', 'A1', 'A1', 'Melk', 'consume', 1, 'usage', NULL, '2026-08-07 08:00:00',
             '2026-08-07T08:00:00+00:00', '2026-08-07T08:00:00+00:00', 'datetime', 40)
        """
    ))

    conn.execute(text(
        """
        INSERT INTO inventory_events (
            id, household_id, article_id, household_article_id, article_name,
            event_type, quantity, source, purchase_date, created_at,
            effective_at, recorded_at, effective_at_precision, event_priority
        ) VALUES (
            'late-old', 'H1', 'A1', 'A1', 'Melk', 'purchase', 3,
            'receipt', '04-08-2026', '2026-08-08 09:00:00',
            '2026-08-04T00:00:00+00:00', '2026-08-08T09:00:00+00:00', 'date', 10
        )
        """
    ))
    inventory_id = apply_inventory_purchase_by_identity(
        conn,
        household_id='H1',
        household_article_id='A1',
        quantity=3,
        space_id='S1',
        sublocation_id=None,
    )
    assert inventory_id == 'I1'

    visible_total = conn.execute(text(
        "SELECT SUM(aantal) FROM inventory WHERE household_id='H1' AND household_article_id='A1'"
    )).scalar()
    assert int(visible_total) == 4

    rows = conn.execute(text(
        """
        SELECT id, old_quantity, new_quantity
        FROM inventory_events
        WHERE household_id='H1'
        ORDER BY effective_at, event_priority, id
        """
    )).mappings().all()
    assert [(row['id'], int(row['old_quantity']), int(row['new_quantity'])) for row in rows] == [
        ('late-old', 0, 3),
        ('newer', 3, 5),
        ('consume', 5, 4),
    ]


def test_reconcile_repairs_projection_even_when_import_side_effect_was_wrong(temporal_connection):
    conn = temporal_connection()
    conn.execute(text(
        "INSERT INTO inventory (id, naam, aantal, household_id, household_article_id, space_id, status) "
        "VALUES ('I1','Melk',99,'H1','A1','S1','active')"
    ))
    ensure_temporal_inventory_schema(conn)
    insert_temporal_event(conn, _event("2026-08-01T10:00:00+00:00", "3", ref="A"))
    insert_temporal_event(conn, _event("2026-08-03T10:00:00+00:00", "1", event_type="consume", ref="B"))

    report = reconcile_inventory_total(
        conn,
        household_id='H1',
        household_article_id='A1',
        preferred_inventory_id='I1',
    )
    assert report['current_quantity'] == Decimal('2')
    assert int(conn.execute(text("SELECT aantal FROM inventory WHERE id='I1'")).scalar()) == 2


def test_unpacking_uses_exact_receipt_purchase_time_not_batch_date_label(temporal_connection):
    conn = temporal_connection()
    _create_projection_tables(conn)
    conn.execute(text(
        "INSERT INTO inventory (id, naam, aantal, household_id, household_article_id, space_id, status) "
        "VALUES ('I1','Melk',0,'H1','A1','S1','active')"
    ))
    conn.execute(text(
        """
        CREATE TABLE receipt_tables (
            id TEXT PRIMARY KEY,
            household_id TEXT NOT NULL,
            purchase_at TEXT,
            purchase_at_source TEXT,
            store_name TEXT,
            raw_receipt_id TEXT,
            deleted_at TEXT
        )
        """
    ))
    conn.execute(text(
        """
        CREATE TABLE purchase_import_batches (
            id TEXT PRIMARY KEY,
            household_id TEXT NOT NULL,
            source_type TEXT,
            source_reference TEXT,
            created_at TEXT
        )
        """
    ))
    conn.execute(text(
        """
        CREATE TABLE purchase_import_lines (
            id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL,
            matched_household_article_id TEXT,
            target_location_id TEXT,
            quantity_raw NUMERIC,
            processing_status TEXT,
            ui_sort_order INTEGER,
            created_at TEXT,
            updated_at TEXT,
            external_line_ref TEXT,
            external_article_code TEXT,
            unit_raw TEXT,
            line_price_raw NUMERIC,
            processed_event_id TEXT
        )
        """
    ))
    conn.execute(text(
        "CREATE TABLE raw_receipts (id TEXT PRIMARY KEY, household_id TEXT NOT NULL, "
        "deleted_at TEXT, duplicate_of_raw_receipt_id TEXT)"
    ))
    conn.execute(text("INSERT INTO raw_receipts (id, household_id) VALUES ('RAW1','H1')"))
    conn.execute(text(
        "CREATE TABLE receipt_table_lines (id TEXT PRIMARY KEY, receipt_table_id TEXT, "
        "quantity NUMERIC, corrected_quantity NUMERIC, unit TEXT, corrected_unit TEXT, "
        "external_article_code TEXT, is_deleted BOOLEAN, line_role TEXT, inventory_eligible INTEGER, "
        "matched_article_id TEXT, article_match_status TEXT, updated_at TIMESTAMP WITH TIME ZONE)"
    ))
    conn.execute(text(
        "INSERT INTO receipt_table_lines (id,receipt_table_id,quantity,unit,line_role,inventory_eligible,matched_article_id) "
        "VALUES ('RL1','R1',3,'stuk','product',1,'A1')"
    ))
    conn.execute(text(
        "INSERT INTO receipt_tables (id, household_id, purchase_at, purchase_at_source,raw_receipt_id,store_name) "
        "VALUES ('R1','H1','2026-08-04T18:21:37','detected','RAW1','Testwinkel')"
    ))
    conn.execute(text(
        "INSERT INTO purchase_import_batches (id, household_id, source_type, source_reference, created_at) "
        "VALUES ('B1','H1','receipt','receipt:R1','2026-08-08 09:00:00')"
    ))
    conn.execute(text(
        """
        INSERT INTO purchase_import_lines (
            id, batch_id, matched_household_article_id, target_location_id,
            quantity_raw, processing_status, ui_sort_order, created_at, updated_at, external_line_ref,unit_raw
        ) VALUES (
            'L1','B1','A1','S1',3,'pending',0,'2026-08-08 09:00:00','2026-08-08 09:00:00','receipt-line:RL1','stuk'
        )
        """
    ))
    conn.execute(text(
        """
        INSERT INTO inventory_events (
            id, household_id, article_id, household_article_id, article_name, location_id,
            event_type, quantity, source, purchase_date, created_at,
            effective_at, recorded_at, effective_at_precision, event_priority
        ) VALUES (
            'E1','H1','A1','A1','Melk','S1','purchase',3,'store_import','2026-08-04','2026-08-08 09:00:01',
            '2026-08-04T00:00:00+00:00','2026-08-08T09:00:01+00:00','date',10
        )
        """
    ))

    # A missing exact source line or foreign household must not hydrate
    # an unbound event, even when the remaining source facts look identical.
    before = conn.execute(text("""
        SELECT effective_at, effective_at_precision, source_reference, source_line_id,
               old_quantity, new_quantity, supplier_name
        FROM inventory_events WHERE id='E1'
    """)).one()
    for owner, line_id in (("H2", "L1"), ("H1", "unknown-line")):
        with pytest.raises(HTTPException) as exc:
            bind_receipt_purchase_event(
                conn, household_id=owner, batch_id='B1', line_id=line_id, event_id='E1',
            )
        assert exc.value.status_code == 409
        assert conn.execute(text("""
            SELECT effective_at, effective_at_precision, source_reference, source_line_id,
                   old_quantity, new_quantity, supplier_name
            FROM inventory_events WHERE id='E1'
        """)).one() == before
        assert conn.execute(text("SELECT aantal FROM inventory WHERE id='I1'")).scalar_one() == 0
        assert conn.execute(text("""
            SELECT matched_article_id, article_match_status, updated_at
            FROM receipt_table_lines WHERE id='RL1'
        """)).one() == ('A1', None, None)

    # Same exact binding order as the canonical purchase writer; the
    # inventory projection no longer guesses an event from a pending line.
    assert bind_receipt_purchase_event(
        conn, household_id='H1', batch_id='B1', line_id='L1', event_id='E1',
    )
    receipt_line = conn.execute(text("""
        SELECT matched_article_id, article_match_status, updated_at
        FROM receipt_table_lines WHERE id='RL1'
    """)).mappings().one()
    assert receipt_line['matched_article_id'] == 'A1'
    assert receipt_line['article_match_status'] == 'matched'
    assert receipt_line['updated_at'] is not None
    apply_inventory_purchase_by_identity(
        conn,
        household_id='H1',
        household_article_id='A1',
        quantity=3,
        space_id='S1',
        sublocation_id=None,
    )

    event = conn.execute(text(
        """
        SELECT effective_at, effective_at_precision, source_reference, source_line_id,
               old_quantity, new_quantity
        FROM inventory_events WHERE id='E1'
        """
    )).mappings().one()
    assert event['effective_at'] == datetime(2026, 8, 4, 18, 21, 37, tzinfo=timezone.utc)
    assert event['effective_at_precision'] == 'datetime'
    assert event['source_reference'] == 'receipt:R1'
    assert event['source_line_id'] == 'L1'
    assert int(event['old_quantity']) == 0
    assert int(event['new_quantity']) == 3

def test_runtime_guard_rejects_unique_temporal_index_lookalike(temporal_connection):
    conn = temporal_connection()
    conn.execute(text("DROP INDEX idx_inventory_events_temporal_order"))
    conn.execute(text(
        "CREATE UNIQUE INDEX idx_inventory_events_temporal_order "
        "ON inventory_events (household_id, household_article_id, effective_at, event_priority, id)"
    ))
    with pytest.raises(RuntimeError, match="expected_unique=False"):
        ensure_temporal_inventory_schema(conn)


def test_migration_rejects_existing_unique_temporal_index_lookalike(temporal_connection):
    conn = temporal_connection(migrate=False)
    for ddl in (
        "ALTER TABLE inventory_events ADD COLUMN effective_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE inventory_events ADD COLUMN recorded_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE inventory_events ADD COLUMN effective_at_precision TEXT NOT NULL DEFAULT 'datetime'",
        "ALTER TABLE inventory_events ADD COLUMN event_priority INTEGER NOT NULL DEFAULT 100",
        "ALTER TABLE inventory_events ADD COLUMN source_reference TEXT",
        "ALTER TABLE inventory_events ADD COLUMN source_line_id TEXT",
        "ALTER TABLE inventory_events ADD COLUMN replayed_at TIMESTAMP WITH TIME ZONE",
    ):
        conn.execute(text(ddl))
    conn.execute(text(
        "CREATE UNIQUE INDEX idx_inventory_events_temporal_order "
        "ON inventory_events (household_id, household_article_id, effective_at, event_priority, id)"
    ))
    with pytest.raises(RuntimeError, match="expected_unique=False"):
        _upgrade_temporal_schema(conn)


def test_migration_rejects_wrong_locationless_predicate(temporal_connection):
    conn = temporal_connection(migrate=False)
    conn.execute(text("DROP INDEX uq_inventory_active_locationless_household_article"))
    conn.execute(text(
        "CREATE UNIQUE INDEX uq_inventory_active_locationless_household_article "
        "ON inventory (household_id, household_article_id) "
        "WHERE COALESCE(status, 'active') <> 'active' "
        "AND household_article_id IS NOT NULL "
        "AND space_id IS NULL AND sublocation_id IS NULL"
    ))
    with pytest.raises(RuntimeError, match="predicate wijkt af"):
        _upgrade_temporal_schema(conn)

def test_migration_normalizes_known_legacy_locationless_predicate(temporal_connection):
    conn = temporal_connection(migrate=False)
    conn.execute(text("DROP INDEX uq_inventory_active_locationless_household_article"))
    conn.execute(text(
        "CREATE UNIQUE INDEX uq_inventory_active_locationless_household_article "
        "ON inventory (household_id, household_article_id) "
        "WHERE status = 'active' "
        "AND household_article_id IS NOT NULL "
        "AND space_id IS NULL AND sublocation_id IS NULL"
    ))

    _upgrade_temporal_schema(conn)

    index_sql = conn.execute(text(
        "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() "
        "AND tablename='inventory' AND indexname='uq_inventory_active_locationless_household_article'"
    )).scalar_one()
    # PostgreSQL prints casts and extra parentheses in index definitions.
    normalized = "".join(str(index_sql).lower().split()).replace("::text", "")
    normalized = normalized.replace("(", "").replace(")", "")
    assert "coalescestatus,'active'='active'" in normalized
    ensure_locationless_inventory_identity_guard(conn)

"""Isolated DML-only PostgreSQL proof for historical receipt inventory boundaries.

Uses the already-migrated ephemeral PostgreSQL CI database, performs all seed
operations in one transaction, and deliberately ALWAYS rolls that transaction
back. No schema changes or deletes of previously existing data are possible.
"""
from __future__ import annotations

import hashlib
import importlib
import os
import time
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.services.receipt_historical_import_policy import (
    activate_cutover_for_new_onboarding,
    classify_receipt_for_household,
    read_household_cutover,
    require_batch_inventory_allowed,
)


def _id() -> str:
    return str(uuid4())


def _seed_household(conn) -> str:
    household_id = _id()
    conn.execute(text("""
        INSERT INTO household_registry (id, naam)
        VALUES (:id, 'Historische bonnen CI')
    """), {"id": household_id})
    return household_id


def _seed_provider_and_connection(conn, household_id: str) -> tuple[str, str]:
    provider_id = conn.execute(text(
        "SELECT id FROM store_providers WHERE code = 'receipt' LIMIT 1"
    )).scalar_one_or_none()
    if not provider_id:
        provider_id = _id()
        conn.execute(text("""
            INSERT INTO store_providers (
                id, code, name, status, import_mode
            ) VALUES (:id, 'receipt', 'Bonimport CI', 'active', 'mock')
        """), {"id": provider_id})
    connection_id = _id()
    conn.execute(text("""
        INSERT INTO household_store_connections (
            id, household_id, store_provider_id, connection_status
        ) VALUES (:id, :household_id, :provider_id, 'active')
    """), {
        "id": connection_id,
        "household_id": household_id,
        "provider_id": str(provider_id),
    })
    return str(provider_id), connection_id


def _seed_receipt(
    conn, *, household_id: str, provider_id: str,
    connection_id: str, store: str, purchase_date: date | None,
    purchase_at_source: str = "detected",
    approved: bool = True,
    with_line: bool = False,
) -> tuple[str, str]:
    source_id, raw_id, receipt_id, batch_id = (_id() for _ in range(4))
    conn.execute(text("""
        INSERT INTO receipt_sources (id, household_id, type, label, is_active)
        VALUES (:id, :household_id, 'retailer_api', :label, TRUE)
    """), {"id": source_id, "household_id": household_id, "label": store})
    conn.execute(text("""
        INSERT INTO raw_receipts (
            id, household_id, source_id, original_filename, mime_type,
            storage_path, sha256_hash, raw_status
        ) VALUES (
            :id, :household_id, :source_id, :filename, 'application/json',
            :storage_path, :sha256_hash, 'imported'
        )
    """), {
        "id": raw_id,
        "household_id": household_id,
        "source_id": source_id,
        "filename": receipt_id + ".json",
        "storage_path": "ci-only://" + receipt_id,
        "sha256_hash": hashlib.sha256(receipt_id.encode()).hexdigest(),
    })
    conn.execute(text("""
        INSERT INTO receipt_tables (
            id, raw_receipt_id, household_id, store_name,
            purchase_at, purchase_at_source, logical_receipt_key,
            workflow_state, currency, parse_status, approved_at, line_count
        ) VALUES (
            :id, :raw_id, :household_id, :store,
            :purchase_at, :purchase_at_source, :logical_key,
            'active', 'EUR',
            CASE WHEN :approved THEN 'approved' ELSE 'parsed' END,
            CASE WHEN :approved THEN CURRENT_TIMESTAMP ELSE NULL END, 1
        )
    """), {
        "id": receipt_id,
        "raw_id": raw_id,
        "household_id": household_id,
        "store": store,
        "purchase_at": (
            datetime.combine(purchase_date, datetime.min.time())
            if purchase_date else None
        ),
        "purchase_at_source": purchase_at_source,
        "logical_key": _id(),
        "approved": approved,
    })
    if with_line:
        conn.execute(text("""
            INSERT INTO receipt_table_lines (
                id, receipt_table_id, line_index, raw_label, normalized_label,
                quantity, unit, line_total, article_match_status, logical_line_key
            ) VALUES (
                :id, :receipt_id, 0, 'CI volkorenrijst', 'ci volkorenrijst',
                1, 'stuk', 2.00, 'unmatched', :line_key
            )
        """), {"id": _id(), "receipt_id": receipt_id, "line_key": _id()})
    conn.execute(text("""
        INSERT INTO purchase_import_batches (
            id, household_id, store_provider_id, connection_id,
            source_type, source_reference, import_status, raw_payload
        ) VALUES (
            :id, :household_id, :provider_id, :connection_id,
            'receipt', :reference, 'new', '{}'
        )
    """), {
        "id": batch_id,
        "household_id": household_id,
        "provider_id": provider_id,
        "connection_id": connection_id,
        "reference": "receipt:" + receipt_id,
    })
    return receipt_id, batch_id



def _prove_historical_workflows(
    conn, *, main, household_id: str, provider_id: str,
    connection_id: str, cutover: date,
) -> None:
    """Exercise actual Kassa/Uitpakken projections, approval and date routes.

    Only authorization/connection ownership and response serialization are
    mocked: all receipt classification, SQL mutations and route filtering run
    on canonical ephemeral PostgreSQL tables within the outer rollback.
    """
    from app.api import kassa_pagination_routes as kassa

    historic_id, historic_batch = _seed_receipt(
        conn, household_id=household_id, provider_id=provider_id,
        connection_id=connection_id, store="Lidl",
        purchase_date=cutover - timedelta(days=8),
        approved=False, with_line=True,
    )
    fresh_id, fresh_batch = _seed_receipt(
        conn, household_id=household_id, provider_id=provider_id,
        connection_id=connection_id, store="Jumbo",
        purchase_date=cutover, approved=False, with_line=True,
    )
    undated_id, _ = _seed_receipt(
        conn, household_id=household_id, provider_id=provider_id,
        connection_id=connection_id, store="Albert Heijn",
        purchase_date=None, purchase_at_source="import_default", approved=False,
        with_line=True,
    )

    class _TransactionEngine:
        def begin(self):
            return nullcontext(conn)

        def connect(self):
            return nullcontext(conn)

    def _authorized_receipt(_conn, receipt_table_id, _authorization):
        owner = _conn.execute(text("""
            SELECT household_id FROM receipt_tables
            WHERE id = :id
        """), {"id": receipt_table_id}).scalar_one()
        assert str(owner) == household_id
        return {"active_household_id": household_id, "email": "ci@invalid.example"}

    def _noop_detail(receipt_table_id, _authorization):
        return {"receipt_table_id": receipt_table_id}

    # The actual production endpoints are registered by the canonical startup.
    approval_routes = [
        r for r in main.app.routes
        if getattr(r, "path", "") == "/api/receipts/{receipt_table_id}/approve"
        and "POST" in (getattr(r, "methods", set()) or set())
    ]
    assert len(approval_routes) == 1
    with (
        patch.object(main, "engine", _TransactionEngine()),
        patch.object(kassa, "engine", _TransactionEngine()),
        patch.object(main, "require_receipt_write_context", side_effect=_authorized_receipt),
        patch.object(main, "get_receipt_detail", side_effect=_noop_detail),
        patch.object(main, "resolve_authorized_household_id", return_value=household_id),
        patch.object(main, "ensure_default_receipt_sources"),
        patch.object(main, "_auto_approve_pending_receipts_for_household"),
    ):
        original_data_count = conn.execute(text("""
            SELECT COUNT(*) FROM receipt_tables
            WHERE household_id=:home AND deleted_at IS NULL
        """), {"home": household_id}).scalar_one()

        kassa_before = kassa.list_kassa_receipts_page(
            householdId=household_id, page=1, page_size=10,
            focus_receipt_id="", winkel="", datum="", totaal="",
            artikelen="", status="", zoek="", time_zone="UTC",
            sort_key="date", sort_direction="desc", initialize=False,
            authorization="ci-token",
        )
        active_ids = {str(x.get("receipt_table_id") or x.get("id"))
                      for x in kassa_before["items"]}
        assert historic_id not in active_ids
        assert fresh_id in active_ids
        assert undated_id in active_ids
        # Direct callers must get the same default as FastAPI HTTP callers.
        # The previous Query object was truthy when the argument was omitted.
        explicit_active = kassa.list_kassa_receipts_page(
            householdId=household_id, page=1, page_size=10,
            focus_receipt_id="", winkel="", datum="", totaal="",
            artikelen="", status="", zoek="", time_zone="UTC",
            sort_key="date", sort_direction="desc", initialize=False,
            financially_handled=False, authorization="ci-token",
        )
        assert explicit_active == kassa_before
        financial_history = kassa.list_kassa_receipts_page(
            householdId=household_id, page=1, page_size=10,
            focus_receipt_id="", winkel="", datum="", totaal="",
            artikelen="", status="", zoek="", time_zone="UTC",
            sort_key="date", sort_direction="desc", initialize=False,
            financially_handled=True, authorization="ci-token",
        )
        assert financial_history["items"] == []
        assert financial_history["total"] == 0
        print("RECEIPT_HISTORY_POSTGRESQL_KASSA_PROJECTION_GREEN")

        history = kassa.list_historical_kassa_receipts(
            householdId=household_id, page=1, page_size=100,
            authorization="ci-token",
        )
        assert history["total"] >= 101
        assert any(x["receipt_table_id"] == historic_id for x in history["items"]) or history["total"] > 100
        assert all(x["receipt_table_id"] != fresh_id for x in history["items"])
        assert conn.execute(text("""
            SELECT COUNT(*) FROM receipt_tables
            WHERE household_id=:home AND deleted_at IS NULL
        """), {"home": household_id}).scalar_one() == original_data_count
        print("RECEIPT_HISTORY_POSTGRESQL_HISTORICAL_READONLY_GREEN")

        # Approval uses the registered production wrapper, including the real
        # canonical approval SQL and batch synchronization. No stock mutation.
        result = approval_routes[0].endpoint(historic_id, "ci-token")
        assert result["approval_destination"] == "history"
        approved_at = conn.execute(text(
            "SELECT approved_at FROM receipt_tables WHERE id=:id"
        ), {"id": historic_id}).scalar_one()
        assert approved_at is not None
        count_before = conn.execute(text("""
            SELECT COUNT(*) FROM purchase_import_batches
            WHERE household_id=:home AND source_reference=:ref
        """), {"home": household_id, "ref": "receipt:" + historic_id}).scalar_one()
        repeated = approval_routes[0].endpoint(historic_id, "ci-token")
        assert repeated["approval_destination"] == "history"
        count_after = conn.execute(text("""
            SELECT COUNT(*) FROM purchase_import_batches
            WHERE household_id=:home AND source_reference=:ref
        """), {"home": household_id, "ref": "receipt:" + historic_id}).scalar_one()
        assert count_before == count_after == 1
        print("RECEIPT_HISTORY_POSTGRESQL_MANUAL_APPROVAL_IDEMPOTENT_GREEN")

        unpacked = main.list_unpack_start_batches(
            householdId=household_id, page=1, page_size=100,
            winkel="", datum="", regels="", status="",
            sort_key="datum", sort_direction="desc", authorization="ci-token",
        )
        assert all(x.get("receipt_table_id") != historic_id
                   for x in unpacked["items"])
        print("RECEIPT_HISTORY_POSTGRESQL_UNPACK_PROJECTION_GREEN")

        # Re-importing the same physical purchase is still classified by its
        # original purchase date. No hidden 'today' stock write is allowed.
        duplicate_id, duplicate_batch = _seed_receipt(
            conn, household_id=household_id, provider_id=provider_id,
            connection_id=connection_id, store="Lidl",
            purchase_date=cutover - timedelta(days=8), approved=False, with_line=True,
        )
        assert classify_receipt_for_household(
            conn, household_id=household_id, receipt_table_id=duplicate_id,
        ) == "historical"
        try:
            require_batch_inventory_allowed(
                conn, household_id=household_id, batch_id=duplicate_batch,
            )
        except HTTPException as exc:
            assert exc.status_code == 409
        else:
            raise AssertionError("Re-ingested historic purchase was accepted")
        print("RECEIPT_HISTORY_POSTGRESQL_REIMPORT_BOUNDARY_GREEN")

        # When a current bon has already been recorded as processed, an
        # ordinary date edit must not silently reclassify its inventory.
        conn.execute(text("""
            INSERT INTO purchase_import_lines (
                id, batch_id, external_line_ref, article_name_raw, quantity_raw,
                match_status, review_decision, processing_status
            ) VALUES (
                :id, :batch_id, :ref, 'CI rijst', 1,
                'unmatched', 'selected', 'processed'
            )
        """), {"id": _id(), "batch_id": fresh_batch, "ref": _id()})
        try:
            main.update_receipt_header(
                fresh_id, main.ReceiptHeaderUpdateRequest(
                    purchase_at=(cutover - timedelta(days=8)).isoformat(),
                ), "ci-token",
            )
        except HTTPException as exc:
            assert exc.status_code == 409
        else:
            raise AssertionError("Already processed purchase backdated silently")
        actual = conn.execute(text(
            "SELECT CAST(purchase_at AS DATE) FROM receipt_tables WHERE id=:id"
        ), {"id": fresh_id}).scalar_one()
        assert actual == cutover
        print("RECEIPT_HISTORY_POSTGRESQL_BACKDATE_GUARD_GREEN")

        # The retained historical receipt and all its lines remain available,
        # while neither first approval nor replay creates stock.
        for name in ("inventory", "inventory_events"):
            assert conn.execute(text(
                f"SELECT COUNT(*) FROM {name} WHERE household_id=:home"
            ), {"home": household_id}).scalar_one() == 0



def _prove_pr732_historical_identity_recovery(
    conn, *, household_id, other_household, provider_id, connection_id, cutover,
):
    """Current PostgreSQL uniquely prevents two active catalog-linked owners."""
    from sqlalchemy.exc import IntegrityError
    from app.services.global_product_service import get_or_create_global_product

    product = get_or_create_global_product(
        conn, gtin=None, name="PR732 catalog uniqueness " + _id(), source="ci",
    )
    first, duplicate = _id(), _id()
    conn.execute(text("""
        INSERT INTO household_articles (
            id, household_id, naam, consumable, global_product_id, status
        ) VALUES (:id,:home,'PR732 catalog unique',1,:product,'active')
    """), {"id": first, "home": household_id, "product": product})
    try:
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO household_articles (
                    id, household_id, naam, consumable, global_product_id, status
                ) VALUES (:id,:home,'PR732 catalog duplicate',1,:product,'active')
            """), {"id": duplicate, "home": household_id, "product": product})
    except IntegrityError:
        pass
    else:
        raise AssertionError(
            "The current PostgreSQL schema must prevent a duplicate active catalog match"
        )
    assert conn.execute(text("""
        SELECT COUNT(*) FROM household_articles
        WHERE household_id=:home AND global_product_id=:product
          AND COALESCE(status,'active')='active'
    """), {"home": household_id, "product": product}).scalar_one() == 1
    print("PR732_POSTGRESQL_CATALOG_UNIQUE_GUARD_GREEN")


def _prove_pr732_verified_gtin_recovery(conn, *, cutoff):
    """Real DML-only PostgreSQL: AH/Jumbo GTIN proof, manual guard, idempotence."""
    from app.services.historical_household_stock_writer import refresh_automatic_historical_stock
    from app.services.historical_household_purchase_cadence import (
        read_historical_household_purchase_cadence,
    )

    home, other_home = _seed_household(conn), _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    provider, connection = _seed_provider_and_connection(conn, home)
    conn.execute(text("""
        INSERT INTO household_settings (id,household_id,setting_key,setting_value)
        VALUES (:id,:home,'consumable_auto_deduction_mode','consume_all_existing_before_purchase')
    """), {"id": _id(), "home": home})
    conn.execute(text("""
        INSERT INTO household_settings (id,household_id,setting_key,setting_value)
        VALUES (:id,:home,'almost_out_prediction_days','100')
    """), {"id": _id(), "home": home})
    conn.execute(text("""
        INSERT INTO household_settings (id,household_id,setting_key,setting_value)
        VALUES (:id,:home,'almost_out_prediction_enabled','true')
    """), {"id": _id(), "home": home})

    winner, duplicate = sorted((_id(), _id()))
    protected, manual = sorted((_id(), _id()))
    for article_id, name in (
        (winner, "PR732 EAN without catalog"),
        (duplicate, "PR732 EAN without catalog"),
        (protected, "PR732 different manual item"),
        (manual, "PR732 different manual item"),
    ):
        conn.execute(text("""
            INSERT INTO household_articles (
                id, household_id, naam, consumable, status
            ) VALUES (:id,:home,:name,1,'active')
        """), {"id": article_id, "home": home, "name": name})
    foreign_id = _id()
    conn.execute(text("""
        INSERT INTO household_articles (id,household_id,naam,consumable,status)
        VALUES (:id,:home,'PR732 other EAN household',1,'active')
    """), {"id": foreign_id, "home": other_home})

    # The classification review is a production PostgreSQL SELECT over an
    # INTEGER 0/1/NULL column. Review must never mutate the article itself.
    review_id = _id()
    conn.execute(text("""
        INSERT INTO household_articles (id,household_id,naam,consumable,status)
        VALUES (:id,:home,'Verse halfvolle melk',0,'active')
    """), {"id": review_id, "home": home})
    from app.services.household_consumable_review import list_consumable_review_candidates
    review = list_consumable_review_candidates(
        conn, household_id=home, limit=10, offset=0,
    )
    assert review["total"] == 1 and review["items"][0]["id"] == review_id, review
    assert review["items"][0]["consumable"] is False, review
    assert conn.execute(text("""
        SELECT consumable FROM household_articles
        WHERE household_id=:home AND id=:id
    """), {"home": home, "id": review_id}).scalar_one() == 0
    print("PR732_POSTGRESQL_CONSUMABLE_REVIEW_GREEN")

    receipt_ids = []
    for days_ago, store, store_code, article_id, barcode in (
        (35, "Albert Heijn", "ah", winner, "4006381333931"),
        (20, "Jumbo", "jumbo", duplicate, "4006381333931"),
        (36, "Albert Heijn", "ah", protected, "5901234123457"),
        (21, "Jumbo", "jumbo", manual, "5901234123457"),
    ):
        receipt_id, _ = _seed_receipt(
            conn, household_id=home, provider_id=provider,
            connection_id=connection, store=store,
            purchase_date=cutoff - timedelta(days=days_ago), with_line=True,
        )
        receipt_ids.append(receipt_id)
        conn.execute(text("""
            UPDATE receipt_sources rs
            SET source_path=:store_code
            FROM raw_receipts rr
            JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:receipt_id AND rr.source_id=rs.id
              AND rr.household_id=:home AND rs.household_id=:home
        """), {"store_code": store_code, "receipt_id": receipt_id, "home": home})
        conn.execute(text("""
            UPDATE receipt_table_lines
            SET matched_article_id=:article_id,
                matched_global_product_id=NULL,
                article_match_status='matched',
                line_role='product', inventory_eligible=1, barcode=:barcode
            WHERE receipt_table_id=:receipt_id
        """), {
            "article_id": article_id, "barcode": barcode,
            "receipt_id": receipt_id,
        })

    manual_event = _id()
    conn.execute(text("""
        INSERT INTO inventory_events (
            id, household_id, article_id, household_article_id,
            article_name, location_id, location_label,
            event_type, quantity, old_quantity, new_quantity,
            source, note, purchase_date, effective_at, recorded_at,
            effective_at_precision, event_priority, created_at
        ) VALUES (
            :id,:home,:article_id,:article_id,
            'PR732 protected',NULL,NULL,
            'purchase',1,0,1,'ci_manual_adjustment','preserve',
            :day,:moment,CURRENT_TIMESTAMP,'date',10,CURRENT_TIMESTAMP
        )
    """), {
        "id": manual_event, "home": home, "article_id": manual,
        "day": cutoff.isoformat(),
        "moment": cutoff.isoformat() + "T00:00:00+00:00",
    })
    first = refresh_automatic_historical_stock(conn, household_id=home)
    assert first["status"] == "applied", first
    assert first["canonical_repair"]["merged"] == 1, first
    assert first["canonical_repair"]["blocked"] >= 1, first

    active = conn.execute(text("""
        SELECT id FROM household_articles
        WHERE household_id=:home AND id IN (:winner,:duplicate)
          AND COALESCE(status,'active')='active'
    """), {"home": home, "winner": winner, "duplicate": duplicate}).scalars().all()
    assert [str(x) for x in active] == [winner], active
    for receipt_id in receipt_ids[:2]:
        matched = conn.execute(text("""
            SELECT matched_article_id FROM receipt_table_lines
            WHERE receipt_table_id=:receipt_id
        """), {"receipt_id": receipt_id}).scalar_one()
        assert str(matched) == winner, matched

    cadence = read_historical_household_purchase_cadence(
        conn, household_id=home, household_article_id=winner,
    )
    assert cadence["purchase_day_count"] == 2, cadence
    assert cadence["average_repurchase_interval_days"] == 15.0, cadence
    assert conn.execute(text("""
        SELECT COALESCE(SUM(aantal),0) FROM inventory
        WHERE household_id=:home AND household_article_id=:winner
    """), {"home": home, "winner": winner}).scalar_one() == 1
    assert conn.execute(text("""
        SELECT COUNT(*) FROM household_articles
        WHERE household_id=:home AND id IN (:protected,:manual)
          AND COALESCE(status,'active')='active'
    """), {"home": home, "protected": protected, "manual": manual}).scalar_one() == 2
    assert conn.execute(text("""
        SELECT COUNT(*) FROM inventory_events
        WHERE id=:id AND household_id=:home AND household_article_id=:manual
    """), {"id": manual_event, "home": home, "manual": manual}).scalar_one() == 1
    assert conn.execute(text("""
        SELECT COUNT(*) FROM household_articles
        WHERE household_id=:home AND id=:id AND status='active'
    """), {"home": other_home, "id": foreign_id}).scalar_one() == 1
    assert conn.execute(text("""
        SELECT setting_value FROM household_settings
        WHERE household_id=:home AND setting_key='almost_out_prediction_days'
    """), {"home": home}).scalar_one() == "100"
    assert conn.execute(text("""
        SELECT setting_value FROM household_settings
        WHERE household_id=:home AND setting_key='almost_out_prediction_enabled'
    """), {"home": home}).scalar_one() == "true"
    # Check the real Bijna op production evaluator, not a synthetic forecast.
    from app.main import build_almost_out_items
    near = build_almost_out_items(conn, home)
    assert winner in {str(item["household_article_id"]) for item in near}, near
    # Verify the actual settings reader and evaluator, not just a helper.
    # The historical purchase interval is 15 days; last purchase was 20 days
    # before cutover, so the untouched replacement baseline is already due.
    from app.main import set_household_almost_out_settings
    for horizon in (3, 7, 30, 100):
        set_household_almost_out_settings(conn, home, prediction_enabled=True,
            prediction_days=horizon, policy_mode="advisory", shopping_days=0)
        signals = build_almost_out_items(conn, home)
        item = next(row for row in signals if str(row["household_article_id"]) == winner)
        assert item["prediction_threshold_days"] == horizon, item
        assert item["historical_repurchase_interval_days"] == 15, item
    set_household_almost_out_settings(conn, home, prediction_enabled=False,
        prediction_days=100, policy_mode="advisory", shopping_days=0)
    assert winner not in {str(row["household_article_id"]) for row in build_almost_out_items(conn, home)}
    refresh_automatic_historical_stock(conn, household_id=home)
    assert conn.execute(text("""
        SELECT setting_value FROM household_settings
        WHERE household_id=:home AND setting_key='almost_out_prediction_enabled'
    """), {"home": home}).scalar_one() == "false"
    set_household_almost_out_settings(conn, home, prediction_enabled=True,
        prediction_days=100, policy_mode="advisory", shopping_days=0)
    print("PR732_PHASE4_HORIZONS_AND_DISABLED_POLICY_GREEN")
    print("PR732_POSTGRESQL_100_DAY_BIJNA_OP_GREEN")

    before = conn.execute(text("""
        SELECT COUNT(*) FROM inventory_events WHERE household_id=:home
    """), {"home": home}).scalar_one()
    repeated = refresh_automatic_historical_stock(conn, household_id=home)
    assert repeated["canonical_repair"]["merged"] == 0, repeated
    assert repeated["created"] == repeated["revised"] == 0, repeated
    assert conn.execute(text("""
        SELECT COUNT(*) FROM inventory_events WHERE household_id=:home
    """), {"home": home}).scalar_one() == before
    print("PR732_POSTGRESQL_REPEAT_NO_NEW_STOCK_EVENTS_GREEN")
    print("PR732_POSTGRESQL_VERIFIED_GTIN_RECOVERY_GREEN")



def _prove_pr732_phase3_calendar(conn):
    """Actual persisted receipt lines, confirmed synonyms and current events."""
    from app.services.global_product_service import get_or_create_global_product
    from app.services.historical_household_stock_writer import refresh_automatic_historical_stock
    from app.services.historical_household_purchase_cadence import read_historical_household_purchase_cadence

    home, other = _seed_household(conn), _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    cutoff = read_household_cutover(conn, home)
    provider, connection = _seed_provider_and_connection(conn, home)
    products = sorted([
        get_or_create_global_product(conn, gtin=None, name="CI phase3 melk " + _id(),
                                     size_value=1, size_unit="l", source="ci")
        for _ in range(2)
    ])
    a, b, foreign = _id(), _id(), _id()
    for article, owner, product, consumable in (
        (a, home, products[0], 1), (b, home, products[1], 0),
        (foreign, other, products[1], 1),
    ):
        conn.execute(text("""
            INSERT INTO household_articles (id, household_id, naam, consumable, global_product_id, status)
            VALUES (:id,:home,'CI fase 3 melk',:consumable,:product,'active')
        """), {"id": article, "home": owner, "product": product, "consumable": consumable})
    conn.execute(text("""
        INSERT INTO article_synonym_links
            (left_product_id,right_product_id,confirmed_by,source_fingerprint,method,score)
        VALUES (:a,:b,'ci',:fingerprint,'manual_catalog_review_v1',1)
    """), {"a": products[0], "b": products[1], "fingerprint": "a"*64})
    conn.execute(text("""
        INSERT INTO household_settings (id,household_id,setting_key,setting_value)
        VALUES (:id,:home,'consumable_auto_deduction_mode','consume_all_existing_before_purchase')
    """), {"id": _id(), "home": home})

    def receipt(offset, store, code, article, product):
        rid, _ = _seed_receipt(conn, household_id=home, provider_id=provider,
            connection_id=connection, store=store, purchase_date=cutoff+timedelta(days=offset),
            approved=False, with_line=True)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path=:code
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:rid AND rr.source_id=rs.id AND rs.household_id=:home
              AND rr.household_id=:home
        """), {"code": code, "rid": rid, "home": home})
        conn.execute(text("""
            UPDATE receipt_table_lines SET matched_article_id=:article,
                matched_global_product_id=:product, article_match_status='matched',
                line_role='product', inventory_eligible=1
            WHERE receipt_table_id=:rid
        """), {"article": article, "product": product, "rid": rid})

    def read(article):
        return read_historical_household_purchase_cadence(conn, household_id=home,
                                                          household_article_id=article)

    receipt(-21, "Albert Heijn", "ah", a, products[0])
    refresh_automatic_historical_stock(conn, household_id=home)
    assert read(a) is None and read(b) is None
    receipt(-14, "Lidl", "lidl", b, products[1])
    refresh_automatic_historical_stock(conn, household_id=home)
    assert read(a) == read(b)
    assert read(a)["average_repurchase_interval_days"] == 7
    assert read(a)["purchase_day_count"] == 2
    receipt(-4, "Jumbo", "jumbo", a, products[0])
    receipt(-4, "Lidl", "lidl", b, products[1])
    refresh_automatic_historical_stock(conn, household_id=home)
    assert read(a)["average_repurchase_interval_days"] == 8.5
    assert read(a)["purchase_day_count"] == 3

    # Actual current purchase event (not a baseline or auto-deduction).
    conn.execute(text("""
        INSERT INTO inventory_events (
            id,household_id,article_id,household_article_id,article_name,
            location_id,location_label,event_type,quantity,old_quantity,new_quantity,
            source,note,purchase_date,effective_at,recorded_at,effective_at_precision,event_priority,created_at
        ) VALUES (
            :id,:home,:article,:article,'CI fase 3 melk',NULL,NULL,'purchase',1,0,1,
            'ci_purchase','current',:day,:moment,CURRENT_TIMESTAMP,'date',10,CURRENT_TIMESTAMP
        )
    """), {"id": _id(), "home": home, "article": b, "day": cutoff.isoformat(),
           "moment": cutoff.isoformat()+"T00:00:00+00:00"})
    refresh_automatic_historical_stock(conn, household_id=home)
    assert read(a) == read(b)
    assert read(a)["purchase_day_count"] == 4
    assert read(a)["average_repurchase_interval_days"] == 7
    assert set(read(a)["matched_and_synonyms"]) == {a,b}
    assert read(foreign) is None
    assert read_historical_household_purchase_cadence(conn, household_id=other,
                                                       household_article_id=b) is None
    again = refresh_automatic_historical_stock(conn, household_id=home)
    assert again["cadences_written"] == 0 and again["created"] == again["revised"] == 0, again
    print("PR732_PHASE3_CONFIRMED_CROSS_STORE_CALENDAR_GREEN")



def _prove_verified_ah_stamp_settlement(conn):
    """Existing PostgreSQL receipt retains physical lines and original evidence."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.retailer_receipts.source_document_evidence import original_pdf_path
    from app.receipt_ingestion.profiles.ah import savings
    from app.services.retailer_receipt_import_service import repair_verified_ah_stamp_settlement

    home = _seed_household(conn)
    provider, connection = _seed_provider_and_connection(conn, home)
    day = date(2026, 1, 3)
    rid, _ = _seed_receipt(conn, household_id=home, provider_id=provider,
        connection_id=connection, store="Albert Heijn", purchase_date=day,
        approved=False, with_line=True)
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path='ah'
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:rid AND rs.id=rr.source_id
    """), {"rid":rid})
    conn.execute(text("""
        UPDATE receipt_tables SET total_amount=12,discount_total=NULL,
            parse_status='review_needed',line_count=2 WHERE id=:rid
    """), {"rid":rid})
    line_id = conn.execute(text("""
        UPDATE receipt_table_lines SET raw_label='CI product',normalized_label='CI product',
            quantity=1,unit=NULL,unit_price=12,line_total=12,external_article_code='123',
            line_role='product',inventory_eligible=1
        WHERE receipt_table_id=:rid RETURNING id
    """), {"rid":rid}).scalar_one()
    conn.execute(text("""
        INSERT INTO receipt_table_lines (id,receipt_table_id,line_index,raw_label,normalized_label,
            line_total,article_match_status,logical_line_key,line_role,inventory_eligible)
        VALUES (:id,:rid,1,'Retourbetaling','Retourbetaling',8,'unmatched',:key,'financial',0)
    """), {"id":_id(),"rid":rid,"key":_id()})
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "synthetic.json"
        pdf = b"%PDF-1.4\nsynthetic\n%%EOF"
        envelope = RetailerReceiptEnvelope(provider="ah",external_receipt_id="ci-stamp-tender",
            receipt={"totalAmount":"12.00","purchaseAt":str(day),
                     "returnPayment":{"amount":"8.00"},
                     "_ah_pdf_sha256":hashlib.sha256(pdf).hexdigest(),
                     "items":[{"name":"CI product","articleNumber":123,"quantity":1,
                               "unitPrice":"12.00","lineTotal":"12.00"}]})
        raw = envelope.stable_json_bytes()
        path.write_bytes(raw)
        conn.execute(text("""
            UPDATE raw_receipts SET storage_path=:path,sha256_hash=:digest
            WHERE id=(SELECT raw_receipt_id FROM receipt_tables WHERE id=:rid)
        """), {"path":str(path),"digest":hashlib.sha256(raw).hexdigest(),"rid":rid})
        def repair(owner=home):
            return repair_verified_ah_stamp_settlement(conn,root,household_id=owner,receipt_id=rid)
        assert not repair()
        original_pdf_path(path).write_bytes(pdf)
        with patch.object(savings,"_extract_pdf_text",return_value=
            "TOTAAL 12,00\nBETAALD MET:\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 8,00\nPOI: TEST"):
            assert not repair(_seed_household(conn))
            conn.execute(text("UPDATE receipt_table_lines SET corrected_quantity=1 WHERE id=:id"),{"id":line_id})
            assert not repair()
            conn.execute(text("UPDATE receipt_table_lines SET corrected_quantity=NULL WHERE id=:id"),{"id":line_id})
            # Even without user correction markers, a mismatching stored fact
            # must fail closed. The RowMapping conversion must not weaken this.
            conn.execute(text("UPDATE receipt_table_lines SET line_total=13 WHERE id=:id"),{"id":line_id})
            assert not repair()
            conn.execute(text("UPDATE receipt_table_lines SET line_total=12 WHERE id=:id"),{"id":line_id})
            assert repair(), "Exact original source and persisted RowMapping must reconcile"
            assert not repair()
        rows = conn.execute(text("""
            SELECT id,raw_label,line_role,inventory_eligible,line_total FROM receipt_table_lines
            WHERE receipt_table_id=:rid ORDER BY line_index
        """),{"rid":rid}).mappings().all()
        assert len(rows)==3 and rows[0]["id"]==line_id
        assert rows[0]["inventory_eligible"]==1 and rows[0]["line_total"]==12
        assert rows[-1]["line_role"]=="financial" and rows[-1]["inventory_eligible"]==0
        assert rows[-1]["line_total"]==20
        assert conn.execute(text("SELECT parse_status FROM receipt_tables WHERE id=:rid"),{"rid":rid}).scalar_one()=="approved"
        assert path.read_bytes()==raw and original_pdf_path(path).read_bytes()==pdf
        assert conn.execute(text("SELECT COUNT(*) FROM inventory_events WHERE household_id=:home"),{"home":home}).scalar_one()==0
    print("PR745_AH_STAMP_SETTLEMENT_POSTGRESQL_GREEN")




def _prove_receipt_exclusion_role_boundary():
    from types import SimpleNamespace
    from app.api import receipt_exclusion_routes as routes
    for superuser, context, household, allowed in (
        (True, "system", "0", True), (True, "regular", "1", False),
        (False, "regular", "1", False), (False, "none", None, False),
        (False, "system", "0", False),
    ):
        actor = SimpleNamespace(is_platform_superuser=superuser, context_type=context,
                                active_household_id=household, user_id="ci-actor")
        with patch.object(routes, "require_platform_permission_from_session", return_value=actor):
            try:
                assert routes._require_superuser() is actor and allowed
            except HTTPException as exc:
                assert not allowed and exc.status_code == 403
    print("PR745_EXCLUSION_ROLE_BOUNDARY_GREEN")


def _prove_discount_alias_evidence(conn):
    """Two independent structurally proven sources, scope, conflict, idempotency."""
    from app.services.receipt_discount_aliases import read_discount_aliases, record_discount_evidence
    home = _seed_household(conn)
    other = _seed_household(conn)
    provider, connection = _seed_provider_and_connection(conn, home)
    alias = ("BBOX", "ci promotion", "123", "ci product")
    def add(day, external, observation=alias):
        rid, _ = _seed_receipt(conn, household_id=home, provider_id=provider,
            connection_id=connection, store="Albert Heijn", purchase_date=day,
            approved=False, with_line=True)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path='ah'
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:rid AND rs.id=rr.source_id
        """), {"rid":rid})
        digest = conn.execute(text("""
            SELECT rr.sha256_hash FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:rid
        """), {"rid":rid}).scalar_one()
        args = dict(provider="ah", receipt_id=rid, source_digest=digest,
                    external_id=external, observations=[observation])
        record_discount_evidence(conn, household_id=other, **args)
        record_discount_evidence(conn, household_id=home, **args)
        record_discount_evidence(conn, household_id=home, **args)
        return rid
    def read(owner=home, **options):
        return read_discount_aliases(conn, household_id=owner, provider="ah", **options)
    first = add(date(2026,1,1), "ci-offer-1")
    assert read() == {}
    second = add(date(2026,1,2), "ci-offer-2")
    assert read() == {("BBOX","ci promotion"):("123","ci product")}
    assert read(other) == {}
    assert read(exclude_receipt_id=first) == {}
    assert read(exclude_receipt_id=second) == {}
    assert conn.execute(text("SELECT COUNT(*) FROM receipt_discount_alias_evidence WHERE household_id=:h"),
                        {"h":home}).scalar_one() == 2
    add(date(2026,1,3), "ci-offer-3", ("BBOX","ci promotion","456","ci other product"))
    assert read() == {}, "Contradictory independent evidence must block reuse"
    print("PR745_DISCOUNT_ALIAS_EVIDENCE_GREEN")


def _prove_verified_ah_item_discounts(conn):
    """Prove scoped, financial-only allocation on real PostgreSQL rows."""
    from decimal import Decimal
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.retailer_receipts.source_document_evidence import original_pdf_path
    from app.receipt_ingestion.service_parts import text_extraction
    from app.services.retailer_receipt_import_service import repair_verified_ah_item_discounts

    home = _seed_household(conn)
    provider, connection = _seed_provider_and_connection(conn, home)
    day = date(2026, 1, 3)
    rid, batch = _seed_receipt(conn, household_id=home, provider_id=provider,
        connection_id=connection, store="Albert Heijn", purchase_date=day,
        approved=False, with_line=True)
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path='ah'
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:rid AND rs.id=rr.source_id
    """), {"rid":rid})
    conn.execute(text("""
        UPDATE receipt_tables SET total_amount=3.80,discount_total=-1.20,
            parse_status='approved',line_count=3 WHERE id=:rid
    """), {"rid":rid})
    first = conn.execute(text("""
        UPDATE receipt_table_lines SET raw_label='BISCUIT',normalized_label='BISCUIT',
            quantity=1,unit=NULL,unit_price=3,line_total=3,external_article_code='100',
            discount_amount=NULL,line_role='product',inventory_eligible=1
        WHERE receipt_table_id=:rid RETURNING id
    """), {"rid":rid}).scalar_one()
    second = _id()
    conn.execute(text("""
        INSERT INTO receipt_table_lines (id,receipt_table_id,line_index,raw_label,normalized_label,
            quantity,unit_price,line_total,external_article_code,article_match_status,
            logical_line_key,line_role,inventory_eligible)
        VALUES (:id,:rid,1,'GRILLWORST','GRILLWORST',1,2,2,'101','unmatched',:key,'product',1)
    """), {"id":second,"rid":rid,"key":_id()})
    campaign = _id()
    conn.execute(text("""
        INSERT INTO receipt_table_lines (id,receipt_table_id,line_index,raw_label,normalized_label,
            quantity,unit_price,line_total,external_article_code,article_match_status,
            logical_line_key,line_role,inventory_eligible)
        VALUES (:id,:rid,2,'MINI','MINI',1,0,0,'0','unmatched',:key,'metadata',0)
    """), {"id":campaign,"rid":rid,"key":_id()})
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "synthetic.json"
        pdf = b"%PDF-1.4\nsynthetic item discount\n%%EOF"
        envelope = RetailerReceiptEnvelope(provider="ah",external_receipt_id="ci-item-discount",
            receipt={"totalAmount":"3.80","purchaseAt":str(day),"discountTotal":"1.20",
                     "subtotalProducts":{"amount":"5.00"},
                     "discounts":[{"name":"LU BISCUIT","amount":{"amount":"-0.70"}},
                                  {"name":"AHGRILLWPL","amount":{"amount":"-0.50"}}],
                     "_ah_pdf_sha256":hashlib.sha256(pdf).hexdigest(),
                     "items":[{"name":"BISCUIT","articleNumber":"100","quantity":1,
                               "unitPrice":"3.00","lineTotal":"3.00"},
                              {"name":"GRILLWORST","articleNumber":"101","quantity":1,
                               "unitPrice":"2.00","lineTotal":"2.00"},
                              {"name":"MINI","articleNumber":"0","quantity":1,
                               "lineTotal":"0.00"}]})
        raw = envelope.stable_json_bytes()
        path.write_bytes(raw)
        conn.execute(text("""
            UPDATE raw_receipts SET storage_path=:path,sha256_hash=:digest
            WHERE id=(SELECT raw_receipt_id FROM receipt_tables WHERE id=:rid)
        """), {"path":str(path),"digest":hashlib.sha256(raw).hexdigest(),"rid":rid})
        def repair(owner=home):
            return repair_verified_ah_item_discounts(conn,root,household_id=owner,receipt_id=rid)
        assert not repair(), "Missing original PDF must not allocate"
        original_pdf_path(path).write_bytes(pdf)
        pdf_text = ("AANTAL OMSCHRIJVING PRIJS BEDRAG\n"
                    "1 BISCUIT 3,00 BB\n1 GRILLWORST 2,00 BB\n1 MINI 0,00\n"
                    "3 SUBTOTAAL 5,00\nBBOX LU BISCUIT -0,70\nBBOX AHGRILLWPL -0,50\n"
                    "UW VOORDEEL 1,20\nSUBTOTAAL 3,80\nTOTAAL 3,80\nBETAALD MET:\nPINNEN 3,80")
        with patch.object(text_extraction,"_extract_pdf_text",return_value=pdf_text):
            assert not repair(), "Existing downstream batch must block repair"
            # Remove only the synthetic unprocessed fixture batch.
            conn.execute(text("DELETE FROM purchase_import_batches WHERE id=:id AND household_id=:home"),
                         {"id":batch,"home":home})
            assert not repair(_seed_household(conn))
            conn.execute(text("UPDATE receipt_table_lines SET corrected_quantity=1 WHERE id=:id"),{"id":first})
            assert not repair()
            conn.execute(text("UPDATE receipt_table_lines SET corrected_quantity=NULL WHERE id=:id"),{"id":first})
            conn.execute(text("UPDATE receipt_table_lines SET line_total=4 WHERE id=:id"),{"id":first})
            assert not repair()
            conn.execute(text("UPDATE receipt_table_lines SET line_total=3 WHERE id=:id"),{"id":first})
            # A nonzero price or a physical role on a campaign row is
            # not the zero/missing metadata representation.
            conn.execute(text("UPDATE receipt_table_lines SET unit_price=1 WHERE id=:id"),{"id":campaign})
            assert not repair()
            conn.execute(text("UPDATE receipt_table_lines SET unit_price=0,line_role='product',inventory_eligible=1 WHERE id=:id"),{"id":campaign})
            assert not repair()
            conn.execute(text("UPDATE receipt_table_lines SET line_role='metadata',inventory_eligible=0 WHERE id=:id"),{"id":campaign})
            assert repair() == 2
            assert not repair(), "Repair must be idempotent"
        rows = conn.execute(text("""
            SELECT id,line_total,unit_price,discount_amount,inventory_eligible
            FROM receipt_table_lines WHERE receipt_table_id=:rid ORDER BY line_index
        """),{"rid":rid}).mappings().all()
        assert [row["id"] for row in rows] == [first,second,campaign]
        assert [row["line_total"] for row in rows] == [Decimal("3"),Decimal("2"),Decimal("0")]
        assert [row["discount_amount"] for row in rows] == [Decimal("-0.70"),Decimal("-0.50"),None]
        assert [row["inventory_eligible"] for row in rows] == [1,1,0]
        assert rows[-1]["unit_price"] == Decimal(0)
        header = conn.execute(text("SELECT total_amount,discount_total FROM receipt_tables WHERE id=:rid"),
                              {"rid":rid}).mappings().one()
        assert header["total_amount"]==Decimal("3.80") and header["discount_total"]==0
        assert path.read_bytes()==raw and original_pdf_path(path).read_bytes()==pdf
        assert conn.execute(text("SELECT COUNT(*) FROM inventory_events WHERE household_id=:home"),{"home":home}).scalar_one()==0
    print("PR745_AH_ITEM_DISCOUNT_POSTGRESQL_GREEN")


def _prove_ah_empty_sync_recovers_preimport(conn):
    from app.services.ah_import_outcomes import read_ah_outcome, save_ah_outcome

    class FixtureEngine:
        def begin(self):
            return nullcontext(conn)

    home = _seed_household(conn)
    owners = [_id(), _id()]
    for owner in owners:
        conn.execute(text("""
            INSERT INTO app_users (id,email,password,created_at,updated_at)
            VALUES (:id,:email,'ci-only-fixture',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """), {"id": owner, "email": owner + "@example.test"})
    engine = FixtureEngine()
    for owner in owners:
        save_ah_outcome(engine, home, owner, failure="sync_unavailable",
                        sync_diagnostic="sync_list_timeout")
    clean = {
        "receipts_new": 0, "receipts_processed": 0, "receipts_failed": 0,
        "receipts_found": 3, "receipts_skipped_known": 3,
        "receipts_skipped_household_known": 0, "receipts": [], "errors": [],
    }
    # Unaccounted scan must not clear the error, nor touch the other owner.
    save_ah_outcome(engine, home, owners[0], result={**clean, "receipts_skipped_known": 2})
    assert read_ah_outcome(conn, home, owners[0])["status"] == "failed"
    save_ah_outcome(engine, home, owners[0], result={
        **clean, "receipts_skipped_known": 2, "source_pdf_backfill": {"stored": 1},
    })
    assert read_ah_outcome(conn, home, owners[0])["status"] == "failed"
    save_ah_outcome(engine, home, owners[0], result=clean)
    recovered = read_ah_outcome(conn, home, owners[0])
    assert recovered["status"] == "completed" and not recovered["reasons"], recovered
    assert recovered["scan_counts"]["receipts_found"] == 3
    assert recovered["source_pdf_backfill"]["stored"] == 1
    assert read_ah_outcome(conn, home, owners[1])["status"] == "failed"

    # Existing meaningful partial import evidence must survive empty checks.
    save_ah_outcome(engine, home, owners[0], result={
        "receipts_new": 1, "receipts_processed": 0, "receipts_failed": 1,
        "errors": [{"reason_code": "missing_article_lines"}],
    })
    previous = read_ah_outcome(conn, home, owners[0])
    save_ah_outcome(engine, home, owners[0], result=clean)
    assert read_ah_outcome(conn, home, owners[0]) == previous
    save_ah_outcome(engine, home, owners[1], failure="sync_failed")
    previous = read_ah_outcome(conn, home, owners[1])
    save_ah_outcome(engine, home, owners[1], result=clean)
    assert read_ah_outcome(conn, home, owners[1]) == previous
    print("PR745_AH_EMPTY_SYNC_RECOVERY_POSTGRESQL_GREEN")


def _prove_pr745_exclusive_ah_redemption_import(conn, *, scope="legacy", concurrent_probe=None):
    """Use the production import/duplicate/PDF path in the rollback-only fixture."""
    import base64
    from contextlib import contextmanager
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.retailer_receipts.source_document_evidence import observe_original_pdf
    from app.services import ah_pdf_fallback, retailer_receipt_import_service as importer
    from app.services.loyalty_stamp_transaction_service import sync_loyalty_stamp_transactions_for_receipt_table

    home = _seed_household(conn)
    assert scope in {"legacy", "historical", "current"}
    day = date(2026, 1, 3)
    if scope != "legacy":
        assert activate_cutover_for_new_onboarding(conn, household_id=home)
        cutoff = read_household_cutover(conn, home)
        day = cutoff if scope == "current" else cutoff - timedelta(days=1)
    purchased = f"{day.isoformat()}T11:00:00"
    pdf = b"%PDF-1.4\nsynthetic zero purchase\n%%EOF"
    pdf_text = ("AANTAL OMSCHRIJVING PRIJS BEDRAG\n0 SUBTOTAAL 0,00\nTOTAAL 0,00\n"
                "BETAALD MET:\nKOOPZEGELS 25,00\nTERUG:\nRETOUR PIN 25,00\nPOI: TEST")
    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-exclusive-redemption-"+scope,
        receipt={"dateTime":purchased, "totalAmount":0, "total":{"amount":0},
                 "products":[], "subtotalProducts":{"quantity":0,"amount":{"amount":0}},
                 "returnPayment":{"method":"PIN","amount":{"amount":25}},
                 "_sourcePdfDataUrl":"data:application/pdf;base64,"+base64.b64encode(pdf).decode()})
    summary = SimpleNamespace(receipt_id=source.external_receipt_id, date_time=purchased, total_amount=0)
    parsed = SimpleNamespace(is_receipt=True, store_name="Albert Heijn",
        purchase_at=purchased, total_amount=0, parser_diagnostics={},
        lines=[{"raw_label":"Totaal","line_type":"total","line_total":0}])
    with patch.object(ah_pdf_fallback, "_extract_pdf_text", return_value=pdf_text), \
         patch.object(ah_pdf_fallback, "parse_receipt_content", return_value=parsed):
        envelope = ah_pdf_fallback.prepare_authenticated_ah_pdf_fallback(source, summary)

    class RollbackEngine:
        dialect = conn.dialect

        @contextmanager
        def begin(self):
            with conn.begin_nested():
                yield conn

        @contextmanager
        def connect(self):
            yield conn

    # The real advisory lock uses a distinct connection; the import writes
    # stay on the fixture connection with its enclosing rollback transaction.
    actual_lock = importer._ah_receipt_identity_lock
    with TemporaryDirectory(prefix="ci-exclusive-redemption-") as directory, \
         patch.object(importer, "_ah_receipt_identity_lock",
                      side_effect=lambda _engine, owner, external_id: actual_lock(conn.engine, owner, external_id)), \
         patch("app.services.article_recognition_background_worker.signal_receipt_committed"):
        root = Path(directory)
        first = importer.import_retailer_receipt(RollbackEngine(), root,
            household_id=home, envelope=envelope, trusted_ah_pdf_fallback=True)
        assert not first["duplicate"] and first["source_pdf_status"] == "stored", first
        assert first["parse_status"] == "review_needed", first
        receipt_id = first["receipt_table_id"]
        repeat = importer.import_retailer_receipt(RollbackEngine(), root,
            household_id=home, envelope=envelope, trusted_ah_pdf_fallback=True)
        assert repeat["duplicate"] and repeat["duplicate_reason"] == "exact_ah_external_identity", repeat
        assert repeat["receipt_table_id"] == receipt_id
        rows = conn.execute(text("""
            SELECT raw_label,line_role,inventory_eligible,line_total,matched_article_id
            FROM receipt_table_lines WHERE receipt_table_id=:receipt ORDER BY line_index
        """), {"receipt":receipt_id}).mappings().all()
        assert [row["raw_label"] for row in rows] == ["Retourbetaling", "Koopzegels verzilverd"], rows
        assert all(row["line_role"]=="financial" and row["inventory_eligible"]==0
                   and row["line_total"]==25 and row["matched_article_id"] is None for row in rows), rows
        stored = conn.execute(text("""
            SELECT rr.storage_path,rr.sha256_hash,rt.total_amount,rt.parse_status
            FROM receipt_tables rt JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id
            WHERE rt.id=:receipt AND rt.household_id=:home
        """), {"receipt":receipt_id,"home":home}).mappings().one()
        assert stored["total_amount"]==0 and stored["parse_status"]=="review_needed"
        raw_path = Path(stored["storage_path"])
        raw = raw_path.read_bytes()
        assert hashlib.sha256(raw).hexdigest()==stored["sha256_hash"]
        persisted = RetailerReceiptEnvelope.model_validate_json(raw)
        assert observe_original_pdf(raw_path, root, persisted.receipt, stored["sha256_hash"]) == ("verified_sha256",pdf)
        sync_loyalty_stamp_transactions_for_receipt_table(conn, receipt_id)
        for table in ("receipt_tables","raw_receipts","household_articles","inventory_events","loyalty_stamp_transactions"):
            expected = 1 if table in ("receipt_tables","raw_receipts") else 0
            assert conn.execute(text(f"SELECT COUNT(*) FROM {table} WHERE household_id=:home"),{"home":home}).scalar_one()==expected, table
        if concurrent_probe is None:
            _prove_a6_financial_disposition(
                conn, home=home, receipt_id=receipt_id, root=root, raw_path=raw_path,
                raw=raw, pdf=pdf, pdf_text=pdf_text, parsed=parsed, scope=scope,
            )
        else:
            assert scope == "current"
            concurrent_probe(conn, home=home, receipt_id=receipt_id, root=root,
                             raw_path=raw_path, raw=raw, pdf=pdf, pdf_text=pdf_text, parsed=parsed)
    print("PR745_EXCLUSIVE_AH_REDEMPTION_POSTGRESQL_GREEN", scope)


def _prove_a6_financial_disposition(conn, *, home, receipt_id, root, raw_path,
                                    raw, pdf, pdf_text, parsed, scope):
    """Real PostgreSQL and production source/route logic; synthetic PDF parser boundary.

    The caller owns a rollback-only fixture. Neither the proof reader nor the
    disposition writer is mocked. Session lookup is replaced with a fixture
    authority, while the actual entity ownership lookup and role gate run.
    """
    from app import main
    from app.api import kassa_pagination_routes as kassa
    from app.integrations.retailer_receipts.source_document_evidence import original_pdf_path
    from app.maintenance import ah_pdf_comparison, clean_household_import_quality as quality
    from app.receipt_ingestion.service_parts import text_extraction
    from app.services import receipt_lifecycle_foundation_service as lifecycle

    actor = _id()
    foreign = _seed_household(conn)
    context = {"active_household_id": home, "display_role": "admin", "user_id": actor}
    pdf_path = original_pdf_path(raw_path)
    assert classify_receipt_for_household(conn, household_id=home, receipt_table_id=receipt_id) == scope

    class FixtureEngine:
        def begin(self):
            return nullcontext(conn)
        def connect(self):
            return nullcontext(conn)

    def authority(token, owner):
        assert token == "ci-token"
        if owner != context["active_household_id"]:
            raise HTTPException(status_code=403, detail="Fixture household denied")
        return dict(context)

    def projection(handled=False):
        result = kassa.list_kassa_receipts_page(
            householdId=home, page=1, page_size=10, focus_receipt_id="",
            winkel="", datum="", totaal="", artikelen="", status="", zoek="",
            time_zone="UTC", sort_key="date", sort_direction="desc",
            initialize=False, financially_handled=handled, authorization="ci-token",
        )
        return {str(row["receipt_table_id"]) for row in result["items"]}, result["total"]

    def dispositions():
        return conn.execute(text("""
            SELECT source_version, handled_by, handled_at
            FROM receipt_financial_dispositions
            WHERE household_id=:home AND receipt_table_id=:rid
        """), {"home": home, "rid": receipt_id}).mappings().all()

    def domain_facts():
        # Include every column, not only counts, for the household-local domain.
        facts = {}
        for table in (
            "receipt_tables", "raw_receipts", "purchase_import_batches",
            "household_articles", "inventory", "inventory_events",
            "household_historical_auto_stock_baselines",
            "household_historical_purchase_cadences", "loyalty_stamp_transactions",
        ):
            facts[table] = conn.execute(text(
                f"SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY CAST(to_jsonb(t) AS text)), '[]'::jsonb) "
                f"FROM {table} t WHERE household_id=:home"
            ), {"home": home}).scalar_one()
        facts["receipt_lines"] = conn.execute(text("""
            SELECT COALESCE(jsonb_agg(to_jsonb(l) ORDER BY l.id), '[]'::jsonb)
            FROM receipt_table_lines l JOIN receipt_tables rt ON rt.id=l.receipt_table_id
            WHERE rt.household_id=:home
        """), {"home": home}).scalar_one()
        return facts

    registered = [route for route in main.app.routes
                  if getattr(route, "path", "") == "/api/receipts/{receipt_table_id}/financial-disposition"
                  and "POST" in (getattr(route, "methods", set()) or set())]
    assert len(registered) == 1 and registered[0].endpoint is main.handle_financial_receipt

    def handle():
        return registered[0].endpoint(receipt_id, "ci-token")

    def denied(action, status):
        try:
            action()
        except HTTPException as exc:
            assert exc.status_code == status, (exc.status_code, exc.detail)
        else:
            raise AssertionError("Disallowed financial disposition accepted")

    with (
        patch.object(main, "engine", FixtureEngine()),
        patch.object(main, "require_household_context", side_effect=authority),
        patch.object(main, "resolve_authorized_household_id", return_value=home),
        patch.object(kassa, "engine", FixtureEngine()),
        patch.object(text_extraction, "_extract_pdf_text", return_value=pdf_text),
        patch.object(ah_pdf_comparison, "parse_original_pdf", return_value=parsed),
        patch.dict(os.environ, {"RETAILER_RECEIPT_STORAGE_ROOT": str(root)}),
    ):
        before = domain_facts()
        proof = quality.read_verified_ah_financial_action(
            conn, household_id=home, receipt_id=receipt_id, roots=(root,),
        )
        assert proof is not None, "Production source proof did not verify synthetic settlement"
        assert not dispositions()
        assert projection(True) == (set(), 0)
        if scope != "current":
            denied(handle, 409)
            assert not dispositions() and domain_facts() == before
            assert (receipt_id in projection()[0]) == (scope == "legacy")
            print("PR745_A6_NONCURRENT_REJECTED_GREEN", scope)
            return

        assert projection() == ({receipt_id}, 1)
        context["display_role"] = "viewer"
        denied(handle, 403)
        context["display_role"] = "lid"
        context["active_household_id"] = foreign
        denied(handle, 403)
        context["active_household_id"] = home
        denied(lambda: lifecycle.record_financial_receipt_disposition(
            conn, household_id=foreign, receipt_id=receipt_id, actor_id=actor, roots=(root,),
        ), 409)
        denied(lambda: lifecycle.record_financial_receipt_disposition(
            conn, household_id=home, receipt_id=receipt_id, actor_id="", roots=(root,),
        ), 403)
        # Reusing ordinary approval is forbidden even before the financial action.
        for override in (True, False):
            denied(lambda: main._approve_receipt_table_in_transaction(
                conn, receipt_id, user_email="ci@example.test", allow_totals_override=override,
            ), 409)
        pdf_path.write_bytes(pdf + b"\nchanged")
        try:
            denied(handle, 409)
        finally:
            pdf_path.write_bytes(pdf)
        assert not dispositions() and domain_facts() == before
        # A successful writer inside a savepoint must roll back completely.
        with conn.begin_nested() as sp:
            assert handle()["financially_handled"] is True
            assert len(dispositions()) == 1
            sp.rollback()
        assert not dispositions() and domain_facts() == before
        assert projection() == ({receipt_id}, 1)
        first = handle()
        assert first == {"receipt_table_id": receipt_id, "financially_handled": True,
                         "already_handled": False}, first
        stored = [dict(row) for row in dispositions()]
        assert len(stored) == 1 and stored[0]["handled_by"] == actor
        assert len(stored[0]["source_version"]) == 64 and stored[0]["handled_at"] is not None
        context["display_role"] = "admin"
        assert handle()["already_handled"] is True
        assert [dict(row) for row in dispositions()] == stored
        assert projection() == (set(), 0)
        assert projection(True) == ({receipt_id}, 1)
        assert lifecycle.read_financial_receipt_dispositions(
            conn, household_id=foreign, roots=(root,),
        ) == {}
        assert domain_facts() == before
        assert raw_path.read_bytes() == raw and pdf_path.read_bytes() == pdf
        # Exact source and line evidence must still be valid on every read.
        pdf_path.write_bytes(pdf + b"\nchanged")
        try:
            assert projection() == ({receipt_id}, 1)
            assert projection(True) == (set(), 0)
            denied(handle, 409)
        finally:
            pdf_path.write_bytes(pdf)
        with conn.begin_nested() as sp:
            conn.execute(text("""
                UPDATE receipt_table_lines SET line_total=line_total+1
                WHERE receipt_table_id=:rid AND line_index=0
            """), {"rid": receipt_id})
            assert projection() == ({receipt_id}, 1)
            assert projection(True) == (set(), 0)
            denied(handle, 409)
            sp.rollback()
        assert [dict(row) for row in dispositions()] == stored
        assert domain_facts() == before
        assert projection(True) == ({receipt_id}, 1)
    print("PR745_A6_CURRENT_DISPOSITION_POSTGRESQL_GREEN")


def _prove_pr745_ah_campaign_source_repair(conn, label='DISNEY ZEGEL', retailer='ah'):
    """Real stored source, wrong legacy role, guarded baseline expiration."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.services.historical_household_stock_writer import refresh_automatic_historical_stock

    store = 'Albert Heijn' if retailer == 'ah' else 'Jumbo'
    amount = 0 if retailer == 'ah' else 0.20
    unit_price = 0 if retailer == 'ah' else 0.10
    code = '0' if retailer == 'ah' else None
    repaired_key = 'repaired_ah_campaign_lines' if retailer == 'ah' else 'repaired_jumbo_digital_stamp_lines'
    home = _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    cutoff = read_household_cutover(conn, home)
    provider, connection = _seed_provider_and_connection(conn, home)
    rid, _ = _seed_receipt(conn, household_id=home, provider_id=provider,
        connection_id=connection, store=store, purchase_date=cutoff-timedelta(days=1),
        approved=False, with_line=True)
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path=:retailer
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:rid AND rs.id=rr.source_id AND rr.household_id=:home AND rs.household_id=:home
    """), {"rid":rid,"home":home,"retailer":retailer})
    conn.execute(text("""
        UPDATE receipt_table_lines SET raw_label=:label,normalized_label=:normalized,
            quantity=2,unit_price=:unit_price,line_total=:amount,external_article_code=:code,
            line_role='product',inventory_eligible=1
        WHERE receipt_table_id=:rid
    """), {"rid":rid,"label":label,"normalized":label.lower(), "amount":amount, "unit_price":unit_price, "code":code})
    conn.execute(text("""
        INSERT INTO receipt_table_lines (id,receipt_table_id,line_index,raw_label,normalized_label,
            quantity,unit,unit_price,line_total,article_match_status,logical_line_key,
            external_article_code,line_role,inventory_eligible)
        VALUES (:id,:rid,1,'CI milk','ci milk',1,'stuk',2,2,'unmatched',:key,'123','product',1)
    """), {"id":_id(),"rid":rid,"key":_id()})
    first = refresh_automatic_historical_stock(conn, household_id=home)
    assert first["created"]==2,first
    aid = conn.execute(text("SELECT matched_article_id FROM receipt_table_lines WHERE receipt_table_id=:rid AND raw_label=:label"),
                       {"rid":rid,"label":label}).scalar_one()
    assert aid
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"source.json"
        if retailer == "ah":
            receipt = {"totalAmount":"2.00","purchaseAt":str(cutoff-timedelta(days=1)),
                       "items":[{"name":label,"articleNumber":0,"quantity":2,"lineTotal":"0.00"},
                                {"name":"CI milk","articleNumber":123,"quantity":1,"unitPrice":"2.00","lineTotal":"2.00"}]}
        else:
            receipt = {"transactionId":"ci-campaign","purchaseDateTime":str(cutoff-timedelta(days=1))+"T12:00:00",
                       "grandTotal":"2.20","discountTotal":"0.00","depositTotal":"0.00",
                       "items":[{"description":label,"lineType":"product","quantity":2,"unitPrice":"0.10","lineTotal":"0.20"},
                                {"description":"CI milk","lineType":"product","quantity":1,"unitPrice":"2.00","lineTotal":"2.00"}]}
        envelope=RetailerReceiptEnvelope(provider=retailer,external_receipt_id="ci-campaign",receipt=receipt)
        raw=envelope.model_dump_json().encode()
        path.write_bytes(raw)
        digest=hashlib.sha256(raw).hexdigest()
        conn.execute(text("""
            UPDATE raw_receipts rr SET storage_path=:path,sha256_hash=:digest
            FROM receipt_tables rt WHERE rt.id=:rid AND rt.raw_receipt_id=rr.id
              AND rr.household_id=:home
        """), {"path":str(path),"digest":digest,"rid":rid,"home":home})
        # Match the actual Compose retailer root; the generic receipt root
        # must not be used to admit or reject a digital retailer source.
        with patch.dict(os.environ, {"RETAILER_RECEIPT_STORAGE_ROOT": tmp,
                                     "RECEIPT_STORAGE_ROOT": str(Path(tmp) / "wrong-root")}):
            # Tampering must not remove any stock.
            path.write_bytes(raw+b" ")
            denied=refresh_automatic_historical_stock(conn,household_id=home)
            assert denied[repaired_key]==0 and denied["expired"]==0,denied
            path.write_bytes(raw)
            # A user validation must block the automatic role repair.
            conn.execute(text("UPDATE receipt_table_lines SET is_validated=TRUE WHERE receipt_table_id=:rid AND raw_label=:label"),{"rid":rid,"label":label})
            denied=refresh_automatic_historical_stock(conn,household_id=home)
            assert denied[repaired_key]==0 and denied["expired"]==0,denied
            conn.execute(text("UPDATE receipt_table_lines SET is_validated=FALSE WHERE receipt_table_id=:rid AND raw_label=:label"),{"rid":rid,"label":label})
            # Realistic legacy state: a private article has a Catalogus
            # link, but the original campaign line has no confirmed product.
            from app.services.global_product_service import get_or_create_global_product
            product = get_or_create_global_product(
                conn, gtin=None, name="CI campaign linked " + _id(), source="ci",
            )
            conn.execute(text("""
                UPDATE household_articles SET global_product_id=:product
                WHERE id=:aid AND household_id=:home
            """), {"product":product,"aid":aid,"home":home})
            repaired=refresh_automatic_historical_stock(conn,household_id=home)
            assert repaired[repaired_key]==1,repaired
            assert repaired["expired"]==1,repaired
            again=refresh_automatic_historical_stock(conn,household_id=home)
            assert again[repaired_key]==0 and again["expired"]==0,again
        assert path.read_bytes()==raw
    line=conn.execute(text("""
        SELECT line_role,inventory_eligible,matched_article_id,line_total,external_article_code
        FROM receipt_table_lines WHERE receipt_table_id=:rid AND raw_label=:label
    """), {"rid":rid,"label":label}).one()
    assert tuple(line[:3])==("metadata" if retailer == "ah" else "loyalty",0,None),line
    assert float(line[3]) == amount and line[4] == code,line
    if retailer == "jumbo":
        rows = conn.execute(text("""
            SELECT receipt_line_id, quantity, unit_price, line_total FROM loyalty_stamp_transactions
            WHERE household_id=:home AND receipt_table_id=:rid
        """), {"home": home, "rid": rid}).all()
        assert len(rows) == 1 and tuple(float(v) for v in rows[0][1:]) == (2, 0.10, 0.20), rows
    assert conn.execute(text("SELECT COALESCE(SUM(aantal),0) FROM inventory WHERE household_id=:home"),
                        {"home":home}).scalar_one()==1
    assert conn.execute(text("SELECT COUNT(*) FROM inventory_events WHERE household_id=:home AND household_article_id=:aid"),
                        {"home":home,"aid":aid}).scalar_one()==0
    assert conn.execute(text("SELECT COUNT(*) FROM household_articles WHERE id=:aid AND household_id=:home"),
                        {"aid":aid,"home":home}).scalar_one()==1
    assert conn.execute(text("""
        SELECT global_product_id FROM household_articles
        WHERE id=:aid AND household_id=:home
    """), {"aid":aid,"home":home}).scalar_one()==product
    print("PR745_AH_CAMPAIGN_SOURCE_REPAIR_NO_STOCK_GREEN" if retailer == "ah" else "JUMBO_STAMP_SOURCE_REPAIR_NO_STOCK_GREEN")


def _prove_pr745_older_receipt_identity_calendar(conn):
    from app.services.historical_household_stock_writer import refresh_automatic_historical_stock
    from app.services.receipt_historical_import_policy import historical_history_start_date
    from app.services.historical_household_purchase_cadence import read_historical_household_purchase_cadence

    home = _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    cutoff = read_household_cutover(conn, home)
    start = historical_history_start_date(cutoff)
    provider, connection = _seed_provider_and_connection(conn, home)
    def receipt(day, qty):
        rid, _ = _seed_receipt(conn, household_id=home, provider_id=provider,
            connection_id=connection, store="Albert Heijn", purchase_date=day,
            approved=False, with_line=True)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path='ah'
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:rid AND rs.id=rr.source_id AND rr.household_id=:home AND rs.household_id=:home
        """), {"rid": rid, "home": home})
        conn.execute(text("""
            UPDATE receipt_table_lines SET raw_label='CI archive calendar',
                normalized_label='ci archive calendar', quantity=:qty,
                external_article_code='ci-archive-calendar', line_role='product', inventory_eligible=1
            WHERE receipt_table_id=:rid
        """), {"qty": qty, "rid": rid})
        return rid
    old = receipt(start-timedelta(days=1), 99)
    first = refresh_automatic_historical_stock(conn, household_id=home)
    aid = conn.execute(text("SELECT matched_article_id FROM receipt_table_lines WHERE receipt_table_id=:rid"),
                       {"rid": old}).scalar_one()
    assert aid, first
    assert first["older_history_article_coverage"]["linked_lines"] == 1
    def stock():
        return tuple(conn.execute(text("""
            SELECT (SELECT COUNT(*) FROM household_articles WHERE household_id=:home),
                   (SELECT COALESCE(SUM(aantal),0) FROM inventory WHERE household_id=:home),
                   (SELECT COUNT(*) FROM inventory_events WHERE household_id=:home)
        """), {"home": home}).one())
    assert stock() == (1, 0, 0), first
    recent = receipt(start, 2)
    second = refresh_automatic_historical_stock(conn, household_id=home)
    assert conn.execute(text("SELECT matched_article_id FROM receipt_table_lines WHERE receipt_table_id=:rid"),
                        {"rid": recent}).scalar_one() == aid
    assert stock() == (1, 2, 1), second
    cadence = read_historical_household_purchase_cadence(conn, household_id=home, household_article_id=aid)
    assert cadence["purchase_day_count"] == 2 and cadence["average_repurchase_interval_days"] == 1, cadence
    again = refresh_automatic_historical_stock(conn, household_id=home)
    assert stock() == (1, 2, 1) and again["cadences_written"] == 0, again
    print("PR745_OLDER_DIGITAL_IDENTITY_CALENDAR_NO_STOCK_GREEN")



def _prove_pr745_older_confirmed_catalog_merge(conn, *, manual_variant=False):
    """Late exact confirmation merges old-only identity without importing old stock.

    The additional manual-variant case uses the real Artikelbeheer read
    projection and confirmation service, not a seeded link for the source.
    The existing historical writer is the same one used by the background
    recognition worker. Everything remains in the CI rollback transaction.
    """
    from app.services.global_product_service import get_or_create_global_product
    from app.services.historical_household_stock_writer import refresh_automatic_historical_stock
    from app.services.historical_household_duplicate_repair import _confirmed_catalog_candidates
    from app.services.historical_household_purchase_cadence import read_historical_household_purchase_cadence
    from app.services.receipt_historical_import_policy import historical_history_start_date
    from app.services.external_article_product_link_service import normalize_external_link_receipt_text

    home = _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    cutoff = read_household_cutover(conn, home)
    start = historical_history_start_date(cutoff)
    provider, connection = _seed_provider_and_connection(conn, home)
    sku = _id()
    retailer, store = ("lidl", "Lidl") if manual_variant else ("ah", "Albert Heijn")
    if manual_variant:
        # A unique, synthetically proven truncation variant with the same SKU.
        prefix = "CI " + _id()
        old_label = prefix + " proefartike"
        recent_label = prefix + " proefartikel"
    else:
        old_label = "CI archived variant " + _id()
        recent_label = "CI current variant " + _id()

    def receipt(day, label, qty):
        rid, _ = _seed_receipt(conn, household_id=home, provider_id=provider,
            connection_id=connection, store=store, purchase_date=day,
            approved=False, with_line=True)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path=:retailer
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:rid AND rs.id=rr.source_id AND rr.household_id=:home AND rs.household_id=:home
        """), {"rid": rid, "home": home, "retailer": retailer})
        conn.execute(text("""
            UPDATE receipt_table_lines SET raw_label=:label, normalized_label=:normalized,
                quantity=:qty, external_article_code=:sku, line_role='product', inventory_eligible=1
            WHERE receipt_table_id=:rid
        """), {"rid": rid, "label": label, "normalized": normalize_external_link_receipt_text(label),
               "qty": qty, "sku": sku})
        return rid

    def line(rid):
        return dict(conn.execute(text("""
            SELECT matched_article_id, matched_global_product_id, raw_label, quantity,
                   line_total, external_article_code
            FROM receipt_table_lines WHERE receipt_table_id=:rid
        """), {"rid": rid}).mappings().one())

    def stock():
        return tuple(conn.execute(text("""
            SELECT (SELECT COALESCE(SUM(aantal),0) FROM inventory WHERE household_id=:home),
                   (SELECT COUNT(*) FROM inventory_events WHERE household_id=:home),
                   (SELECT COUNT(*) FROM household_historical_auto_stock_baselines WHERE household_id=:home)
        """), {"home": home}).one())

    old = receipt(start-timedelta(days=1), old_label, 99)
    first = refresh_automatic_historical_stock(conn, household_id=home)
    old_before = line(old)
    old_id = old_before["matched_article_id"]
    assert old_id and old_before["matched_global_product_id"] is None, first
    assert stock() == (0, 0, 0)

    product = get_or_create_global_product(conn, gtin=None, name=recent_label, source="ci")

    def confirm(label):
        conn.execute(text("""
            INSERT INTO ed2_receipt_family_links
                (retailer_code,receipt_text_normalized,external_article_code,
                 global_product_id,match_mode,confirmed_by,confirmed_at)
            VALUES (:retailer,:label,:sku,:product,'same_product','ci',CURRENT_TIMESTAMP)
        """), {"retailer": retailer, "label": normalize_external_link_receipt_text(label),
               "sku": sku, "product": product})

    confirm(recent_label)
    recent = receipt(start, recent_label, 2)
    second = refresh_automatic_historical_stock(conn, household_id=home)
    recent_before = line(recent)
    anchor = recent_before["matched_article_id"]
    assert anchor and anchor != old_id and recent_before["matched_global_product_id"] == product, second
    assert line(old) == old_before and stock() == (2, 1, 1)
    if manual_variant:
        from app.services.external_unlinked_articles_service import list_all_external_articles
        from app.services.proven_exact_receipt_name_service import (
            manually_match_confirmed_receipt,
        )
        from app.services.catalog_identity_resolution_service import resolve_strict_confirmed_receipt_identity

        def overview():
            return [row for row in list_all_external_articles(conn=conn)["items"]
                    if row["retailer_code"] == retailer
                    and row["receipt_article_number"] == sku]

        # The real read projection, actual stored receipt sources and
        # deliberately created confirmed target are the only evidence.
        rows = overview()
        assert len(rows) == 2, rows
        source, target = (
            next(row for row in rows
                 if row["receipt_line_text"] == normalize_external_link_receipt_text(label))
            for label in (old_label, recent_label)
        )
        assert source["identity_status"] == "not_identified", source
        assert source["automatic_match_review_reason"], source
        assert not source["article_code"] and not source["identity_catalog_product_id"], source
        assert target["identity_status"] == "catalog_linked", target
        assert target["identity_catalog_product_id"] == str(product), target
        assert resolve_strict_confirmed_receipt_identity(
            conn, retailer_code=retailer, external_article_code=sku,
            receipt_text=old_label) is None
        before_match_stock = stock()
        # The test actor chooses the known synthetic target through the
        # existing production Matchen service. Never execute this against
        # a real household or use it to automatically infer equivalence.
        result = manually_match_confirmed_receipt(
            conn, source_receipt_item_id=source["id"],
            target_receipt_item_id=target["id"], actor_id="ci-variant-reviewer",
        )
        assert result == {"ok": True, "linked": 1, "barcode_written": False,
                          "catalog_product_id": str(product)}, result
        assert line(old) == old_before and line(recent) == recent_before
        assert stock() == before_match_stock
        assert resolve_strict_confirmed_receipt_identity(
            conn, retailer_code=retailer, external_article_code=sku,
            receipt_text=old_label) == str(product)
        assert resolve_strict_confirmed_receipt_identity(
            conn, retailer_code=retailer, external_article_code=sku,
            receipt_text=recent_label) == str(product)
        confirmed_rows = overview()
        assert len(confirmed_rows) == 2
        assert all(row["identity_status"] == "catalog_linked"
                   and row["identity_catalog_product_id"] == str(product)
                   for row in confirmed_rows), confirmed_rows
        assert conn.execute(text("""
            SELECT COUNT(*) FROM auth_audit_log
            WHERE actor_user_id='ci-variant-reviewer'
              AND action='catalog.ed2.manual_receipt_match.confirmed'
              AND reason='explicit_same_sku_label_variant_v1'
        """)).scalar_one() == 1
        # A second confirmation must fail closed at the source status;
        # it cannot make a second central link or audit record.
        try:
            manually_match_confirmed_receipt(
                conn, source_receipt_item_id=source["id"],
                target_receipt_item_id=target["id"], actor_id="ci-variant-reviewer",
            )
        except ValueError as error:
            assert "niet meer ongeïdentificeerd" in str(error), error
        else:
            raise AssertionError("Already matched source accepted a second confirmation")
        assert conn.execute(text("""
            SELECT COUNT(*) FROM ed2_receipt_family_links
            WHERE retailer_code=:retailer AND external_article_code=:sku
              AND global_product_id=:product
        """), {"retailer": retailer, "sku": sku, "product": product}).scalar_one() == 2
        assert conn.execute(text("""
            SELECT COUNT(*) FROM auth_audit_log
            WHERE actor_user_id='ci-variant-reviewer'
              AND action='catalog.ed2.manual_receipt_match.confirmed'
              AND reason='explicit_same_sku_label_variant_v1'
        """)).scalar_one() == 1
    else:
        confirm(old_label)

    def candidates():
        articles = conn.execute(text("""
            SELECT * FROM household_articles WHERE household_id=:home
              AND COALESCE(status,'active')='active'
        """), {"home": home}).mappings().all()
        return _confirmed_catalog_candidates(conn, home, cutoff, articles)

    # Every reference still needs exact evidence. An additional current
    # reference or an unconfirmed older label must veto historical remapping.
    with conn.begin_nested() as sp:
        current = receipt(cutoff, old_label, 1)
        conn.execute(text("""
            UPDATE receipt_table_lines SET matched_article_id=:article, article_match_status='matched'
            WHERE receipt_table_id=:rid
        """), {"article": old_id, "rid": current})
        assert candidates() == []
        sp.rollback()
    with conn.begin_nested() as sp:
        conn.execute(text("UPDATE receipt_table_lines SET raw_label='CI unconfirmed variant' WHERE receipt_table_id=:rid"),
                     {"rid": old})
        assert candidates() == []
        sp.rollback()
    proposed = candidates()
    assert len(proposed) == 1, proposed
    assert [str(row["id"]) for row in proposed[0][0]] == [str(anchor), str(old_id)], proposed
    assert proposed[0][1:] == ("confirmed_catalog_tuple", str(product)), proposed

    repaired = refresh_automatic_historical_stock(conn, household_id=home)
    assert repaired["canonical_repair"]["merged"] == 1, repaired
    assert repaired["canonical_repair"]["rebound_receipt_lines"] == 1, repaired
    old_after = {**old_before, "matched_article_id": anchor, "matched_global_product_id": product}
    assert line(old) == old_after and line(recent) == recent_before
    assert stock() == (2, 1, 1), repaired
    assert conn.execute(text("""
        SELECT status FROM household_articles WHERE id=:article AND household_id=:home
    """), {"article": old_id, "home": home}).scalar_one() == "inactive"
    cadence = read_historical_household_purchase_cadence(conn, household_id=home, household_article_id=anchor)
    assert cadence["purchase_day_count"] == 2 and cadence["average_repurchase_interval_days"] == 1, cadence
    again = refresh_automatic_historical_stock(conn, household_id=home)
    assert again["canonical_repair"]["merged"] == 0 and again["cadences_written"] == 0, again
    assert line(old) == old_after and line(recent) == recent_before and stock() == (2, 1, 1)
    if manual_variant:
        print("PR745_ARTIKELBEHEER_MANUAL_VARIANT_HISTORICAL_STOCK_CADENCE_GREEN")
    else:
        print("PR745_OLDER_CONFIRMED_CATALOG_MERGE_NO_STOCK_GREEN")


def _prove_pr745_lidl_multipack_bootstrap(conn):
    """Prove the existing historical writer links, counts and reuses a bundle."""
    from app.services.historical_household_stock_writer import (
        refresh_automatic_historical_stock, read_historical_stock_completion,
        read_historical_stock_processing, record_historical_stock_failure,
    )

    home = _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    cutoff = read_household_cutover(conn, home)
    provider, connection = _seed_provider_and_connection(conn, home)
    receipt, _ = _seed_receipt(
        conn, household_id=home, provider_id=provider, connection_id=connection,
        store="Lidl", purchase_date=cutoff - timedelta(days=1),
        approved=False, with_line=True,
    )
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path='lidl'
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:receipt AND rr.source_id=rs.id
          AND rr.household_id=:home AND rs.household_id=:home
    """), {"receipt": receipt, "home": home})
    conn.execute(text("""
        UPDATE receipt_table_lines
        SET raw_label='CI multipack', normalized_label='ci multipack',
            quantity=2, unit='4 x 1.5 l',
            external_article_code='ci-multipack-proof',
            line_role='product', inventory_eligible=1
        WHERE receipt_table_id=:receipt
    """), {"receipt": receipt})
    before = read_historical_stock_completion(conn, household_id=home)
    assert before["complete"] is False and before["unresolved_identity_lines"] == 1, before
    first = refresh_automatic_historical_stock(conn, household_id=home)
    assert first["status"] == "applied", first
    assert first["stock_completion"]["complete"] is True, first
    line = conn.execute(text("""
        SELECT matched_article_id, article_match_status, quantity, unit
        FROM receipt_table_lines WHERE receipt_table_id=:receipt
    """), {"receipt": receipt}).mappings().one()
    article = line["matched_article_id"]
    assert article and line["article_match_status"] == "matched", line
    assert int(line["quantity"]) == 2 and line["unit"] == "4 x 1.5 l", line
    def owned_state():
        return tuple(conn.execute(text("""
            SELECT (SELECT COUNT(*) FROM household_articles WHERE household_id=:home),
                   (SELECT COALESCE(SUM(aantal),0) FROM inventory
                     WHERE household_id=:home AND household_article_id=:article),
                   (SELECT COUNT(*) FROM inventory_events WHERE household_id=:home)
        """), {"home": home, "article": article}).one())
    expected = owned_state()
    assert expected == (1, 2, 1), expected
    again = refresh_automatic_historical_stock(conn, household_id=home)
    assert again["created"] == again["revised"] == 0, again
    assert owned_state() == expected
    assert again["stock_completion"]["complete"] is True, again
    # A different description under the same SKU is a separate private
    # identity, not a forced match, and its reliable purchase is booked.
    conflict, _ = _seed_receipt(
        conn, household_id=home, provider_id=provider, connection_id=connection,
        store="Lidl", purchase_date=cutoff - timedelta(days=2),
        approved=False, with_line=True,
    )
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path='lidl'
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:receipt AND rr.source_id=rs.id
          AND rr.household_id=:home AND rs.household_id=:home
    """), {"receipt": conflict, "home": home})
    conn.execute(text("""
        UPDATE receipt_table_lines
        SET raw_label='CI conflicting product', normalized_label='ci conflicting product',
            quantity=1, unit='stuk', external_article_code='ci-multipack-proof',
            line_role='product', inventory_eligible=1
        WHERE receipt_table_id=:receipt
    """), {"receipt": conflict})
    partial = refresh_automatic_historical_stock(conn, household_id=home)
    assert partial["stock_completion"]["complete"] is True, partial
    assert partial["stock_completion"]["unresolved_identity_lines"] == 0, partial
    separate = conn.execute(text("""
        SELECT matched_article_id FROM receipt_table_lines WHERE receipt_table_id=:receipt
    """), {"receipt": conflict}).scalar_one()
    assert separate and separate != article
    assert owned_state() == (2, 2, 2)
    again = refresh_automatic_historical_stock(conn, household_id=home)
    assert again["stock_completion"]["complete"] is True, again
    assert again["created"] == again["revised"] == 0, again
    assert owned_state() == (2, 2, 2)
    # A reliable source with an unproved count stays visibly incomplete.
    # Only an actual completed worker pass on the same revision is review.
    uncertain, _ = _seed_receipt(
        conn, household_id=home, provider_id=provider, connection_id=connection,
        store="Lidl", purchase_date=cutoff - timedelta(days=3),
        approved=False, with_line=True,
    )
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path='lidl'
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:receipt AND rr.source_id=rs.id
          AND rr.household_id=:home AND rs.household_id=:home
    """), {"receipt": uncertain, "home": home})
    conn.execute(text("""
        UPDATE receipt_table_lines
        SET raw_label='CI uncertain amount', normalized_label='ci uncertain amount',
            quantity=1, unit='onbekend', external_article_code='ci-uncertain-proof',
            line_role='product', inventory_eligible=1
        WHERE receipt_table_id=:receipt
    """), {"receipt": uncertain})
    def processing():
        return read_historical_stock_processing(conn, household_id=home)
    proof = read_historical_stock_completion(conn, household_id=home)
    assert proof["complete"] is False and proof["unproven_quantity_lines"] == 1, proof
    assert processing() in {"processing", "maintenance_paused"}, proof
    report = refresh_automatic_historical_stock(conn, household_id=home)
    assert not report["stock_completion"]["complete"], report
    assert processing() == "review_required", report
    # Simulate the evidence available after rolling back a failed pass.
    record_historical_stock_failure(conn, household_id=home,
                                    attempt_evidence={"source_revision": proof["processing_source_revision"]})
    assert processing() == "processing_failed"
    conn.execute(text("""
        UPDATE receipt_table_lines SET raw_label='CI revised uncertain amount'
        WHERE receipt_table_id=:receipt
    """), {"receipt": uncertain})
    assert processing() in {"processing", "maintenance_paused"}
    # A stale failure marker may not classify a new revision.
    record_historical_stock_failure(conn, household_id=home,
                                    attempt_evidence={"source_revision": proof["processing_source_revision"]})
    assert processing() in {"processing", "maintenance_paused"}
    conn.execute(text("""
        UPDATE receipt_table_lines SET unit='stuk' WHERE receipt_table_id=:receipt
    """), {"receipt": uncertain})
    recovered = refresh_automatic_historical_stock(conn, household_id=home)
    assert recovered["stock_completion"]["complete"] is True, recovered
    assert processing() == "complete"
    assert owned_state() == (3, 2, 3)

    # Deterministically interleave a newly visible receipt after preparation
    # but before replay (the same visibility boundary as a READ COMMITTED
    # import commit). No thread scheduling or production data is needed.
    late_receipt = []
    def receive_during_replay(phase, *counts):
        if phase != "replay" or late_receipt:
            return
        late, _ = _seed_receipt(
            conn, household_id=home, provider_id=provider, connection_id=connection,
            store="Lidl", purchase_date=cutoff - timedelta(days=4),
            approved=False, with_line=True,
        )
        late_receipt.append(late)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path='lidl'
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:receipt AND rr.source_id=rs.id
              AND rr.household_id=:home AND rs.household_id=:home
        """), {"receipt": late, "home": home})
        conn.execute(text("""
            UPDATE receipt_table_lines
            SET raw_label='CI late product', normalized_label='ci late product',
                quantity=1, unit='stuk', external_article_code='ci-late-proof',
                line_role='product', inventory_eligible=1
            WHERE receipt_table_id=:receipt
        """), {"receipt": late})

    interrupted = refresh_automatic_historical_stock(
        conn, household_id=home, progress_callback=receive_during_replay,
    )
    assert late_receipt
    assert interrupted["stock_completion"]["unresolved_identity_lines"] == 1, interrupted
    assert interrupted["retry_pending"] is True, interrupted
    assert processing() in {"processing", "maintenance_paused"}, interrupted
    assert owned_state() == (3, 2, 3)
    resumed = refresh_automatic_historical_stock(conn, household_id=home)
    assert resumed["stock_completion"]["complete"] is True, resumed
    assert resumed["retry_pending"] is False, resumed
    assert processing() == "complete"
    assert owned_state() == (4, 2, 4)
    repeat = refresh_automatic_historical_stock(conn, household_id=home)
    assert repeat["created"] == repeat["revised"] == 0, repeat
    assert owned_state() == (4, 2, 4)
    print("PR745_HISTORICAL_STOCK_CHANGED_INPUT_RETRY_GREEN")
    print("PR745_LIDL_MULTIPACK_BOOTSTRAP_IDEMPOTENT_GREEN")
    print("PR745_HISTORICAL_STOCK_COMPLETION_GUARD_GREEN")


def _prove_pr745_exact_numberless_catalog_projection(conn):
    """A later central confirmation reaches the original private receipt/stock."""
    from app.services.global_product_service import get_or_create_global_product
    from app.services.historical_household_stock_writer import refresh_automatic_historical_stock
    from app.services.external_article_product_link_service import normalize_external_link_receipt_text

    home, foreign = _seed_household(conn), _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    assert activate_cutover_for_new_onboarding(conn, household_id=foreign)
    name = "CI exact numberless " + _id()
    def seed(owner, label):
        provider, connection = _seed_provider_and_connection(conn, owner)
        cutoff = read_household_cutover(conn, owner)
        rid, _ = _seed_receipt(conn, household_id=owner, provider_id=provider,
            connection_id=connection, store="Lidl", purchase_date=cutoff-timedelta(days=1),
            approved=False, with_line=True)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path='lidl'
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:rid AND rr.source_id=rs.id
              AND rr.household_id=:home AND rs.household_id=:home
        """), {"rid":rid,"home":owner})
        conn.execute(text("""
            UPDATE receipt_table_lines SET raw_label=:label, normalized_label=:label,
                quantity=2, unit='stuk', external_article_code=NULL,
                line_role='product', inventory_eligible=1
            WHERE receipt_table_id=:rid
        """), {"label":label,"rid":rid})
        return rid
    rid = seed(home, name)
    other = seed(foreign, name)
    def line(receipt):
        return dict(conn.execute(text("""
            SELECT matched_article_id, matched_global_product_id, raw_label, quantity
            FROM receipt_table_lines WHERE receipt_table_id=:rid
        """), {"rid":receipt}).mappings().one())
    assert refresh_automatic_historical_stock(conn, household_id=home)["status"]=="applied"
    original = line(rid)
    assert original["matched_article_id"] and original["matched_global_product_id"] is None
    product = get_or_create_global_product(conn, gtin=None, name=name, source="ci")
    params={"name":normalize_external_link_receipt_text(name),"product":product}
    conn.execute(text("""
        INSERT INTO ed2_receipt_family_links
          (retailer_code,receipt_text_normalized,external_article_code,
           global_product_id,match_mode,confirmed_by,confirmed_at)
        VALUES ('lidl',:name,'synthetic-number',:product,'same_product','ci',CURRENT_TIMESTAMP)
    """),params)
    assert refresh_automatic_historical_stock(conn, household_id=home)["status"]=="applied"
    assert line(rid)==original
    conn.execute(text("""
        INSERT INTO ed2_receipt_family_links
          (retailer_code,receipt_text_normalized,external_article_code,
           global_product_id,match_mode,confirmed_by,confirmed_at)
        VALUES ('lidl',:name,'',:product,'same_product','ci',CURRENT_TIMESTAMP)
    """),params)
    result=refresh_automatic_historical_stock(conn,household_id=home)
    assert result["status"]=="applied",result
    linked=line(rid)
    assert linked["matched_article_id"]==original["matched_article_id"],linked
    assert str(linked["matched_global_product_id"])==str(product),linked
    assert linked["raw_label"]==name and int(linked["quantity"])==2
    assert line(other)["matched_global_product_id"] is None
    assert line(other)["matched_article_id"] is None
    def owned_state():
        return tuple(conn.execute(text("""
            SELECT (SELECT COUNT(*) FROM household_articles WHERE household_id=:home),
                   (SELECT COALESCE(SUM(aantal),0) FROM inventory WHERE household_id=:home),
                   (SELECT COUNT(*) FROM inventory_events WHERE household_id=:home)
        """),{"home":home}).one())
    assert owned_state()==(1,2,1),owned_state()
    again=refresh_automatic_historical_stock(conn,household_id=home)
    assert again["created"]==again["revised"]==0,again
    assert owned_state()==(1,2,1) and line(rid)==linked
    # Reuse the existing guarded historical writer to fill an absent direct
    # reference on the same owned Catalogus anchor.
    conn.execute(text("UPDATE receipt_table_lines SET matched_global_product_id=NULL WHERE receipt_table_id=:rid"),
                 {"rid":rid})
    restored=refresh_automatic_historical_stock(conn,household_id=home)
    assert restored["created"]==restored["revised"]==0 and line(rid)==linked
    assert owned_state()==(1,2,1)
    # A missing usable stock quantity is not a reason to omit the central
    # identity of an already owned, matching anchor. No stock writer runs
    # in this isolated identity preparation step.
    from app.services.historical_household_stock_writer import _prepare_historical_article_links
    conn.execute(text("UPDATE receipt_table_lines SET matched_global_product_id=NULL, quantity=0 WHERE receipt_table_id=:rid"),
                 {"rid":rid})
    _prepare_historical_article_links(conn,home,read_household_cutover(conn,home))
    assert str(line(rid)["matched_global_product_id"])==str(product)
    assert owned_state()==(1,2,1)
    conn.execute(text("UPDATE receipt_table_lines SET quantity=2 WHERE receipt_table_id=:rid"),{"rid":rid})
    assert line(rid)==linked

    # The same exact tuple must reach the current Kassa synchronization
    # (previously missing receipt_text). A foreign receipt is not changed by
    # historical refresh; only the explicitly selected current writer acts.
    from app import main as legacy
    other_id=conn.execute(text("SELECT id FROM receipt_table_lines WHERE receipt_table_id=:rid"),
                          {"rid":other}).scalar_one()
    assert line(other)["matched_global_product_id"] is None
    outcome=legacy.sync_receipt_table_line_product_links(
        conn, other, other_id, create_global_product=False, create_household_article=False)
    assert str(outcome["matched_global_product_id"])==str(product),outcome
    assert str(line(other)["matched_global_product_id"])==str(product)
    assert line(other)["matched_article_id"] is None
    # A direct reference must not contradict a stored private/foreign anchor.
    conn.execute(text("""
        UPDATE receipt_table_lines SET matched_article_id=:article,
            matched_global_product_id=NULL WHERE id=:line
    """), {"article":original["matched_article_id"], "line":other_id})
    rejected=legacy.sync_receipt_table_line_product_links(
        conn, other, other_id, create_global_product=False, create_household_article=False)
    assert rejected["match_method"]=="identity:conflict",rejected
    assert line(other)["matched_global_product_id"] is None
    assert line(other)["matched_article_id"]==original["matched_article_id"]
    print("PR745_EXACT_NUMBERLESS_CATALOG_PROJECTION_GREEN")


def _prove_pr732_repeated_store_sku_identity(conn):
    """Real PostgreSQL: 125 confirmed purchases are one tuple, never a limit error.

    DML runs only inside the existing transaction and nested savepoint. This
    test also proves that pending rows cannot lend proof and name conflicts
    fail closed. No schema DDL, no independent SQLite authority.
    """
    from app.services.receipt_stock_review_service import (
        find_proven_store_sku_household_article_id,
    )

    household = _seed_household(conn)
    provider, connection = _seed_provider_and_connection(conn, household)
    article = _id()
    conn.execute(text("""
        INSERT INTO household_articles (id, household_id, naam, status)
        VALUES (:id, :home, 'CI creme fraiche 30 percent', 'active')
    """), {"id": article, "home": household})

    receipt_ids = []
    for count in range(125):
        receipt_id, _ = _seed_receipt(
            conn, household_id=household, provider_id=provider,
            connection_id=connection, store="Lidl",
            purchase_date=date(2026, 10, 1) + timedelta(days=count % 25),
            approved=False, with_line=True,
        )
        receipt_ids.append(receipt_id)
        conn.execute(text("""
            UPDATE receipt_sources rs SET source_path='lidl'
            FROM raw_receipts rr JOIN receipt_tables rt
              ON rt.raw_receipt_id=rr.id
            WHERE rt.id=:receipt_id AND rr.source_id=rs.id
              AND rr.household_id=:home AND rs.household_id=:home
        """), {"receipt_id": receipt_id, "home": household})
        conn.execute(text("""
            UPDATE receipt_table_lines
            SET matched_article_id=:article,
                article_match_status='matched',
                line_role='product', inventory_eligible=1,
                raw_label='Crème fraîche 30% 0,99 B',
                corrected_raw_label=NULL, external_article_code='sku-123'
            WHERE receipt_table_id=:receipt_id
        """), {"article": article, "receipt_id": receipt_id})

    def resolved():
        return find_proven_store_sku_household_article_id(
            conn, household_id=household, store_provider_code="lidl",
            retailer_sku="sku-123", article_name="Crème fraîche 30%",
        )

    assert resolved() == article, "125 identical receipts must not exceed 100 evidence tuples"
    conn.execute(text("""
        UPDATE receipt_table_lines SET article_match_status='classification_pending'
        WHERE matched_article_id=:article
    """), {"article": article})
    assert resolved() is None, "Pending source records cannot serve as SKU proof"
    conn.execute(text("""
        UPDATE receipt_table_lines SET article_match_status='matched'
        WHERE matched_article_id=:article
    """), {"article": article})
    assert resolved() == article
    conn.execute(text("""
        UPDATE receipt_table_lines SET raw_label='Crème fraîche 15% 0,99 B'
        WHERE receipt_table_id=:receipt_id
    """), {"receipt_id": receipt_ids[-1]})
    assert resolved() is None, "Conflicting physical description must fail closed"
    print("PR732_POSTGRESQL_125_STORE_SKU_PROOF_AND_CONFLICT_GREEN")


def _prove_pr732_independent_readonly_audit(conn):
    """Run the read-only diagnostic on actual isolated PostgreSQL schema."""
    from app.maintenance.pr732_independent_stock_audit import audit, list_audit_households

    home = _seed_household(conn)
    assert activate_cutover_for_new_onboarding(conn, household_id=home)
    cutover = read_household_cutover(conn, home)
    provider, connection = _seed_provider_and_connection(conn, home)
    article = _id()
    conn.execute(text("""
        INSERT INTO household_articles (id, household_id, naam, consumable, status)
        VALUES (:article, :home, 'CI audit milk', 1, 'active')
    """), {"article": article, "home": home})
    conn.execute(text("""
        INSERT INTO household_settings (id, household_id, setting_key, setting_value)
        VALUES (:id, :home, 'consumable_auto_deduction_mode', 'none')
    """), {"id": _id(), "home": home})
    receipt, _ = _seed_receipt(
        conn, household_id=home, provider_id=provider,
        connection_id=connection, store="Lidl",
        purchase_date=cutover - timedelta(days=1), approved=False, with_line=True,
    )
    # Audit coverage must include current and undated lines without treating
    # them as initial stock evidence or dropping them silently.
    _seed_receipt(
        conn, household_id=home, provider_id=provider,
        connection_id=connection, store="Jumbo",
        purchase_date=cutover, approved=False, with_line=True,
    )
    _seed_receipt(
        conn, household_id=home, provider_id=provider,
        connection_id=connection, store="AH",
        purchase_date=None, purchase_at_source="import_default",
        approved=False, with_line=True,
    )
    conn.execute(text("""
        UPDATE receipt_sources rs SET source_path='lidl'
        FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
        WHERE rt.id=:receipt AND rr.source_id=rs.id
          AND rr.household_id=:home AND rs.household_id=:home
    """), {"receipt": receipt, "home": home})
    conn.execute(text("""
        UPDATE receipt_table_lines
        SET raw_label='CI audit milk', quantity=2, unit='fles',
            matched_article_id=:article, article_match_status='matched',
            line_role='product', inventory_eligible=1
        WHERE receipt_table_id=:receipt
    """), {"article": article, "receipt": receipt})
    before = conn.execute(text("""
        SELECT COUNT(*) FROM inventory_events WHERE household_id=:home
    """), {"home": home}).scalar_one()

    options = list_audit_households(conn)
    assert any(item["id"] == home and item["name"] == "Historische bonnen CI" for item in options)
    assert all(item["receipts"] >= 0 for item in options)

    previous = os.environ.get("REZZERV_AUDIT_HOUSEHOLD_ID")
    os.environ["REZZERV_AUDIT_HOUSEHOLD_ID"] = home
    try:
        from pathlib import Path
        from tempfile import TemporaryDirectory
        # The synthetic seed records previously used ci-only:// placeholders.
        # Materialize the exact bytes whose SHA was recorded by _seed_receipt,
        # only in this CI-owned temporary directory and rollback transaction.
        with TemporaryDirectory(prefix="pr732-audit-source-") as directory:
            root = Path(directory)
            fixtures = conn.execute(text("""
                SELECT rr.id AS raw_id, rt.id AS receipt_id, rr.sha256_hash
                FROM raw_receipts rr JOIN receipt_tables rt
                  ON rt.raw_receipt_id=rr.id AND rt.household_id=rr.household_id
                WHERE rr.household_id=:home
            """), {"home": home}).mappings().all()
            assert len(fixtures) == 3
            for fixture in fixtures:
                contents = str(fixture["receipt_id"]).encode()
                assert hashlib.sha256(contents).hexdigest() == fixture["sha256_hash"]
                path = root / (str(fixture["raw_id"]) + ".json")
                path.write_bytes(contents)
                conn.execute(text("""
                    UPDATE raw_receipts SET storage_path=:path
                    WHERE id=:raw_id AND household_id=:home
                """), {"path": str(path), "raw_id": fixture["raw_id"], "home": home})
            output = audit(conn, source_roots=(root,))
            assert output["unresolved_source_files"] == 0, output
            # An import-default timestamp outside the opening-stock period
            # is not evidence that the linked physical purchase is current.
            original_date = conn.execute(text("""
                SELECT purchase_at, purchase_at_source FROM receipt_tables
                WHERE id=:receipt AND household_id=:home
            """), {"receipt": receipt, "home": home}).mappings().one()
            conn.execute(text("""
                UPDATE receipt_tables SET purchase_at=:day, purchase_at_source='import_default'
                WHERE id=:receipt AND household_id=:home
            """), {"day": output["cutover"], "receipt": receipt, "home": home})
            uncertain = audit(conn, source_roots=(root,))
            assert any(row["reason"] == "unverified_purchase_date"
                       and row["household_article_id"] == article for row in uncertain["lines"]), uncertain
            assert any("unverified_purchase_date" in row["baseline_uncertainty_reasons"]
                       for row in uncertain["comparisons"]), uncertain
            conn.execute(text("""
                UPDATE receipt_tables SET purchase_at=:day, purchase_at_source=:source
                WHERE id=:receipt AND household_id=:home
            """), {"day": original_date["purchase_at"], "source": original_date["purchase_at_source"],
                   "receipt": receipt, "home": home})
            # Prove a wrong hash actually blocks the same physical line.
            historical_fixture = next(row for row in fixtures if row["receipt_id"] == receipt)
            (root / (str(historical_fixture["raw_id"]) + ".json")).write_bytes(b"corrupted synthetic source")
            rejected = audit(conn, source_roots=(root,))
            assert rejected["unresolved_source_files"] == 1, rejected
            assert next(row for row in rejected["lines"] if row["in_initial_historical_window"])["reason"] == "original_source_file_unverified", rejected
            assert rejected["comparisons"][0]["comparison_status"] == "NOT_INDEPENDENTLY_PROVEN", rejected
            assert "original_source_file_unverified" in rejected["comparisons"][0]["baseline_uncertainty_reasons"], rejected
            from app.maintenance.clean_household_import_quality import unproven_stock_evidence
            evidence = unproven_stock_evidence(rejected["comparisons"])
            assert sum(item["count"] for item in evidence) == rejected["current_stock_not_independently_proven"], evidence
            assert any("original_source_file_unverified" in item["baseline_reasons"]
                       for item in evidence), evidence
    finally:
        if previous is None:
            os.environ.pop("REZZERV_AUDIT_HOUSEHOLD_ID", None)
        else:
            os.environ["REZZERV_AUDIT_HOUSEHOLD_ID"] = previous
    assert output["database_name"] == conn.execute(text("SELECT current_database()")).scalar_one()
    assert output["household_id"] == home
    assert output["historical_line_count"] == 1, output
    assert output["all_receipt_line_count"] == 3, output
    assert output["outside_initial_window_or_undated_lines"] == 2, output
    assert {
        entry["reason"] for entry in output["lines"]
        if not entry["in_initial_historical_window"]
    } == {"current_receipt_not_initial_historical_stock", "purchase_date_missing_from_source"}, output
    historical_line = next(
        entry for entry in output["lines"] if entry["in_initial_historical_window"]
    )
    assert historical_line["package_quantity"] == 2, output
    assert historical_line["reason"] is None, output
    assert output["comparisons"][0]["conditional_expected_baseline"] == 2, output
    assert output["comparisons"][0]["comparison_status"] == "MISMATCH", output
    assert output["current_stock_rows_examined"] == 0, output
    assert output["inventory_events_examined"] == 0, output
    assert output["comparisons"][0]["current_stock_snapshot"] == "0", output
    assert output["comparisons"][0]["all_stock_events"] == [], output
    # There is no persisted baseline or inventory event in this isolated source-only
    # fixture. An expected baseline of two cannot be treated as actual stock;
    # the independent audit must retain its explicit missing-proof verdict.
    assert output["comparisons"][0]["stored_baseline"] is None, output
    assert output["comparisons"][0]["current_stock_reconciliation"] == "NOT_PROVEN_BASELINE_EVENT", output
    assert output["conditional_current_stock_matches"] == 0, output
    assert output["conditional_current_stock_mismatches"] == 0, output
    assert output["current_stock_not_independently_proven"] >= 1, output
    after = conn.execute(text("""
        SELECT COUNT(*) FROM inventory_events WHERE household_id=:home
    """), {"home": home}).scalar_one()
    assert before == after == 0
    print("PR732_POSTGRESQL_READONLY_INDEPENDENT_RECONCILIATION_GREEN")

def _prove_pr745_personal_lidl_isolation(conn) -> None:
    """Real SQL, canonical membership checks, synthetic receipts; outer rollback."""
    from contextlib import contextmanager
    from app.services.consumer_account_provisioning import provision_new_consumer_account
    from app.services import personal_retailer_history_service as history
    from app.services.retailer_import_queue import known_lidl_receipts
    from household_invitation_migrated_fixture import insert_user, insert_membership

    def account():
        return provision_new_consumer_account(
            conn, email=_id() + "@example.invalid", password=_id(),
            household_name="Lidl isolation CI " + _id(),
        )

    first, other = account(), account()
    home, user = first.household_id, first.user_id
    foreign_home, foreign_user = other.household_id, other.user_id
    member, email = _id(), _id() + "@example.invalid"
    insert_user(conn, user_id=member, email=email)
    insert_membership(conn, membership_id=_id(), household_id=home,
                      user_id=member, email=email, role="member")

    class FixtureEngine:
        @contextmanager
        def begin(self):
            with conn.begin_nested():
                yield conn

        @contextmanager
        def connect(self):
            yield conn

    db = FixtureEngine()

    def queue(owner, receipt, provider="lidl", status="pending"):
        qid = _id()
        conn.execute(text("""
            INSERT INTO retailer_import_queue
                (id,household_id,provider,external_receipt_id,payload_sha256,payload_ciphertext,status)
            VALUES (:id,:home,:provider,:receipt,:digest,'synthetic-ci-not-used',:status)
        """), {"id": qid, "home": owner, "provider": provider,
               "receipt": receipt, "digest": hashlib.sha256(qid.encode()).hexdigest(),
               "status": status})
        return qid

    def attach(owner, actor, run, qid, provider="lidl"):
        history.record_personal_queue(conn, {
            "household_id": owner, "user_id": actor, "provider": provider, "run_id": run,
        }, qid)

    def rejected(call):
        try:
            call()
        except ValueError:
            return
        raise AssertionError("Expected fail-closed personal Lidl scope")

    old = history.begin_personal_history(db, home, user, "lidl")["run_id"]
    member_run = history.begin_personal_history(db, home, member, "lidl")["run_id"]
    other_run = history.begin_personal_history(db, foreign_home, foreign_user, "lidl")["run_id"]
    # Same retailer ID in different households, and independent retailer IDs
    # from two members of one shared household.
    receipt = "123456789012"
    own_q = queue(home, receipt)
    member_q = queue(home, "123456789013")
    foreign_q = queue(foreign_home, receipt)
    jumbo_q = queue(home, "123456789014", provider="jumbo")
    ambiguous_q = queue(home, "123456789015")
    queue(home, "123456789015")
    attach(home, user, old, own_q)
    attach(home, member, member_run, member_q)
    attach(foreign_home, foreign_user, other_run, foreign_q)
    attach(home, user, old, ambiguous_q)
    # Corrupted/mismatched linkage rows cannot expose another household or provider.
    attach(home, user, old, foreign_q)
    attach(home, user, old, jumbo_q)
    assert known_lidl_receipts(conn, home, user_id=user) == {receipt: own_q}
    assert known_lidl_receipts(conn, home, user_id=member) == {"123456789013": member_q}
    assert known_lidl_receipts(conn, foreign_home, user_id=foreign_user) == {receipt: foreign_q}
    rejected(lambda: known_lidl_receipts(conn, home, user_id=None))
    rejected(lambda: history.begin_personal_history(db, home, foreign_user, "lidl"))

    # A transport response can be lost after a committed ACK. Report that
    # durable receipt even though the final manifest has not been written.
    partial = history.read_personal_history_progress(conn, home, user, "lidl")
    assert partial["total"] == 2 and partial["processed"] == 0
    assert not partial["scan_complete"] and not partial["queue_completed"]
    # Exercise retention across the calendar-year boundary and multiple failed
    # retries before any ACK has been recorded in the replacement run.
    older = date(2023, 1, 1)
    conn.execute(text("""
        UPDATE personal_retailer_history_runs SET from_date=:older
        WHERE household_id=:home AND user_id=:user AND provider='lidl'
    """), {"older": older, "home": home, "user": user})
    first_retry = history.begin_personal_history(db, home, user, "lidl")
    assert first_retry["known_receipts"] == {receipt: own_q}
    resumed = history.begin_personal_history(db, home, user, "lidl")
    run = resumed["run_id"]
    assert len({old, first_retry["run_id"], run}) == 3
    assert first_retry["from_date"] == resumed["from_date"] == older.isoformat()
    assert resumed["known_receipts"] == {receipt: own_q}

    def confirm(qid, rid=receipt, actor=user, owner=home, current=run):
        return history.acknowledge_known_lidl_receipt(
            db, owner, actor, run_id=current, receipt_id=rid, queue_id=qid,
        )

    rejected(lambda: confirm(own_q, current=old))
    rejected(lambda: confirm(own_q, current=first_retry["run_id"]))
    rejected(lambda: confirm(own_q, actor=member))
    rejected(lambda: confirm(own_q, actor=foreign_user, owner=foreign_home))
    assert confirm(foreign_q) == {"known": False, "queue_id": None}
    assert confirm(member_q, "123456789013") == {"known": False, "queue_id": None}
    assert confirm(jumbo_q, "123456789014") == {"known": False, "queue_id": None}
    assert confirm(ambiguous_q, "123456789015") == {"known": False, "queue_id": None}
    assert confirm(own_q) == {"known": True, "queue_id": own_q}
    assert confirm(own_q) == {"known": True, "queue_id": own_q}
    partial = history.read_personal_history_progress(conn, home, user, "lidl")
    assert partial["total"] == 1 and not partial["scan_complete"]

    # A previously absent source receipt follows the existing encrypted staging
    # path. A repeated submission must reuse that canonical queue identity.
    from cryptography.fernet import Fernet
    from types import SimpleNamespace
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.services import retailer_import_queue as staging
    db.dialect = SimpleNamespace(name="postgresql")
    missing_id = "123456789016"
    envelope = RetailerReceiptEnvelope(
        provider="lidl", external_receipt_id=missing_id,
        receipt={"id": missing_id, "products": [{"name": "Synthetic", "quantity": 1}]},
    )
    def probe(*, actor=user, owner=home, current=run, source=envelope):
        return history.read_lidl_receipt_ack(
            db, owner, actor, run_id=current, receipt_id=missing_id, envelope=source,
        )

    assert probe() == {"item": None}
    with patch.object(staging, "_fernet", return_value=Fernet(Fernet.generate_key())):
        added = staging.stage_confirmed_receipts(
            db, household_id=home, user_id=user, run_id=run, envelopes=[envelope],
        )
        repeated = staging.stage_confirmed_receipts(
            db, household_id=home, user_id=user, run_id=run, envelopes=[envelope],
        )
    new_q = added[0]["queue_id"]
    assert repeated == added and new_q != own_q
    assert probe() == {"item": added[0]}
    assert probe(actor=member, current=member_run) == {"item": None}
    assert probe(actor=foreign_user, owner=foreign_home, current=other_run) == {"item": None}
    assert probe(current=old) == {"item": None}
    altered = envelope.model_copy(update={"receipt": {"id": missing_id, "products": [{"name": "Changed", "quantity": 1}]}})
    assert probe(source=altered) == {"item": None}
    assert history.read_lidl_receipt_ack(
        db, home, user, run_id=run, receipt_id=receipt, queue_id=own_q,
    ) == {"item": {"queue_id": own_q, "status": "pending"}}
    assert history.read_lidl_receipt_ack(
        db, home, user, run_id=run, receipt_id=receipt, queue_id=foreign_q,
    ) == {"item": None}
    assert conn.execute(text("""
        SELECT COUNT(*) FROM retailer_import_queue
        WHERE household_id=:home AND provider='lidl' AND external_receipt_id=:receipt
    """), {"home": home, "receipt": missing_id}).scalar_one() == 1
    partial = history.read_personal_history_progress(conn, home, user, "lidl")
    assert partial["total"] == 2 and not partial["queue_completed"]

    # A malicious completion cannot substitute another member's queue or add
    # a receipt absent from the current run. Only the exact own receipt passes.
    def finish(ids):
        return history.complete_personal_history(
            db, home, user, "lidl", run_id=run, queue_ids=ids,
            from_date=date.fromisoformat(resumed["from_date"]),
            to_date=date.fromisoformat(resumed["to_date"]),
        )
    rejected(lambda: finish([member_q]))
    rejected(lambda: finish([own_q, foreign_q]))
    rejected(lambda: finish([own_q]))
    assert finish([own_q, new_q])["staged_receipts"] == 2
    waiting = history.read_personal_history_progress(conn, home, user, "lidl")
    assert waiting["scan_complete"] and not waiting["queue_completed"]
    rejected(lambda: history.begin_personal_history(db, home, user, "lidl"))
    assert history.read_personal_history_progress(conn, home, user, "lidl") == waiting
    rejected(lambda: confirm(own_q))
    assert history.read_personal_history_progress(conn, home, member, "lidl")["scan_complete"] is False
    assert history.read_personal_history_progress(conn, foreign_home, foreign_user, "lidl")["scan_complete"] is False
    print("PR745_POSTGRESQL_PERSONAL_LIDL_ISOLATION_GREEN")
    assert probe() == {"item": None}  # completed scan is no longer an open ACK authority
    print("PR745_POSTGRESQL_PERSONAL_LIDL_RESUME_GREEN")
    print("PR745_POSTGRESQL_LIDL_DELAYED_ACK_EVIDENCE_GREEN")

    # Sync dates have their own authority, not the receipt PURCHASE day or
    # another member's import. No advancement while queue work is pending.
    from zoneinfo import ZoneInfo
    assert history.personal_history_sync_dates(db, home, user) == {"jumbo": None, "lidl": None}
    conn.execute(text("""
        UPDATE retailer_import_queue SET status='completed', finished_at=CURRENT_TIMESTAMP
        WHERE household_id=:home AND id IN (:own,:new)
    """), {"home": home, "own": own_q, "new": new_q})
    sync_day = datetime.now(ZoneInfo("Europe/Amsterdam")).date().isoformat()
    assert history.personal_history_sync_dates(db, home, user) == {"jumbo": None, "lidl": sync_day}
    assert history.personal_history_sync_dates(db, home, member) == {"jumbo": None, "lidl": None}
    assert history.personal_history_sync_dates(db, foreign_home, foreign_user) == {"jumbo": None, "lidl": None}
    # Replacing a successful scan archives its proven timestamp. A new
    # uncompleted scan must not erase it or advance it speculatively.
    next_run = history.begin_personal_history(db, home, user, "lidl")
    assert history.personal_history_sync_dates(db, home, user)["lidl"] == sync_day
    assert history.complete_personal_history(
        db, home, user, "lidl", run_id=next_run["run_id"], queue_ids=[],
        from_date=date.fromisoformat(next_run["from_date"]),
        to_date=date.fromisoformat(next_run["to_date"]),
    )["queue_completed"] is True
    assert history.personal_history_sync_dates(db, home, user)["lidl"] == sync_day
    # A distinct provider has independent completion proof, also for zero receipts.
    jumbo_run = history.begin_personal_history(db, home, user, "jumbo")
    assert history.personal_history_sync_dates(db, home, user)["jumbo"] is None
    assert history.complete_personal_history(
        db, home, user, "jumbo", run_id=jumbo_run["run_id"], queue_ids=[],
    )["queue_completed"] is True
    assert history.personal_history_sync_dates(db, home, user) == {"jumbo": sync_day, "lidl": sync_day}
    print("PR745_POSTGRESQL_PERSONAL_SYNC_DATES_GREEN")



def _prove_pr745_two_person_three_store_resync(conn):
    """Real ingestion, personal run/ACK authority and shared-stock replay.

    Retailer login and scan enumeration are synthetic. At the queue-worker
    boundary the fixture publishes completion only after canonical ingestion
    has returned the actual raw receipt ID. No external account or production
    data is touched; the caller owns the rollback-only PostgreSQL savepoint.
    """
    from contextlib import contextmanager
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from cryptography.fernet import Fernet
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.services.consumer_account_provisioning import provision_new_consumer_account
    from app.services.quick_start_onboarding_service import complete_default_wat_inhuis_onboarding
    from app.services import personal_retailer_history_service as history
    from app.services import retailer_account_secure_store as secure
    from app.services import retailer_import_queue as staging
    from app.services import retailer_receipt_import_service as importer
    from app.services.store_onboarding_progress_service import (
        STORE_CODES, seed_store_onboarding, update_store_selection, read_store_onboarding,
        confirm_personal_ah_sync, record_store_result,
    )
    from app.services.historical_household_stock_writer import (
        refresh_automatic_historical_stock, read_historical_stock_completion,
    )
    from app.services.historical_household_purchase_cadence import read_historical_household_purchase_cadence
    from household_invitation_migrated_fixture import insert_user, insert_membership

    name = "Three retailer replay CI "+_id()
    account = provision_new_consumer_account(
        conn, email=_id()+"@example.invalid", password=_id(), household_name=name,
    )
    home, admin = account.household_id, account.user_id
    # Registration alone does not set the PO-approved repurchase policy.
    # Run the same canonical quick-start as a real new administrator before
    # any purchase or additional member, rather than seeding a cutover by hand.
    complete_default_wat_inhuis_onboarding(
        conn, household_id=home, household_name=name, user_id=admin,
    )
    cutoff = read_household_cutover(conn, home)
    assert cutoff is not None
    mode = conn.execute(text("""
        SELECT setting_value FROM household_settings
        WHERE household_id=:home AND setting_key='consumable_auto_deduction_mode'
    """), {"home": home}).scalar_one()
    assert mode == "consume_all_existing_before_purchase", mode
    member, email = _id(), _id()+"@example.invalid"
    insert_user(conn, user_id=member, email=email)
    insert_membership(conn, membership_id=_id(), household_id=home,
                      user_id=member, email=email, role="member")
    seed_store_onboarding(conn, home, user_id=member)
    users = (admin, member)
    for user in users:
        state = update_store_selection(conn, home, list(STORE_CODES), user_id=user)
        assert state["pending"] and state["results"] == {}

    class RollbackEngine:
        dialect = conn.dialect

        @contextmanager
        def begin(self):
            with conn.begin_nested():
                yield conn

        @contextmanager
        def connect(self):
            yield conn

    db = RollbackEngine()
    slug = _id().replace("-", "")[:12]
    sources = {}
    queue_ids = {}
    raw_ids = {}
    for number, user in enumerate(users):
        day = cutoff - timedelta(days=8-number*7)
        for index, provider in enumerate(STORE_CODES):
            rid = str(int(slug[:10], 16)*10 + 3*number + index)
            line = {"description": "CI rijst "+provider+" "+slug,
                    "articleNumber": 810000+index, "lineType": "product",
                    "quantity": 1+number, "unit": "stuk", "unitPrice": "2.00",
                    "lineTotal": str(2*(1+number))+".00"}
            payload = {"items": [line], "purchaseAt": day.isoformat()+"T11:00:00",
                       "totalAmount": line["lineTotal"]}
            if provider == "jumbo":
                payload.update(transactionId=rid, purchaseDateTime=payload["purchaseAt"],
                               grandTotal=line["lineTotal"], depositTotal=0, discountTotal=0)
            sources[user, provider] = RetailerReceiptEnvelope(
                provider=provider, external_receipt_id=rid, receipt=payload,
            )

    def read(user):
        return read_store_onboarding(conn, home, user_id=user)

    def rejected(call, message):
        try:
            call()
        except ValueError as exc:
            assert message.casefold() in str(exc).casefold(), str(exc)
        else:
            raise AssertionError("Unexpected successful onboarding: "+message)

    def finish_browser(user, provider, run, qid):
        return history.complete_personal_history(
            db, home, user, provider, run_id=run["run_id"], queue_ids=[qid],
            from_date=date.fromisoformat(run["from_date"]),
            to_date=date.fromisoformat(run["to_date"]),
        )

    def mark(user, provider, run=None, qid=None):
        return record_store_result(conn, home, user_id=user, provider=provider,
            result="success", run_id=run["run_id"] if run else None, queue_id=qid)

    def snapshot():
        def rows(sql):
            return [tuple(row) for row in conn.execute(text(sql), {"home": home})]
        return {
            "raw": rows("SELECT id,sha256_hash,storage_path FROM raw_receipts WHERE household_id=:home ORDER BY id"),
            "receipts": rows("SELECT id,raw_receipt_id,purchase_at,total_amount FROM receipt_tables WHERE household_id=:home ORDER BY id"),
            "lines": rows("""SELECT l.id,l.raw_label,l.quantity,l.line_total,l.matched_article_id
                FROM receipt_table_lines l JOIN receipt_tables r ON r.id=l.receipt_table_id
                WHERE r.household_id=:home ORDER BY l.id"""),
            "articles": rows("SELECT id,status FROM household_articles WHERE household_id=:home ORDER BY id"),
            "inventory": rows("SELECT household_article_id,aantal FROM inventory WHERE household_id=:home ORDER BY id"),
            "events": rows("SELECT id,quantity,source,source_reference FROM inventory_events WHERE household_id=:home ORDER BY id"),
            "baselines": rows("SELECT * FROM household_historical_auto_stock_baselines WHERE household_id=:home ORDER BY household_article_id"),
            "queue": rows("SELECT id,provider,raw_receipt_id,status FROM retailer_import_queue WHERE household_id=:home ORDER BY id"),
        }

    crypto = Fernet(Fernet.generate_key())
    actual_lock = importer._ah_receipt_identity_lock
    with TemporaryDirectory(prefix="ci-pr745-three-retailer-") as directory, \
         patch.object(secure, "_fernet", return_value=crypto), \
         patch.object(staging, "_fernet", return_value=crypto), \
         patch.object(importer, "_ah_receipt_identity_lock",
                      side_effect=lambda _engine, owner, external_id: actual_lock(conn.engine, owner, external_id)), \
         patch("app.services.article_recognition_background_worker.signal_receipt_committed"):
        root = Path(directory)
        for number, user in enumerate(users):
            other = users[1-number]
            other_before = read(other)
            rejected(lambda: mark(user, "ah"), "nog niet door Inhuis bevestigd")
            session = SimpleNamespace(access_token="synthetic-ci", refresh_token="synthetic-ci",
                                      expires_at=None, member_id=user)
            secure.save_ah_session(db, home, session, user_id=user, new_connection=True)
            assert not secure.get_known_ah_receipt_ids(db, home, user_id=user)
            for provider in STORE_CODES:
                envelope = sources[user, provider]
                run = qid = None
                if provider != "ah":
                    run = history.begin_personal_history(db, home, user, provider)
                    staged = staging.stage_confirmed_receipts(
                        db, household_id=home, user_id=user, run_id=run["run_id"], envelopes=[envelope])
                    qid = staged[0]["queue_id"]
                    queue_ids[user, provider] = qid
                    assert staged[0]["status"] == "pending"
                    assert not finish_browser(user, provider, run, qid)["queue_completed"]
                    rejected(lambda: mark(user, provider, run, qid), "nog in Kassa verwerkt")
                imported = importer.import_retailer_receipt(db, root, household_id=home, envelope=envelope)
                assert imported.get("duplicate") is False and imported.get("receipt_table_id"), imported
                raw = imported["raw_receipt_id"]
                raw_ids[user, provider] = raw
                if provider == "ah":
                    secure.mark_ah_receipts_synced(db, home, {envelope.external_receipt_id}, user_id=user)
                    confirm_personal_ah_sync(conn, home, user)
                else:
                    # Fixture for the worker completion transaction; not a fake
                    # imported receipt: the real ingestion above wrote its source.
                    changed = conn.execute(text("""
                        UPDATE retailer_import_queue SET status='completed',raw_receipt_id=:raw,
                            finished_at=CURRENT_TIMESTAMP
                        WHERE id=:qid AND household_id=:home AND status='pending'
                    """), {"raw": raw, "qid": qid, "home": home})
                    assert changed.rowcount == 1
                    assert history.read_personal_history_progress(conn, home, user, provider)["queue_completed"]
                if provider == "lidl":
                    assert not read_historical_stock_completion(conn, household_id=home)["complete"]
                    rejected(lambda: mark(user, provider, run, qid), "historische voorraad")
                    assert read(user)["pending"] and "lidl" not in read(user)["results"]
                    proof = refresh_automatic_historical_stock(conn, household_id=home)
                    assert proof["stock_completion"]["complete"], proof
                state = mark(user, provider, run, qid)
                assert state["results"] == {code:"success" for code in STORE_CODES[:STORE_CODES.index(provider)+1]}
                assert state["pending"] == (provider != "lidl")
                assert read(other) == other_before
            assert secure.get_known_ah_receipt_ids(db, home, user_id=user) == {sources[user,"ah"].external_receipt_id}
            # Each retailer supplies a distinct article on both purchase days.
            # The first day yields one unit; the second replaces it with two
            # units, not three. Check the individual quantities, not only a
            # total that could hide stock shifted between articles.
            phase = snapshot()
            phase_articles = {line[-1] for line in phase["lines"]}
            assert None not in phase_articles and len(phase_articles) == 3, phase
            assert len(phase["receipts"]) == len(phase["lines"]) == 3*(number+1), phase
            assert len(phase["inventory"]) == 3, phase
            assert dict(phase["inventory"]) == {article: number+1 for article in phase_articles}, phase

        before = snapshot()
        assert len(before["raw"]) == len(before["receipts"]) == len(before["lines"]) == 6, before
        articles = {line[-1] for line in before["lines"]}
        assert None not in articles and len(articles) == 3, before
        assert len(before["queue"]) == 4 and len(before["inventory"]) == 3, before
        assert dict(before["inventory"]) == {article: 2 for article in articles}, before
        assert len(before["events"]) == len(before["baselines"]) == 3, before
        assert all(row[1] == 2 and row[2] == "historical_auto_stock"
                   for row in before["events"]), before
        cadence = {article: read_historical_household_purchase_cadence(
            conn, household_id=home, household_article_id=article) for article in articles}
        assert all(value and value["purchase_day_count"] == 2
                   and value["average_repurchase_interval_days"] == 7 for value in cadence.values()), cadence
        assert all(not read(user)["pending"] for user in users)
        print("PR745_POSTGRESQL_TWO_PERSON_THREE_STORE_FINAL_STOCK_GREEN")

        # M4 synthetic no-new-purchase scan: exact AH source and both durable
        # browser queue identities are reused, never creating another purchase.
        for user in users:
            onboarded = read(user)
            for provider in STORE_CODES:
                envelope = sources[user, provider]
                if provider == "ah":
                    repeated = importer.import_retailer_receipt(db, root, household_id=home, envelope=envelope)
                    assert repeated["duplicate"] and repeated["raw_receipt_id"] == raw_ids[user,provider], repeated
                    secure.mark_ah_receipts_synced(db, home, {envelope.external_receipt_id}, user_id=user)
                else:
                    run = history.begin_personal_history(db, home, user, provider)
                    item = staging.stage_confirmed_receipts(
                        db, household_id=home, user_id=user, run_id=run["run_id"], envelopes=[envelope])[0]
                    assert item == {"queue_id":queue_ids[user,provider],"status":"completed"}, item
                    assert finish_browser(user, provider, run, item["queue_id"])["queue_completed"]
            assert read(user) == onboarded
        again = refresh_automatic_historical_stock(conn, household_id=home)
        assert again["stock_completion"]["complete"], again
        assert again["created"] == again["revised"] == again["cadences_written"] == 0, again
        assert snapshot() == before
        assert all(read_historical_household_purchase_cadence(conn, household_id=home,
                   household_article_id=article) == value for article,value in cadence.items())
        for _, digest, path in before["raw"]:
            assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
        print("PR745_POSTGRESQL_TWO_PERSON_THREE_STORE_IDENTICAL_RESYNC_GREEN")


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Deze DML-test mag uitsluitend in de geïsoleerde GitHub CI draaien")
    if os.environ.get("MIGRATION_DATABASE_URL"):
        raise RuntimeError("DML-only toets mag geen migratiecredentials ontvangen")
    raw_url = os.environ.get("DATABASE_URL", "")
    if not raw_url or make_url(raw_url).get_backend_name() != "postgresql":
        raise RuntimeError("Geïsoleerde PostgreSQL-runtime is verplicht")

    # The canonical PostgreSQL CI installs psycopg v3, not legacy psycopg2.
    # Convert only the SQLAlchemy driver token; preserve host, role and db.
    url = make_url(raw_url)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                new_household = _seed_household(conn)
                other_household = _seed_household(conn)
                assert activate_cutover_for_new_onboarding(
                    conn, household_id=new_household
                )
                assert read_household_cutover(conn, new_household)
                assert read_household_cutover(conn, other_household) is None
                assert not activate_cutover_for_new_onboarding(
                    conn, household_id=new_household
                )
                first_current = read_household_cutover(conn, new_household)
                assert isinstance(first_current, date)

                provider, connection = _seed_provider_and_connection(
                    conn, new_household,
                )
                old_count = 0
                for i in range(100):
                    store = ("Albert Heijn", "Lidl", "Jumbo")[i % 3]
                    receipt_id, batch_id = _seed_receipt(
                        conn, household_id=new_household,
                        provider_id=provider, connection_id=connection,
                        store=store,
                        purchase_date=first_current - timedelta(days=1 + i % 30),
                    )
                    assert classify_receipt_for_household(
                        conn, household_id=new_household,
                        receipt_table_id=receipt_id,
                    ) == "historical"
                    try:
                        require_batch_inventory_allowed(
                            conn, household_id=new_household, batch_id=batch_id,
                        )
                    except HTTPException as exc:
                        assert exc.status_code == 409
                    else:
                        raise AssertionError("Historische bon kan voorraad bijschrijven")
                    old_count += 1
                assert old_count == 100

                # Exercise the *registered production process endpoint* using
                # the same real PostgreSQL transaction as the fixture. An
                # authorized caller must be stopped before any inventory
                # mutation, even when they bypass the ordinary list UI.
                main = importlib.import_module("app.main")
                for _ in range(100):
                    if getattr(
                        main.app.state,
                        "purchase_import_location_policy_patch_installed",
                        False,
                    ):
                        break
                    time.sleep(0.02)
                else:
                    raise AssertionError("Production inventory route patch not installed")
                process_path = "/api/purchase-import-batches/{batch_id}/process"
                registered = [
                    route for route in main.app.routes
                    if getattr(route, "path", "") == process_path
                       and "POST" in (getattr(route, "methods", set()) or set())
                ]
                assert len(registered) == 1
                assert registered[0].endpoint is main.process_purchase_import_batch

                class _TransactionEngine:
                    def begin(self):
                        return nullcontext(conn)

                with (
                    patch.object(main, "engine", _TransactionEngine()),
                    patch.object(
                        main, "require_household_context",
                        return_value={
                            "active_household_id": new_household,
                            "display_role": "admin",
                        },
                    ),
                ):
                    try:
                        main.process_purchase_import_batch(
                            batch_id,
                            main.ProcessBatchRequest(
                                mode="ready_only", processed_by="ci",
                            ),
                            "ci-authorization",
                        )
                    except HTTPException as exc:
                        assert exc.status_code == 409
                    else:
                        raise AssertionError(
                            "Production batch endpoint accepted historical receipt"
                        )
                print("RECEIPT_HISTORY_POSTGRESQL_PRODUCTION_ROUTE_GUARD_GREEN")

                # These receipts are preserved but must not be presented as
                # pending Kassa or Uitpakken work. Read-only SQL contract.
                for operation in ("AND rt.approved_at IS NULL", "AND rt.approved_at IS NOT NULL"):
                    current_visible = conn.execute(text("""
                        SELECT COUNT(*) FROM receipt_tables rt
                        LEFT JOIN household_receipt_history_cutovers hrc
                          ON hrc.household_id = rt.household_id
                        WHERE rt.household_id=:household_id
                          """ + operation + """
                          AND (
                            hrc.household_id IS NULL OR rt.purchase_at IS NULL
                            OR lower(trim(COALESCE(rt.purchase_at_source,''))) = 'import_default'
                            OR CAST(rt.purchase_at AS DATE) >= hrc.first_current_purchase_date
                          )
                    """), {"household_id": new_household}).scalar_one()
                    assert current_visible == 0, operation
                historical_count = conn.execute(text("""
                    SELECT COUNT(*) FROM receipt_tables rt
                    JOIN household_receipt_history_cutovers hrc
                      ON hrc.household_id=rt.household_id
                    WHERE rt.household_id=:household_id
                      AND rt.purchase_at IS NOT NULL
                      AND CAST(rt.purchase_at AS DATE) < hrc.first_current_purchase_date
                """), {"household_id": new_household}).scalar_one()
                assert historical_count == 100
                print("RECEIPT_HISTORY_POSTGRESQL_100_HISTORICAL_BLOCKED_GREEN")

                recent_id, recent_batch = _seed_receipt(
                    conn, household_id=new_household,
                    provider_id=provider, connection_id=connection,
                    store="Albert Heijn", purchase_date=first_current,
                )
                assert classify_receipt_for_household(
                    conn, household_id=new_household,
                    receipt_table_id=recent_id,
                ) == "current"
                require_batch_inventory_allowed(
                    conn, household_id=new_household, batch_id=recent_batch,
                )

                missing_id, missing_batch = _seed_receipt(
                    conn, household_id=new_household,
                    provider_id=provider, connection_id=connection,
                    store="Jumbo", purchase_date=None,
                    purchase_at_source="import_default",
                )
                assert classify_receipt_for_household(
                    conn, household_id=new_household,
                    receipt_table_id=missing_id,
                ) == "review_required"
                try:
                    require_batch_inventory_allowed(
                        conn, household_id=new_household, batch_id=missing_batch,
                    )
                except HTTPException as exc:
                    assert exc.status_code == 409
                else:
                    raise AssertionError("Onzekere datum mag niet naar voorraad")
                print("RECEIPT_HISTORY_POSTGRESQL_CUTOFF_AND_MISSING_DATE_GREEN")

                other_provider, other_connection = _seed_provider_and_connection(
                    conn, other_household,
                )
                other_receipt, other_batch = _seed_receipt(
                    conn, household_id=other_household,
                    provider_id=other_provider, connection_id=other_connection,
                    store="Lidl",
                    purchase_date=first_current - timedelta(days=30),
                )
                assert classify_receipt_for_household(
                    conn, household_id=other_household,
                    receipt_table_id=other_receipt,
                ) == "legacy"
                require_batch_inventory_allowed(
                    conn, household_id=other_household, batch_id=other_batch,
                )
                # A forged receipt reference from the other household must not
                # be usable to authorize this household's stock processing.
                conn.execute(text("""
                    UPDATE purchase_import_batches
                    SET source_reference = :reference
                    WHERE id = :batch_id AND household_id = :household_id
                """), {
                    "reference": "receipt:" + other_receipt,
                    "batch_id": missing_batch,
                    "household_id": new_household,
                })
                try:
                    require_batch_inventory_allowed(
                        conn, household_id=new_household, batch_id=missing_batch,
                    )
                except HTTPException as exc:
                    assert exc.status_code == 409
                else:
                    raise AssertionError("Cross-household receipt boundary bypass")
                print("RECEIPT_HISTORY_POSTGRESQL_HOUSEHOLD_ISOLATION_GREEN")

                _prove_historical_workflows(
                    conn, main=main, household_id=new_household,
                    provider_id=provider, connection_id=connection,
                    cutover=first_current,
                )

                # PR2: real PostgreSQL, same isolated rollback transaction.
                # Only fully owned household-article links and canonical
                # product semantics may become read-only learning candidates.
                from app.services.receipt_historical_learning_service import (
                    load_historical_learning,
                )
                from app.api.kassa_pagination_routes import list_historical_kassa_learning
                article_id = main.ensure_household_article(
                    conn, new_household, "Historische CI koffiepads",
                )
                for index, age_days in enumerate((100, 65, 30, 2)):
                    candidate_receipt_id, _ = _seed_receipt(
                        conn, household_id=new_household,
                        provider_id=provider, connection_id=connection,
                        store=("Albert Heijn", "Lidl", "Jumbo", "Albert Heijn")[index],
                        purchase_date=first_current - timedelta(days=age_days),
                        with_line=True,
                    )
                    conn.execute(text("""
                        UPDATE receipt_table_lines
                           SET line_role = 'product', inventory_eligible = 1,
                               matched_article_id = :article_id,
                               article_match_status = 'matched'
                         WHERE receipt_table_id = :receipt_id
                    """), {"article_id": article_id, "receipt_id": candidate_receipt_id})
                learning = load_historical_learning(
                    conn, household_id=new_household, page=1, page_size=10,
                )
                assert learning["total"] == 1, learning
                candidate = learning["items"][0]
                assert candidate["key"] == "article:" + article_id, candidate
                assert candidate["estimate_status"] == "indicative_unconfirmed", candidate
                assert candidate["requires_confirmation"] is True, candidate
                assert learning["writes_inventory"] is False, learning
                assert candidate["source_receipt_count"] == 4, candidate
                assert load_historical_learning(
                    conn, household_id=other_household,
                )["status"] == "legacy_not_enabled"

                class _ReadEngine:
                    def connect(self):
                        return nullcontext(conn)

                # Test the actual HTTP route handler, including authorized
                # household resolution and the absence of any DML side effect.
                with (
                    patch("app.api.kassa_pagination_routes.engine", _ReadEngine()),
                    patch.object(main, "resolve_authorized_household_id",
                                 return_value=new_household),
                ):
                    exposed = list_historical_kassa_learning(
                        householdId=new_household, page=1, page_size=10,
                        authorization="ci-authorized",
                    )
                assert exposed["items"] == learning["items"], exposed
                assert any(
                    getattr(route, "path", "") == "/api/kassa/historical-learning-page"
                    and "GET" in (getattr(route, "methods", set()) or set())
                    for route in main.app.routes
                ), "Read-only PR2 endpoint not registered"
                print("RECEIPT_HISTORY_POSTGRESQL_LEARNING_READONLY_GREEN")

                # This proof uses real, canonical storage but does not invoke
                # the stock API: it establishes that no stock is synthesized
                # by history activation, retention or validation alone.
                for table in ("inventory", "inventory_events"):
                    count = conn.execute(text(
                        f"SELECT COUNT(*) FROM {table} WHERE household_id=:household_id"
                    ), {"household_id": new_household}).scalar_one()
                    assert count == 0, f"Historical receipts mutated {table}"
                print("RECEIPT_HISTORY_POSTGRESQL_ZERO_STOCK_MUTATION_GREEN")

                # PR3: the automatic projection is invoked explicitly inside
                # this *isolated CI rollback transaction*, never in a user's
                # existing local or server database. No approval UI exists.
                from app.services.historical_household_stock_source import (
                    load_automatic_historical_stock,
                )
                from app.services.historical_household_stock_writer import (
                    refresh_automatic_historical_stock,
                )
                from app.services.historical_household_purchase_cadence import (
                    read_historical_household_purchase_cadence,
                )
                conn.execute(text("""
                    UPDATE household_articles SET consumable = 1
                    WHERE household_id=:household_id AND id=:article_id
                """), {"household_id": new_household, "article_id": article_id})
                conn.execute(text("""
                    INSERT INTO household_settings (
                        id, household_id, setting_key, setting_value, updated_at
                    ) VALUES (
                        :id, :household_id, 'consumable_auto_deduction_mode',
                        'consume_all_existing_before_purchase', CURRENT_TIMESTAMP
                    ) ON CONFLICT(household_id, setting_key) DO UPDATE
                    SET setting_value=excluded.setting_value
                """), {"id": _id(), "household_id": new_household})
                calculated = load_automatic_historical_stock(
                    conn, household_id=new_household,
                )
                assert calculated["status"] == "calculated", calculated
                assert calculated["quantities"] == {article_id: 1}, calculated
                assert calculated["purchase_cadences"][article_id]["purchase_day_count"] == 4
                assert calculated["purchase_cadences"][article_id]["average_repurchase_interval_days"] > 0
                before_count = conn.execute(text("""
                    SELECT COUNT(*) FROM inventory
                    WHERE household_id=:household_id
                """), {"household_id": new_household}).scalar_one()
                assert before_count == 0
                first_applied = refresh_automatic_historical_stock(
                    conn, household_id=new_household,
                )
                assert first_applied["status"] == "applied", first_applied
                assert first_applied["created"] == 1, first_applied
                assert first_applied["cadences_written"] == 1, first_applied
                stored = conn.execute(text("""
                    SELECT aantal, space_id, sublocation_id FROM inventory
                    WHERE household_id=:household_id AND household_article_id=:article_id
                """), {"household_id": new_household, "article_id": article_id}).mappings().all()
                assert len(stored) == 1 and int(stored[0]["aantal"]) == 1, stored
                assert stored[0]["space_id"] is None and stored[0]["sublocation_id"] is None
                source_event = conn.execute(text("""
                    SELECT event_type, source, quantity FROM inventory_events
                    WHERE household_id=:household_id AND household_article_id=:article_id
                """), {"household_id": new_household, "article_id": article_id}).mappings().all()
                assert len(source_event) == 1 and source_event[0]["source"] == "historical_auto_stock", source_event
                assert source_event[0]["event_type"] == "baseline" and int(source_event[0]["quantity"]) == 1
                cadence = read_historical_household_purchase_cadence(
                    conn, household_id=new_household, household_article_id=article_id,
                )
                assert cadence and cadence["purchase_day_count"] == 4
                assert read_historical_household_purchase_cadence(
                    conn, household_id=other_household, household_article_id=article_id,
                ) is None
                second = refresh_automatic_historical_stock(
                    conn, household_id=new_household,
                )
                assert second["created"] == second["revised"] == second["cadences_written"] == 0, second
                for table in ("inventory", "inventory_events",
                              "household_historical_auto_stock_baselines",
                              "household_historical_purchase_cadences"):
                    count = conn.execute(text(
                        f"SELECT COUNT(*) FROM {table} WHERE household_id=:household_id"
                    ), {"household_id": new_household}).scalar_one()
                    assert count == 1, (table, count)
                print("RECEIPT_HISTORY_POSTGRESQL_AUTO_STOCK_CADENCE_GREEN")

                # Phase 2: a late-arriving older purchase cannot replace the
                # newest product day; another receipt on that newest day adds.
                with conn.begin_nested() as phase2_savepoint:
                    for age, amount, store in ((50, 9, "Lidl"), (2, 3, "Jumbo")):
                        rid, _ = _seed_receipt(
                            conn, household_id=new_household, provider_id=provider,
                            connection_id=connection, store=store,
                            purchase_date=first_current - timedelta(days=age),
                            approved=False, with_line=True,
                        )
                        conn.execute(text("""
                            UPDATE receipt_table_lines
                            SET line_role='product', inventory_eligible=1,
                                matched_article_id=:article_id, article_match_status='matched',
                                quantity=:amount
                            WHERE receipt_table_id=:receipt_id
                        """), {"article_id": article_id, "receipt_id": rid, "amount": amount})
                    report = refresh_automatic_historical_stock(conn, household_id=new_household)
                    assert report["revised"] == 1, report
                    def stored_quantity():
                        return conn.execute(text("""
                            SELECT aantal FROM inventory
                            WHERE household_id=:home AND household_article_id=:article
                        """), {"home": new_household, "article": article_id}).scalar_one()
                    assert int(stored_quantity()) == 4
                    retry = refresh_automatic_historical_stock(conn, household_id=new_household)
                    assert retry["created"] == retry["revised"] == 0, retry
                    assert int(stored_quantity()) == 4
                    phase2_savepoint.rollback()
                print("PR732_PHASE2_LATE_AND_SAME_DAY_STOCK_GREEN")


                # PR3: one historical purchase followed by one *current*
                # purchase suffices for a saved cadence; subsequent purchases
                # recompute it without changing any established stock.
                # This savepoint rolls back before the outer CI rollback.
                with conn.begin_nested() as repeat_savepoint:
                    repeat_article_id = main.ensure_household_article(
                        conn, new_household, "Historische CI eerste herhaalaankoop",
                    )
                    conn.execute(text("""
                        UPDATE household_articles
                        SET consumable = 1
                        WHERE household_id=:household_id AND id=:article_id
                    """), {"household_id": new_household, "article_id": repeat_article_id})
                    historic_day = first_current - timedelta(days=25)
                    historic_id, _ = _seed_receipt(
                        conn, household_id=new_household,
                        provider_id=provider, connection_id=connection,
                        store="Lidl", purchase_date=historic_day,
                        approved=False, with_line=True,
                    )
                    conn.execute(text("""
                        UPDATE receipt_table_lines
                        SET line_role='product', inventory_eligible=1,
                            matched_article_id=:article_id,
                            article_match_status='matched'
                        WHERE receipt_table_id=:receipt_id
                    """), {"article_id": repeat_article_id, "receipt_id": historic_id})
                    initial = load_automatic_historical_stock(
                        conn, household_id=new_household,
                    )
                    assert repeat_article_id in initial["purchase_days_by_article"]
                    assert repeat_article_id not in initial["purchase_cadences"]

                    def add_current_purchase(days_after, label):
                        purchase_day = first_current + timedelta(days=days_after)
                        conn.execute(text("""
                            INSERT INTO inventory_events (
                                id, household_id, article_id, household_article_id,
                                article_name, location_id, location_label,
                                event_type, quantity, old_quantity, new_quantity,
                                source, note, purchase_date,
                                effective_at, recorded_at,
                                effective_at_precision, event_priority, created_at
                            ) VALUES (
                                :id, :household_id, :article_id, :article_id,
                                'Historische CI eerste herhaalaankoop', NULL, NULL,
                                'purchase', 1, 0, 1, 'ci_purchase', :label,
                                :purchase_date, :effective_at, CURRENT_TIMESTAMP,
                                'date', 10, CURRENT_TIMESTAMP
                            )
                        """), {
                            "id": _id(), "household_id": new_household,
                            "article_id": repeat_article_id, "label": label,
                            "purchase_date": purchase_day.isoformat(),
                            "effective_at": purchase_day.isoformat() + "T00:00:00+00:00",
                        })

                    add_current_purchase(2, "Eerste herhaalaankoop")
                    first_repeat = refresh_automatic_historical_stock(
                        conn, household_id=new_household,
                    )
                    assert first_repeat["status"] == "applied", first_repeat
                    result = read_historical_household_purchase_cadence(
                        conn, household_id=new_household,
                        household_article_id=repeat_article_id,
                    )
                    assert result is not None, first_repeat
                    assert result["purchase_day_count"] == 2, result
                    assert result["average_repurchase_interval_days"] == 27.0, result
                    # Existing live purchase event proves the new baseline
                    # must not create/overwrite current stock for this article.
                    assert conn.execute(text("""
                        SELECT COUNT(*) FROM household_historical_auto_stock_baselines
                        WHERE household_id=:household_id
                          AND household_article_id=:article_id
                    """), {"household_id": new_household,
                           "article_id": repeat_article_id}).scalar_one() == 0

                    add_current_purchase(12, "Volgende herhaalaankoop")
                    add_current_purchase(12, "Zelfde dag, tweede winkel")
                    second_repeat = refresh_automatic_historical_stock(
                        conn, household_id=new_household,
                    )
                    result = read_historical_household_purchase_cadence(
                        conn, household_id=new_household,
                        household_article_id=repeat_article_id,
                    )
                    assert second_repeat["cadences_written"] >= 1, second_repeat
                    assert result["purchase_day_count"] == 3, result
                    assert result["average_repurchase_interval_days"] == 18.5, result
                    repeat_savepoint.rollback()
                print("RECEIPT_HISTORY_POSTGRESQL_ONE_REPEAT_CADENCE_GREEN")

                # No historical receipts at all: a household still learns
                # after one live repeat, while no initial stock baseline is
                # fabricated from already-processed current purchase events.
                with conn.begin_nested() as current_only_savepoint:
                    current_home = _seed_household(conn)
                    assert activate_cutover_for_new_onboarding(
                        conn, household_id=current_home,
                    )
                    current_cutover = read_household_cutover(conn, current_home)
                    current_article = main.ensure_household_article(
                        conn, current_home, "CI alleen actuele aankopen",
                    )
                    for index, offset in enumerate((1, 15)):
                        day = current_cutover + timedelta(days=offset)
                        conn.execute(text("""
                            INSERT INTO inventory_events (
                                id, household_id, article_id, household_article_id,
                                article_name, location_id, location_label,
                                event_type, quantity, old_quantity, new_quantity,
                                source, note, purchase_date,
                                effective_at, recorded_at,
                                effective_at_precision, event_priority, created_at
                            ) VALUES (
                                :id, :household_id, :article_id, :article_id,
                                'CI alleen actuele aankopen', NULL, NULL,
                                'purchase', 1, 0, 1, 'ci_purchase', :note,
                                :purchase_date, :effective_at, CURRENT_TIMESTAMP,
                                'date', 10, CURRENT_TIMESTAMP
                            )
                        """), {
                            "id": _id(), "household_id": current_home,
                            "article_id": current_article,
                            "note": "CI live " + str(index),
                            "purchase_date": day.isoformat(),
                            "effective_at": day.isoformat() + "T00:00:00+00:00",
                        })
                    current_report = refresh_automatic_historical_stock(
                        conn, household_id=current_home,
                    )
                    assert current_report["status"] == "no_trusted_matches", current_report
                    assert current_report["cadences_written"] == 1, current_report
                    current_interval = read_historical_household_purchase_cadence(
                        conn, household_id=current_home,
                        household_article_id=current_article,
                    )
                    assert current_interval["purchase_day_count"] == 2, current_interval
                    assert current_interval["average_repurchase_interval_days"] == 14.0, current_interval
                    for table in ("household_historical_auto_stock_baselines", "inventory"):
                        assert conn.execute(text(
                            f"SELECT COUNT(*) FROM {table} WHERE household_id=:household_id"
                        ), {"household_id": current_home}).scalar_one() == 0, table
                    current_only_savepoint.rollback()
                print("RECEIPT_HISTORY_POSTGRESQL_CURRENT_ONLY_CADENCE_GREEN")

                with conn.begin_nested() as clean_quality_savepoint:
                    from app.maintenance.clean_household_import_quality import snapshot
                    from app.services.consumer_account_provisioning import provision_new_consumer_account
                    from app.services.quick_start_onboarding_service import complete_default_wat_inhuis_onboarding
                    from app.integrations.retailer_receipts import RetailerReceiptEnvelope, RETAILER_RECEIPT_MIME
                    from app.services.receipt_service import ingest_receipt
                    from contextlib import contextmanager
                    from tempfile import TemporaryDirectory
                    from pathlib import Path
                    class QualityEngine:
                        @contextmanager
                        def begin(self):
                            with conn.begin_nested():
                                yield conn
                    # M0 now requires real persisted registration/defaults and
                    # the canonical administrator membership, not just a registry row.
                    # Both synthetic households remain inside this rolled-back savepoint.
                    def new_practice_household():
                        name = "Historische bonnen CI " + _id()
                        account = provision_new_consumer_account(
                            conn, email=_id() + "@example.invalid", password=_id(),
                            household_name=name,
                        )
                        complete_default_wat_inhuis_onboarding(
                            conn, household_id=account.household_id,
                            household_name=name, user_id=account.user_id,
                        )
                        return account.household_id

                    clean_owner = new_practice_household()
                    foreign_owner = new_practice_household()
                    with TemporaryDirectory(prefix="clean-quality-") as directory:
                        root = Path(directory)
                        before = snapshot(conn,household_id=clean_owner,stage="M0",roots=(root,))
                        assert before["stage_result"]=="clean_observed",before
                        assert before["household_defaults"]["expected_defaults_observed"],before
                        assert before["onboarding_evidence"]["stage_requirements_observed"],before
                        assert before["independent_stock"]["status"]=="READ_ONLY_DIAGNOSTIC_NOT_FINAL_ACCEPTANCE",before
                        other_before = snapshot(conn,household_id=foreign_owner,stage="M0",roots=(root,))
                        assert other_before["stage_result"]=="clean_observed",other_before
                        assert before["onboarding_evidence"]["admin_key"] != other_before["onboarding_evidence"]["admin_key"]
                        with patch("app.services.article_recognition_background_worker.signal_receipt_committed"):
                            for index, retailer in enumerate(("ah","jumbo","lidl")):
                                source = clean_owner+"-retailer-"+retailer
                                conn.execute(text("""INSERT INTO receipt_sources
                                    (id,household_id,type,label,source_path,is_active)
                                    VALUES (:id,:owner,'retailer_api',:label,:source_path,TRUE)"""),
                                    {"id":source,"owner":clean_owner,"label":retailer,
                                     "source_path":retailer})
                                envelope=RetailerReceiptEnvelope(provider=retailer,external_receipt_id="synthetic-"+retailer,
                                    receipt={"purchaseAt":"2026-01-0"+str(index+1)+"T10:00:00",
                                    "totalAmount":str(index+2)+".00",
                                    "items":[{"name":"Synthetic "+retailer,"quantity":1,
                                    "unitPrice":str(index+2)+".00","totalPrice":str(index+2)+".00"}]})
                                raw=envelope.model_dump_json().encode()
                                args=(QualityEngine(),root,clean_owner,retailer+".json",raw)
                                result=ingest_receipt(*args,source_id=source,mime_type=RETAILER_RECEIPT_MIME)
                                assert not result["duplicate"],result
                                duplicate=ingest_receipt(*args,source_id=source,mime_type=RETAILER_RECEIPT_MIME)
                                assert duplicate["duplicate"],duplicate
                        after=snapshot(conn,household_id=clean_owner,stage="M2",roots=(root,),previous=before)
                        assert after["counts"]["receipts"]==3,after
                        assert all(after["providers"][p]["original_quality_recorded"]==1 for p in ("ah","jumbo","lidl")),after
                        assert all(o["financial_source_reconciliation"]["status"]=="conditional_match"
                                   for o in after["observations"]),after
                        # This fixture deliberately imports synthetic envelopes
                        # directly, not via a personal store account or invitation.
                        # Physical reconciliation must not become onboarding proof.
                        assert not after["onboarding_evidence"]["stage_requirements_observed"],after
                        assert "personal_ah_sync_not_proven" in after["onboarding_evidence"]["issues"],after
                        assert after["comparison"]["missing_required_stages"]==["M1"],after
                        third=snapshot(conn,household_id=clean_owner,stage="M3",roots=(root,),previous=after)
                        assert "invitation_acceptance_not_proven" in third["onboarding_evidence"]["issues"],third
                        fourth=snapshot(conn,household_id=clean_owner,stage="M4",roots=(root,),previous=third)
                        assert fourth["comparison"]["repeat_unchanged"],fourth
                        assert fourth["comparison"]["household_defaults_unchanged"],fourth
                        assert not fourth["comparison"]["all_onboarding_measurement_requirements_observed"],fourth
                        assert snapshot(conn,household_id=foreign_owner,stage="M0",roots=(root,))==other_before
                    clean_quality_savepoint.rollback()
                print("PR742_CLEAN_HOUSEHOLD_IMPORT_QUALITY_POSTGRESQL_GREEN")

                with conn.begin_nested() as ah_duplicate_savepoint:
                    from ah_duplicate_repair_postgresql_proof import prove_ah_duplicate_repair
                    prove_ah_duplicate_repair(conn, seed_household=_seed_household,
                        seed_provider=_seed_provider_and_connection, seed_receipt=_seed_receipt,
                        new_id=_id)
                    ah_duplicate_savepoint.rollback()

                with conn.begin_nested() as personal_lidl_savepoint:
                    _prove_pr745_personal_lidl_isolation(conn)
                    personal_lidl_savepoint.rollback()
                with conn.begin_nested() as three_store_savepoint:
                    _prove_pr745_two_person_three_store_resync(conn)
                    three_store_savepoint.rollback()
                with conn.begin_nested() as campaign_savepoint:
                    _prove_pr745_ah_campaign_source_repair(conn)
                    _prove_pr745_ah_campaign_source_repair(conn, label='MINI')
                    _prove_pr745_ah_campaign_source_repair(conn, label='KOOPZEGEL DIGITAAL', retailer='jumbo')
                    _prove_verified_ah_stamp_settlement(conn)
                    _prove_verified_ah_item_discounts(conn)
                    _prove_discount_alias_evidence(conn)
                    _prove_receipt_exclusion_role_boundary()
                    for financial_scope in ("legacy", "historical", "current"):
                        _prove_pr745_exclusive_ah_redemption_import(conn, scope=financial_scope)
                    # Preserve the exact CI evidence contract after all three scopes pass.
                    print("PR745_EXCLUSIVE_AH_REDEMPTION_POSTGRESQL_GREEN")
                    _prove_ah_empty_sync_recovers_preimport(conn)
                    campaign_savepoint.rollback()
                with conn.begin_nested() as archive_savepoint:
                    _prove_pr745_older_receipt_identity_calendar(conn)
                    _prove_pr745_older_confirmed_catalog_merge(conn)
                    archive_savepoint.rollback()
                with conn.begin_nested() as manual_variant_savepoint:
                    _prove_pr745_older_confirmed_catalog_merge(conn, manual_variant=True)
                    manual_variant_savepoint.rollback()
                with conn.begin_nested() as multipack_savepoint:
                    _prove_pr745_lidl_multipack_bootstrap(conn)
                    multipack_savepoint.rollback()
                with conn.begin_nested() as exact_catalog_savepoint:
                    _prove_pr745_exact_numberless_catalog_projection(conn)
                    exact_catalog_savepoint.rollback()
                with conn.begin_nested() as sku_proof_savepoint:
                    _prove_pr732_repeated_store_sku_identity(conn)
                    sku_proof_savepoint.rollback()
                with conn.begin_nested() as audit_savepoint:
                    _prove_pr732_independent_readonly_audit(conn)
                    audit_savepoint.rollback()
                with conn.begin_nested() as pr732_savepoint:
                    _prove_pr732_historical_identity_recovery(
                        conn, household_id=new_household,
                        other_household=other_household,
                        provider_id=provider, connection_id=connection,
                        cutover=first_current,
                    )
                    pr732_savepoint.rollback()
                with conn.begin_nested() as gtin_savepoint:
                    _prove_pr732_verified_gtin_recovery(conn, cutoff=first_current)
                    gtin_savepoint.rollback()
                with conn.begin_nested() as cadence_savepoint:
                    _prove_pr732_phase3_calendar(conn)
                    cadence_savepoint.rollback()



            finally:
                tx.rollback()
    finally:
        engine.dispose()
    print("RECEIPT_HISTORY_POSTGRESQL_TRANSACTION_ROLLBACK_GREEN")



def _a6_concurrent_probe(conn, *, home, receipt_id, root, raw_path, raw, pdf,
                         pdf_text, parsed):
    """Two genuine PostgreSQL sessions; observe the lock wait before releasing it.

    Only used in the dedicated ephemeral CI service. The seed must be committed
    for both sessions to see it; all writes concern the newly seeded household.
    """
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from app.integrations.retailer_receipts.source_document_evidence import original_pdf_path
    from app.maintenance import ah_pdf_comparison, clean_household_import_quality as quality
    from app.receipt_ingestion.service_parts import text_extraction
    from app.services import receipt_lifecycle_foundation_service as lifecycle

    assert conn.in_transaction()
    engine = conn.engine
    params = {"home": home, "rid": receipt_id}
    actors = [_id(), _id()]

    def facts(c):
        return {
            table: c.execute(text(
                f"SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY CAST(to_jsonb(t) AS text)), '[]'::jsonb) "
                f"FROM {table} t WHERE household_id=:home"
            ), params).scalar_one()
            for table in (
                "receipt_tables", "raw_receipts", "purchase_import_batches",
                "household_articles", "inventory", "inventory_events",
                "household_historical_auto_stock_baselines",
                "household_historical_purchase_cadences", "loyalty_stamp_transactions",
            )
        }

    def lines(c):
        return c.execute(text("""
            SELECT COALESCE(jsonb_agg(to_jsonb(l) ORDER BY l.id), '[]'::jsonb)
            FROM receipt_table_lines l WHERE l.receipt_table_id=:rid
        """), params).scalar_one()

    def dispositions(c):
        return [dict(row) for row in c.execute(text("""
            SELECT source_version, handled_by, handled_at
            FROM receipt_financial_dispositions
            WHERE household_id=:home AND receipt_table_id=:rid
        """), params).mappings().all()]

    def handle(c, actor):
        return lifecycle.record_financial_receipt_disposition(
            c, household_id=home, receipt_id=receipt_id, actor_id=actor, roots=(root,),
        )

    def waiter(pid_queue, actor):
        # Distinct engine checkout and committed outcome, not a savepoint.
        try:
            with engine.begin() as c:
                c.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
                c.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
                pid_queue.put(c.exec_driver_sql("SELECT pg_backend_pid()").scalar_one())
                result = handle(c, actor)
            return result
        except HTTPException as exc:
            return {"status": exc.status_code}

    def race(first_action):
        ready = Queue()
        with ThreadPoolExecutor(max_workers=1) as pool:
            # Manually delimit the transaction so the waiter can finish before
            # executor shutdown, including on assertion/timeout failures.
            with engine.connect() as blocker:
                tx = blocker.begin()
                try:
                    blocker.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
                    blocker_pid = blocker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    result = first_action(blocker)
                    future = pool.submit(waiter, ready, actors[1])
                    pid = ready.get(timeout=5)
                    assert pid != blocker_pid
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        blockers = blocker.execute(text(
                            "SELECT pg_blocking_pids(:pid)"
                        ), {"pid": pid}).scalar_one()
                        if blocker_pid in blockers:
                            break
                        assert not future.done(), "Second request did not wait for the real lock"
                        time.sleep(0.025)
                    else:
                        raise AssertionError("Expected PostgreSQL lock wait was not observed")
                    tx.commit()
                finally:
                    if tx.is_active:
                        tx.rollback()
            return result, future.result(timeout=20)

    with (
        patch.object(text_extraction, "_extract_pdf_text", return_value=pdf_text),
        patch.object(ah_pdf_comparison, "parse_original_pdf", return_value=parsed),
    ):
        before, original_lines = facts(conn), lines(conn)
        assert not dispositions(conn)
        assert quality.read_verified_ah_financial_action(
            conn, household_id=home, receipt_id=receipt_id, roots=(root,),
        ) is not None
        # The separate CI-only entrypoint explicitly permits this fixture commit.
        conn.commit()

        first, second = race(lambda c: handle(c, actors[0]))
        assert first == {"financially_handled": True, "already_handled": False}, first
        assert second == {"financially_handled": True, "already_handled": True}, second
        with engine.connect() as check:
            stored = dispositions(check)
            assert len(stored) == 1 and stored[0]["handled_by"] == actors[0]
            assert facts(check) == before and lines(check) == original_lines
            assert receipt_id in lifecycle.read_financial_receipt_dispositions(
                check, household_id=home, roots=(root,),
            )
        print("PR745_A6_CONCURRENT_DISPOSITION_GREEN")

        def change_line(c):
            changed = c.execute(text("""
                UPDATE receipt_table_lines SET line_total=line_total+1
                WHERE receipt_table_id=:rid AND line_index=0
            """), params)
            assert changed.rowcount == 1

        # A concurrent source-line edit wins the lock before the second
        # disposition proof. The waiting request must re-read changed facts.
        _, rejected = race(change_line)
        assert rejected == {"status": 409}, rejected
        with engine.connect() as check:
            assert dispositions(check) == stored
            assert facts(check) == before and lines(check) != original_lines
            assert lifecycle.read_financial_receipt_dispositions(
                check, household_id=home, roots=(root,),
            ) == {}
        assert raw_path.read_bytes() == raw
        assert original_pdf_path(raw_path).read_bytes() == pdf
        print("PR745_A6_CONCURRENT_LINE_CHANGE_REJECTED_GREEN")


def _a6_authenticated_http_probe(conn, *, home, receipt_id, root, raw_path, raw, pdf,
                                 pdf_text, parsed):
    """Use the actual HTTP routes, token resolution and canonical DB memberships.

    The isolated concurrency CI entrypoint already authorizes committed synthetic
    fixtures. No actual user account, service startup or real provider is used.
    """
    from fastapi.testclient import TestClient
    from app import main
    from app.api import kassa_pagination_routes as kassa
    from app.integrations.retailer_receipts.source_document_evidence import original_pdf_path
    from app.maintenance import ah_pdf_comparison
    from app.receipt_ingestion.service_parts import text_extraction

    engine = conn.engine
    foreign = _seed_household(conn)
    profiles = {}
    tokens = {}
    actors = {}
    for name, owner, role in (
        ("admin", home, "household.admin"),
        ("member", home, "household.member"),
        ("viewer", home, "household.viewer"),
        ("foreign", foreign, "household.member"),
    ):
        actor, membership = _id(), _id()
        email = actor + "@example.test"
        conn.execute(text("""
            INSERT INTO app_users (id,email,password,created_at,updated_at)
            VALUES (:actor,:email,'ci-only-fixture',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """), {"actor": actor, "email": email})
        conn.execute(text("""
            INSERT INTO household_memberships(id,household_id,user_email,role,created_at,updated_at)
            VALUES (:id,:owner,:email,:role,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """), {"id": membership, "owner": owner, "email": email,
                 "role": "admin" if name == "admin" else "member"})
        conn.execute(text("""
            INSERT INTO auth_membership_roles(household_id,membership_id,role_key,active)
            VALUES (:owner,:membership,:role,TRUE)
        """), {"owner": owner, "membership": membership, "role": role})
        profiles[email] = {"id": actor, "email": email}
        tokens[name] = {"Authorization": "Bearer rezzerv-dev-token::" + email}
        actors[name] = actor

    def facts(c):
        result = {table: c.execute(text(
            f"SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY CAST(to_jsonb(t) AS text)), '[]'::jsonb) "
            f"FROM {table} t WHERE household_id=:home"
        ), {"home": home}).scalar_one() for table in (
            "receipt_tables", "raw_receipts", "purchase_import_batches",
            "household_articles", "inventory", "inventory_events",
            "household_historical_auto_stock_baselines",
            "household_historical_purchase_cadences", "loyalty_stamp_transactions",
        )}
        result["lines"] = c.execute(text("""
            SELECT COALESCE(jsonb_agg(to_jsonb(l) ORDER BY l.id), '[]'::jsonb)
            FROM receipt_table_lines l WHERE l.receipt_table_id=:rid
        """), {"rid": receipt_id}).scalar_one()
        return result

    before = facts(conn)
    conn.commit()
    detail_url = f"/api/receipts/{receipt_id}"
    action_url = detail_url + "/financial-disposition"
    with (
        patch.object(main, "engine", engine),
        patch.object(main, "users", profiles),
        patch.object(kassa, "engine", engine),
        patch.object(text_extraction, "_extract_pdf_text", return_value=pdf_text),
        patch.object(ah_pdf_comparison, "parse_original_pdf", return_value=parsed),
        patch.dict(os.environ, {"RETAILER_RECEIPT_STORAGE_ROOT": str(root)}),
    ):
        # Do not enter a TestClient lifespan: only HTTP requests against the
        # disposable migrated database, no application/background startup.
        client = TestClient(main.app)
        try:
            def detail(role):
                response = client.get(detail_url, headers=tokens[role])
                assert response.status_code == 200, response.text
                return response.json()

            def projection(handled):
                response = client.get("/api/kassa/receipts-page", headers=tokens["admin"],
                                      params={"householdId": home, "initialize": "false",
                                              "financially_handled": str(handled).lower()})
                assert response.status_code == 200, response.text
                result = response.json()
                return {str(item["receipt_table_id"]) for item in result["items"]}, result["total"]

            assert projection(False) == ({receipt_id}, 1) and projection(True) == (set(), 0)
            assert detail("admin")["financial_only_action"]["can_handle"] is True
            assert detail("member")["financial_only_action"]["can_handle"] is True
            assert detail("viewer")["financial_only_action"]["can_handle"] is False
            assert client.post(action_url).status_code == 401
            assert client.post(action_url, headers=tokens["viewer"]).status_code == 403
            assert client.post(action_url, headers=tokens["foreign"]).status_code == 403
            assert client.get(detail_url, headers=tokens["foreign"]).status_code == 403
            first = client.post(action_url, headers=tokens["member"])
            assert first.status_code == 200, first.text
            assert first.json() == {"receipt_table_id": receipt_id, "financially_handled": True,
                                    "already_handled": False}, first.text
            repeat = client.post(action_url, headers=tokens["admin"])
            assert repeat.status_code == 200 and repeat.json()["already_handled"] is True, repeat.text
            assert projection(False) == (set(), 0) and projection(True) == ({receipt_id}, 1)
            handled = detail("admin")
            assert handled["financially_handled"] is True
            assert handled["financial_only_action"]["can_handle"] is False
            with engine.connect() as check:
                stored = check.execute(text("""
                    SELECT handled_by FROM receipt_financial_dispositions
                    WHERE household_id=:home AND receipt_table_id=:rid
                """), {"home": home, "rid": receipt_id}).scalars().all()
                assert stored == [actors["member"]]
                assert facts(check) == before
            assert raw_path.read_bytes() == raw
            assert original_pdf_path(raw_path).read_bytes() == pdf
        finally:
            client.close()
    print("PR745_A6_AUTHENTICATED_HTTP_POSTGRESQL_GREEN")


def _run_a6_concurrency_ci():
    """Only the disposable PR732 CI service may run committed race fixtures."""
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_WORKFLOW") != "PR732 historical household repair PostgreSQL contract"
            or os.environ.get("INHUIS_A6_CONCURRENCY_CI") != "1"
            or os.environ.get("MIGRATION_DATABASE_URL")):
        raise RuntimeError("A6 concurrency requires the dedicated disposable CI service")
    url = make_url(os.environ.get("DATABASE_URL", ""))
    if (url.get_backend_name() != "postgresql" or url.host != "127.0.0.1"
            or url.port != 5432 or url.database != "rezzerv" or url.username != "rezzerv_app"):
        raise RuntimeError("Unexpected isolated runtime connection")
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    engine = create_engine(url, future=True)
    try:
        # Import main before seeding, as in the existing historical selftest.
        importlib.import_module("app.main")
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT current_user").scalar_one() == "rezzerv_app"
            assert not conn.exec_driver_sql(
                "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
            ).scalar_one()
            _prove_pr745_exclusive_ah_redemption_import(
                conn, scope="current", concurrent_probe=_a6_concurrent_probe,
            )
            _prove_pr745_exclusive_ah_redemption_import(
                conn, scope="current", concurrent_probe=_a6_authenticated_http_probe,
            )
    finally:
        engine.dispose()
    # This database is destroyed with its GitHub service. No delete, reset,
    # migration or user-data path is permitted by this test.


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--a6-concurrency-ci"]:
        _run_a6_concurrency_ci()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("Unknown test mode")

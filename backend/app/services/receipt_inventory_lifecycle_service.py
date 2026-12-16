from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.services.temporal_inventory_service import (
    ensure_temporal_inventory_schema,
    reconcile_inventory_total,
)


def _receipt_source_reference(receipt_table_id: str) -> str:
    return f"receipt:{str(receipt_table_id).strip()}"


def _reconcile_article_projection(conn, *, household_id: str, household_article_id: str) -> None:
    """Replay the canonical ledger and reconcile the production inventory projection."""
    reconcile_inventory_total(
        conn,
        household_id=household_id,
        household_article_id=household_article_id,
    )


def remove_receipt_inventory_events(
    conn,
    *,
    receipt_table_id: str,
    household_id: str | None = None,
) -> dict[str, Any]:
    """Remove inventory effects of an already unpacked receipt and replay affected articles.

    This is intentionally source-based. A receipt can have been imported at any time;
    deleting it removes the events tied to its stable receipt source reference and then
    rebuilds the chronological projection for every affected household article.
    """
    ensure_temporal_inventory_schema(conn)
    source_reference = _receipt_source_reference(receipt_table_id)
    params: dict[str, Any] = {"source_reference": source_reference}
    household_clause = ""
    if household_id:
        household_clause = " AND household_id = :household_id"
        params["household_id"] = household_id

    rows = conn.execute(
        text(
            f"""
            SELECT id,
                   household_id,
                   COALESCE(household_article_id, article_id) AS household_article_id
            FROM inventory_events
            WHERE source_reference = :source_reference
              {household_clause}
            ORDER BY household_article_id, id
            """
        ),
        params,
    ).mappings().all()
    affected = sorted(
        {
            (str(row["household_id"]), str(row["household_article_id"]))
            for row in rows
            if row.get("household_article_id") not in (None, "")
        }
    )

    conn.execute(
        text(
            f"""
            DELETE FROM inventory_events
            WHERE source_reference = :source_reference
              {household_clause}
            """
        ),
        params,
    )

    for affected_household_id, household_article_id in affected:
        _reconcile_article_projection(
            conn,
            household_id=affected_household_id,
            household_article_id=household_article_id,
        )

    return {
        "receipt_table_id": receipt_table_id,
        "removed_event_count": len(rows),
        "affected_articles": [household_article_id for _, household_article_id in affected],
    }


def retime_receipt_inventory_events(
    conn,
    *,
    receipt_table_id: str,
    purchase_at: str | None,
    household_id: str | None = None,
) -> dict[str, Any]:
    """Move existing unpacked receipt events to a corrected receipt timestamp and replay."""
    ensure_temporal_inventory_schema(conn)
    if purchase_at in (None, ""):
        return {
            "receipt_table_id": receipt_table_id,
            "updated_event_count": 0,
            "affected_articles": [],
        }

    source_reference = _receipt_source_reference(receipt_table_id)
    normalized_purchase_at = str(purchase_at).strip()
    purchase_date = normalized_purchase_at[:10] if ("T" in normalized_purchase_at or " " in normalized_purchase_at) else normalized_purchase_at
    params: dict[str, Any] = {
        "source_reference": source_reference,
        "purchase_at": normalized_purchase_at,
        "purchase_date": purchase_date,
    }
    household_clause = ""
    if household_id:
        household_clause = " AND household_id = :household_id"
        params["household_id"] = household_id

    rows = conn.execute(
        text(
            f"""
            SELECT household_id,
                   COALESCE(household_article_id, article_id) AS household_article_id
            FROM inventory_events
            WHERE source_reference = :source_reference
              {household_clause}
            """
        ),
        params,
    ).mappings().all()
    affected = sorted(
        {
            (str(row["household_id"]), str(row["household_article_id"]))
            for row in rows
            if row.get("household_article_id") not in (None, "")
        }
    )

    precision = "datetime" if ("T" in normalized_purchase_at or " " in normalized_purchase_at) else "date"
    conn.execute(
        text(
            f"""
            UPDATE inventory_events
            SET effective_at = :purchase_at,
                purchase_date = :purchase_date,
                effective_at_precision = :precision
            WHERE source_reference = :source_reference
              {household_clause}
            """
        ),
        {**params, "precision": precision},
    )

    for affected_household_id, household_article_id in affected:
        _reconcile_article_projection(
            conn,
            household_id=affected_household_id,
            household_article_id=household_article_id,
        )

    return {
        "receipt_table_id": receipt_table_id,
        "updated_event_count": len(rows),
        "affected_articles": [household_article_id for _, household_article_id in affected],
    }


# A receipt approval is not proof of purchase completion. This read-only
# predicate is shared by the legacy inbox, page inbox, detail and retry guard.
# Its rt alias always refers to a server/household-scoped receipt_tables row.
# Only a current/legacy, active receipt with a real, non-archived batch may
# be resumed. Never promote old retained receipts without a batch into stock.
DIRECT_RECEIPT_INVENTORY_PENDING_SQL = """
(
    rt.approved_at IS NOT NULL
    AND rt.deleted_at IS NULL
    AND COALESCE(rt.workflow_state, 'active') = 'active'
    AND EXISTS (
        SELECT 1 FROM raw_receipts source_raw
        WHERE source_raw.id = rt.raw_receipt_id
          AND source_raw.household_id = rt.household_id
          AND source_raw.deleted_at IS NULL
          AND source_raw.duplicate_of_raw_receipt_id IS NULL
    )
    AND EXISTS (
        SELECT 1 FROM household_product_configuration cfg
        WHERE cfg.household_id = rt.household_id
          AND CAST(cfg.receipt_processing_enabled AS INTEGER) = 1
          AND cfg.inventory_tracking_level IN ('quantity', 'presence')
          AND CAST(cfg.unpacking_enabled AS INTEGER) = 0
          AND cfg.location_tracking_level IN ('none', 'global')
    )
    AND NOT EXISTS (
        SELECT 1 FROM household_receipt_history_cutovers cutover
        WHERE cutover.household_id = rt.household_id
          AND (rt.purchase_at IS NULL
               OR LOWER(TRIM(COALESCE(rt.purchase_at_source, ''))) = 'import_default'
               OR CAST(rt.purchase_at AS DATE) < cutover.first_current_purchase_date)
    )
    AND EXISTS (
        SELECT 1 FROM purchase_import_batches b
        WHERE b.id = (
            SELECT latest.id FROM purchase_import_batches latest
            WHERE latest.household_id = rt.household_id
              AND latest.source_type = 'receipt'
              AND latest.source_reference = 'receipt:' || rt.id
            ORDER BY latest.created_at DESC, latest.id DESC
            LIMIT 1
        )
          AND COALESCE(b.import_status, '') <> 'archived'
          AND EXISTS (
              SELECT 1 FROM receipt_table_lines source_line
              WHERE source_line.receipt_table_id = rt.id
                AND COALESCE(source_line.is_deleted, FALSE) = FALSE
                AND source_line.line_role = 'product'
                AND CAST(source_line.inventory_eligible AS INTEGER) = 1
                AND NOT EXISTS (
                    SELECT 1 FROM purchase_import_lines projected
                    JOIN inventory_events booked ON booked.id = projected.processed_event_id
                                                 AND booked.household_id = rt.household_id
                                                 AND booked.event_type = 'purchase'
                    WHERE projected.batch_id = b.id
                      AND projected.external_line_ref = 'receipt-line:' || source_line.id
                      AND projected.processing_status = 'processed'
                )
          )
    )
)
"""


def direct_receipt_inventory_pending(conn, *, household_id: str, receipt_table_id: str) -> bool:
    """Read the same outstanding direct-stock condition used by both inboxes."""
    return bool(conn.execute(text(f"""
        SELECT {DIRECT_RECEIPT_INVENTORY_PENDING_SQL}
        FROM receipt_tables rt
        WHERE rt.id = :receipt_id AND rt.household_id = :household_id
    """), {"receipt_id": receipt_table_id, "household_id": household_id}).scalar_one_or_none())

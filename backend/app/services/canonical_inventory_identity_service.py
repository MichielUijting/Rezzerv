"""Canonical inventory identity operations for Slice 2B4.

Inventory identity is household_id + household_article_id + location.
The inventory.naam column is maintained only as a presentation/snapshot value.

From v01.12.78 the current inventory projection is reconciled with the existing
inventory_events ledger after a purchase mutation. This keeps the visible stock
independent from receipt import order while preserving the existing location model.
"""

from __future__ import annotations

from decimal import Decimal
import uuid

from fastapi import HTTPException
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.services.temporal_inventory_service import (
    reconcile_inventory_total,
)


LOCATIONLESS_ACTIVE_IDENTITY_INDEX = "uq_inventory_active_locationless_household_article"
LOCATIONLESS_ACTIVE_IDENTITY_PREDICATE = (
    "COALESCE(status, 'active') = 'active' "
    "AND household_article_id IS NOT NULL "
    "AND space_id IS NULL "
    "AND sublocation_id IS NULL"
)


def _normalize(value: object | None) -> str:
    return str(value or "").strip()


def require_household_article(conn, household_id: str, household_article_id: str) -> dict:
    normalized_household_id = _normalize(household_id)
    normalized_article_id = _normalize(household_article_id)
    if not normalized_household_id or not normalized_article_id:
        raise HTTPException(status_code=400, detail="Huishouden en household_article_id zijn verplicht voor voorraadmutatie")

    row = conn.execute(
        text(
            """
            SELECT id, household_id, naam
            FROM household_articles
            WHERE id = :household_article_id
              AND household_id = :household_id
              AND COALESCE(status, 'active') = 'active'
            LIMIT 1
            """
        ),
        {
            "household_id": normalized_household_id,
            "household_article_id": normalized_article_id,
        },
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Huishoudartikel niet gevonden binnen actief huishouden")
    return dict(row)


def get_inventory_total_by_household_article(conn, household_id: str, household_article_id: str) -> Decimal:
    article = require_household_article(conn, household_id, household_article_id)
    row = conn.execute(
        text(
            """
            SELECT COALESCE(SUM(aantal), 0) AS total_quantity
            FROM inventory
            WHERE household_id = :household_id
              AND household_article_id = :household_article_id
              AND COALESCE(status, 'active') = 'active'
            """
        ),
        {
            "household_id": str(article["household_id"]),
            "household_article_id": str(article["id"]),
        },
    ).mappings().first()
    return Decimal(str((row or {}).get("total_quantity") or 0))


def _table_exists(conn, table_name: str) -> bool:
    return bool(inspect(conn).has_table(str(table_name)))


def _table_columns(conn, table_name: str) -> dict[str, dict]:
    return {
        str(column.get("name") or ""): column
        for column in inspect(conn).get_columns(str(table_name))
    }


def ensure_locationless_inventory_identity_guard(conn) -> None:
    """Validate the migration-owned active NULL/NULL inventory identity guard."""
    if not _table_exists(conn, "inventory"):
        raise RuntimeError("inventory table ontbreekt; voer Alembic migrations uit")

    columns = _table_columns(conn, "inventory")
    required_columns = {
        "household_id",
        "household_article_id",
        "space_id",
        "sublocation_id",
        "status",
    }
    missing = required_columns - set(columns)
    if missing:
        raise RuntimeError(
            "Canonical inventory identity schema mist kolommen: "
            + ", ".join(sorted(missing))
        )
    for column_name in ("space_id", "sublocation_id"):
        if not bool(columns[column_name].get("nullable")):
            raise RuntimeError(
                f"inventory.{column_name} moet nullable blijven voor locationless voorraad"
            )

    duplicate = conn.execute(text(
        """
        SELECT household_id, household_article_id, COUNT(*) AS row_count
        FROM inventory
        WHERE COALESCE(status, 'active') = 'active'
          AND household_article_id IS NOT NULL
          AND space_id IS NULL
          AND sublocation_id IS NULL
        GROUP BY household_id, household_article_id
        HAVING COUNT(*) > 1
        LIMIT 1
        """
    )).mappings().first()
    if duplicate:
        raise RuntimeError(
            "Dubbele actieve locationless voorraadidentiteit gevonden voor "
            f"household_id={duplicate['household_id']} en "
            f"household_article_id={duplicate['household_article_id']}"
        )

    indexes = {
        str(index.get("name") or ""): index
        for index in inspect(conn).get_indexes("inventory")
    }
    index = indexes.get(LOCATIONLESS_ACTIVE_IDENTITY_INDEX)
    if not index:
        raise RuntimeError(
            f"Canonical locationless inventory index ontbreekt: {LOCATIONLESS_ACTIVE_IDENTITY_INDEX}"
        )
    expected_columns = ("household_id", "household_article_id")
    if not bool(index.get("unique")) or tuple(index.get("column_names") or ()) != expected_columns:
        raise RuntimeError(
            "Canonical locationless inventory index wijkt af in uniqueness/kolommen"
        )


def _temporal_ledger_available_for_article(conn, household_id: str, household_article_id: str) -> bool:
    if not _table_exists(conn, "inventory_events"):
        return False
    columns = _table_columns(conn, "inventory_events")
    if "household_article_id" not in columns:
        return False
    event_exists = conn.execute(text(
        """
        SELECT 1
        FROM inventory_events
        WHERE household_id = :household_id
          AND household_article_id = :household_article_id
        LIMIT 1
        """
    ), {
        "household_id": str(household_id),
        "household_article_id": str(household_article_id),
    }).scalar()
    return bool(event_exists)


def require_processed_purchase_import_event(conn, *, household_id: str, batch_id: str, line_id: str) -> None:
    """Fail closed on invalid historical replay markers; never rebook by name."""
    proven = conn.execute(text("""
        SELECT ie.id
        FROM purchase_import_lines pil
        JOIN purchase_import_batches b ON b.id = pil.batch_id
        JOIN inventory_events ie ON ie.id = pil.processed_event_id
                                AND ie.household_id = b.household_id
                                AND ie.event_type = 'purchase'
        JOIN household_articles ha ON ha.id = pil.matched_household_article_id
                                   AND ha.household_id = b.household_id
                                   AND ha.id = COALESCE(NULLIF(ie.household_article_id, ''), ie.article_id)
        WHERE b.id = :batch_id AND b.household_id = :household_id
          AND pil.id = :line_id AND pil.processing_status = 'processed'
          AND NOT EXISTS (SELECT 1 FROM purchase_import_lines other
                          WHERE other.processed_event_id = ie.id AND other.id <> pil.id)
    """), {'household_id': str(household_id), 'batch_id': str(batch_id),
           'line_id': str(line_id)}).scalar()
    if not proven:
        raise HTTPException(status_code=409, detail="Eerdere aankoopboeking heeft geen geldige artikel- of bronkoppeling; deze poging boekt niets dubbel")


def bind_receipt_purchase_event(
    conn, *, household_id: str, batch_id: str, line_id: str, event_id: str,
    repair_existing: bool = False,
) -> bool:
    """Bind the exact newly booked event to its exact receipt import row.

    No name, quantity, ordering or newest-event heuristic is an identity.
    The caller runs in the existing purchase transaction. Non-receipt batches
    retain their existing contract. An ambiguous receipt source fails closed.
    """
    params = {"household_id": str(household_id), "batch_id": str(batch_id),
              "line_id": str(line_id), "event_id": str(event_id),
              "repair_existing": bool(repair_existing)}
    batch = conn.execute(text("""
        SELECT source_type FROM purchase_import_batches
        WHERE id = :batch_id AND household_id = :household_id
    """), params).mappings().first()
    if not batch:
        raise HTTPException(status_code=409, detail="Aankoopbatch ontbreekt")
    if batch.get("source_type") != "receipt":
        return False

    source = conn.execute(text("""
        SELECT b.source_reference, rt.purchase_at, rt.purchase_at_source,
               rt.store_name, pil.external_article_code,
               pil.quantity_raw, pil.unit_raw, ie.quantity AS event_quantity,
               rtl.id AS receipt_line_id, rt.id AS receipt_id,
               ie.household_article_id AS household_article_id,
               COALESCE(rtl.corrected_quantity, rtl.quantity) AS receipt_quantity,
               COALESCE(rtl.corrected_unit, rtl.unit) AS receipt_unit,
               ie.price AS event_price, pil.line_price_raw AS import_price,
               ie.source_reference AS current_reference
        FROM purchase_import_batches b
        JOIN receipt_tables rt ON b.source_reference = 'receipt:' || rt.id
                              AND rt.household_id = b.household_id
        JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id
                            AND rr.household_id = rt.household_id
        JOIN purchase_import_lines pil ON pil.batch_id = b.id
        JOIN receipt_table_lines rtl ON rtl.receipt_table_id = rt.id
                                    AND pil.external_line_ref = 'receipt-line:' || rtl.id
        JOIN inventory_events ie ON ie.id = :event_id
                                AND ie.household_id = b.household_id
                                AND ie.household_article_id = pil.matched_household_article_id
                                AND ie.event_type = 'purchase'
                                AND ie.source = 'store_import'
        JOIN household_articles ha ON ha.id = ie.household_article_id
                                   AND ha.household_id = b.household_id
        WHERE b.id = :batch_id AND b.household_id = :household_id
          AND pil.id = :line_id AND rt.deleted_at IS NULL
          AND rr.deleted_at IS NULL AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rtl.is_deleted, FALSE) = FALSE
          AND rtl.line_role = 'product' AND CAST(rtl.inventory_eligible AS INTEGER) = 1
          AND COALESCE(rtl.external_article_code, '') = COALESCE(pil.external_article_code, '')
          AND COALESCE(ie.article_number, '') = COALESCE(pil.external_article_code, '')
          AND (rtl.matched_article_id IS NULL OR rtl.matched_article_id = '' OR rtl.matched_article_id = ha.id)
          AND (:repair_existing OR ie.source_reference IS NULL OR ie.source_reference = '' OR ie.source_reference = b.source_reference)
          AND (
               (NOT :repair_existing AND (ie.source_line_id IS NULL OR ie.source_line_id = '' OR ie.source_line_id = pil.id))
               OR (:repair_existing AND pil.processing_status = 'processed'
                   AND pil.processed_event_id = ie.id
                   AND ie.household_article_id = rtl.matched_article_id)
          )
          AND NOT EXISTS (
              SELECT 1 FROM purchase_import_lines other
              WHERE other.processed_event_id = ie.id AND other.id <> pil.id
          )
    """ + (" FOR UPDATE OF b, rt, rr, pil, rtl, ie" if repair_existing else "")), params).mappings().first()
    if not source or not source.get("purchase_at"):
        raise HTTPException(status_code=409, detail="Exacte bron van de aankoopboeking ontbreekt")
    if repair_existing:
        price = _receipt_repair_proof(conn, household_id=str(household_id), source=source)
        # Preserve event chronology, quantity, identity and stock projection.
        updated = conn.execute(text("""
            UPDATE inventory_events
            SET source_reference = :source_reference, source_line_id = :line_id,
                supplier_name = COALESCE(NULLIF(TRIM(:store_name), ''), supplier_name),
                price = :price
            WHERE id = :event_id AND household_id = :household_id
        """), {**params, "source_reference": source["source_reference"],
               "store_name": source.get("store_name") or "", "price": price})
        imported = conn.execute(text("""
            UPDATE purchase_import_lines SET line_price_raw = :price
            WHERE id = :line_id AND batch_id = :batch_id
              AND processing_status = 'processed' AND processed_event_id = :event_id
              AND EXISTS (SELECT 1 FROM purchase_import_batches b
                          WHERE b.id = :batch_id AND b.household_id = :household_id)
        """), {**params, "price": price})
        if updated.rowcount != 1 or imported.rowcount != 1:
            raise HTTPException(status_code=409, detail="Aankoopboeking is intussen gewijzigd")
        return True
    event_price = source.get("event_price")
    import_price = source.get("import_price")
    if ((event_price is None) != (import_price is None) or
            (event_price is not None and Decimal(str(event_price)) != Decimal(str(import_price)))):
        raise HTTPException(status_code=409, detail="Aankoopbedrag wijkt af van de geboekte bonregel")
    receipt_link = conn.execute(text("""
        UPDATE receipt_table_lines
        SET matched_article_id = :article_id, article_match_status = 'matched',
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :receipt_line_id AND receipt_table_id = :receipt_id
          AND (matched_article_id IS NULL OR matched_article_id = '' OR matched_article_id = :article_id)
          AND EXISTS (SELECT 1 FROM receipt_tables rt
                      WHERE rt.id = :receipt_id AND rt.household_id = :household_id)
    """), {**params, "article_id": source["household_article_id"],
           "receipt_line_id": source["receipt_line_id"], "receipt_id": source["receipt_id"]})
    if receipt_link.rowcount != 1:
        raise HTTPException(status_code=409, detail="Bonartikelkoppeling is intussen gewijzigd")
    purchase_at = str(source["purchase_at"]).strip()
    precision = "date" if source.get("purchase_at_source") == "import_default" else "datetime"
    if len(purchase_at) == 10:
        purchase_at += "T00:00:00+00:00"
        precision = "date"
    updated = conn.execute(text("""
        UPDATE inventory_events
        SET effective_at = :effective_at, effective_at_precision = :precision,
            event_priority = 10, source_reference = :source_reference,
            source_line_id = :line_id,
            supplier_name = COALESCE(NULLIF(TRIM(:store_name), ''), supplier_name)
        WHERE id = :event_id AND household_id = :household_id
    """), {**params, "effective_at": purchase_at, "precision": precision,
           "source_reference": source["source_reference"],
           "store_name": source.get("store_name") or ""})
    if updated.rowcount != 1:
        raise HTTPException(status_code=409, detail="Aankoopboeking is intussen gewijzigd")
    return True


def _reconcile_if_temporal_event_exists(
    conn,
    *,
    household_id: str,
    household_article_id: str,
    inventory_id: str,
    quantity: int,
    space_id: str | None,
    sublocation_id: str | None,
) -> None:
    if not _temporal_ledger_available_for_article(conn, household_id, household_article_id):
        return
    # Receipt provenance was bound by the exact purchase writer before
    # replay; never infer it from another pending line or untagged event.
    reconcile_inventory_total(
        conn,
        household_id=str(household_id),
        household_article_id=str(household_article_id),
        preferred_inventory_id=str(inventory_id),
    )


def _find_inventory_identity(
    conn,
    *,
    household_id: str,
    household_article_id: str,
    space_id: str | None,
    sublocation_id: str | None,
):
    return conn.execute(
        text(
            """
            SELECT id, aantal
            FROM inventory
            WHERE household_id = :household_id
              AND household_article_id = :household_article_id
              AND COALESCE(space_id, '') = COALESCE(:space_id, '')
              AND COALESCE(sublocation_id, '') = COALESCE(:sublocation_id, '')
              AND COALESCE(status, 'active') = 'active'
            LIMIT 1
            """
        ),
        {
            "household_id": household_id,
            "household_article_id": household_article_id,
            "space_id": space_id,
            "sublocation_id": sublocation_id,
        },
    ).mappings().first()


def _increase_existing_inventory(
    conn,
    *,
    inventory_id: str,
    household_id: str,
    household_article_id: str,
    article_name_snapshot: str,
    quantity: int,
) -> None:
    conn.execute(
        text(
            """
            UPDATE inventory
            SET aantal = COALESCE(aantal, 0) + :quantity,
                naam = :article_name_snapshot,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :inventory_id
              AND household_id = :household_id
              AND household_article_id = :household_article_id
            """
        ),
        {
            "inventory_id": inventory_id,
            "household_id": household_id,
            "household_article_id": household_article_id,
            "article_name_snapshot": article_name_snapshot,
            "quantity": quantity,
        },
    )


def apply_inventory_purchase_by_identity(
    conn,
    *,
    household_id: str,
    household_article_id: str,
    quantity: float,
    space_id: str | None,
    sublocation_id: str | None,
) -> str:
    article = require_household_article(conn, household_id, household_article_id)
    normalized_household_id = str(article["household_id"])
    normalized_article_id = str(article["id"])
    article_name_snapshot = str(article.get("naam") or "").strip()
    normalized_space_id = _normalize(space_id) or None
    normalized_sublocation_id = _normalize(sublocation_id) or None
    quantity_value = int(quantity)

    if quantity_value <= 0:
        raise HTTPException(status_code=400, detail="Voorraadaantal moet groter zijn dan 0")

    ensure_locationless_inventory_identity_guard(conn)
    existing = _find_inventory_identity(
        conn,
        household_id=normalized_household_id,
        household_article_id=normalized_article_id,
        space_id=normalized_space_id,
        sublocation_id=normalized_sublocation_id,
    )

    if existing:
        inventory_id = str(existing["id"])
        _increase_existing_inventory(
            conn,
            inventory_id=inventory_id,
            household_id=normalized_household_id,
            household_article_id=normalized_article_id,
            article_name_snapshot=article_name_snapshot,
            quantity=quantity_value,
        )
        _reconcile_if_temporal_event_exists(
            conn,
            household_id=normalized_household_id,
            household_article_id=normalized_article_id,
            inventory_id=inventory_id,
            quantity=quantity_value,
            space_id=normalized_space_id,
            sublocation_id=normalized_sublocation_id,
        )
        return inventory_id

    inventory_id = uuid.uuid4().hex
    try:
        conn.execute(
            text(
                """
                INSERT INTO inventory (
                    id, naam, aantal, household_id, household_article_id,
                    space_id, sublocation_id, status, updated_at
                ) VALUES (
                    :id, :article_name_snapshot, :quantity, :household_id, :household_article_id,
                    :space_id, :sublocation_id, 'active', CURRENT_TIMESTAMP
                )
                """
            ),
            {
                "id": inventory_id,
                "article_name_snapshot": article_name_snapshot,
                "quantity": quantity_value,
                "household_id": normalized_household_id,
                "household_article_id": normalized_article_id,
                "space_id": normalized_space_id,
                "sublocation_id": normalized_sublocation_id,
            },
        )
    except IntegrityError:
        if normalized_space_id is not None or normalized_sublocation_id is not None:
            raise
        existing = _find_inventory_identity(
            conn,
            household_id=normalized_household_id,
            household_article_id=normalized_article_id,
            space_id=None,
            sublocation_id=None,
        )
        if not existing:
            raise
        inventory_id = str(existing["id"])
        _increase_existing_inventory(
            conn,
            inventory_id=inventory_id,
            household_id=normalized_household_id,
            household_article_id=normalized_article_id,
            article_name_snapshot=article_name_snapshot,
            quantity=quantity_value,
        )

    _reconcile_if_temporal_event_exists(
        conn,
        household_id=normalized_household_id,
        household_article_id=normalized_article_id,
        inventory_id=inventory_id,
        quantity=quantity_value,
        space_id=normalized_space_id,
        sublocation_id=normalized_sublocation_id,
    )
    return inventory_id

def _receipt_repair_price(source, *, gross, paid, reconciled):
    """Preserve already-net values; never allocate an unproven discount."""
    def amount(value):
        if value is None:
            return None
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError("Nonfinite purchase price")
        return result

    event, imported = amount(source.get("event_price")), amount(source.get("import_price"))
    gross, paid = amount(gross), amount(paid)
    wrong_reference = source.get("current_reference") not in (None, "", source["source_reference"])
    if not reconciled or gross is None or paid is None or paid < 0:
        if event != imported or wrong_reference:
            raise HTTPException(status_code=409, detail="Aankoopbedrag of bronverwijzing onbewezen")
        return event
    if wrong_reference or event != imported:
        if event not in (gross, paid) or imported not in (gross, paid):
            raise HTTPException(status_code=409, detail="Tegenstrijdige aankoopbron of bedragen")
    return paid


def _receipt_repair_proof(conn, *, household_id, source, cache=None):
    from app.services.receipt_stock_review_service import checked_stock_quantity
    from app.receipt_ingestion.parsing.financial_helpers import (
        receipt_paid_line_amounts, receipt_signed_totals_match,
    )

    quantity = checked_stock_quantity(source.get("quantity_raw"), source.get("unit_raw"))
    receipt_quantity = checked_stock_quantity(source.get("receipt_quantity"), source.get("receipt_unit"))
    if (quantity <= 0 or quantity != receipt_quantity
            or Decimal(str(source.get("event_quantity") or 0)) != quantity):
        raise HTTPException(status_code=409, detail="Aankoophoeveelheid wijkt af van bronregel")
    receipt_id = str(source["receipt_id"])
    if cache is None:
        cache = {}
    if receipt_id not in cache:
        header = conn.execute(text("""
            SELECT total_amount, discount_total FROM receipt_tables
            WHERE id = :receipt_id AND household_id = :household_id
        """), {"receipt_id": receipt_id, "household_id": household_id}).mappings().one()
        rows = conn.execute(text("""
            SELECT rtl.id, COALESCE(rtl.corrected_line_total, rtl.line_total) AS line_total,
                   rtl.discount_amount, rtl.line_role, rtl.inventory_eligible
            FROM receipt_table_lines rtl
            JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
            WHERE rt.id = :receipt_id AND rt.household_id = :household_id
              AND COALESCE(rtl.is_deleted, FALSE) = FALSE
            ORDER BY rtl.line_index, rtl.id
        """), {"receipt_id": receipt_id, "household_id": household_id}).mappings().all()
        args = {"total_amount": header["total_amount"], "receipt_discount": header["discount_total"]}
        cache[receipt_id] = (
            {str(row["id"]): row["line_total"] for row in rows},
            receipt_paid_line_amounts(rows, **args),
            receipt_signed_totals_match(rows, **args),
        )
    gross, discounts, reconciled = cache[receipt_id]
    line_id = str(source["receipt_line_id"])
    return _receipt_repair_price(
        source, gross=gross.get(line_id),
        paid=discounts.get(line_id, gross.get(line_id)), reconciled=reconciled,
    )


def read_receipt_purchase_metadata_repair_candidates(conn, *, household_id: str) -> list[dict]:
    """Only exact persisted event links are proposed, never date/name peers."""
    rows = conn.execute(text("""
        SELECT b.id AS batch_id, pil.id AS line_id, ie.id AS event_id,
               b.source_reference, b.source_reference AS expected_reference,
               ie.source_reference AS current_reference,
               ie.source_line_id AS current_line_id, rt.store_name AS expected_supplier,
               ie.supplier_name AS current_supplier,
               rt.id AS receipt_id, rtl.id AS receipt_line_id,
               pil.quantity_raw, pil.unit_raw, ie.quantity AS event_quantity,
               COALESCE(rtl.corrected_quantity, rtl.quantity) AS receipt_quantity,
               COALESCE(rtl.corrected_unit, rtl.unit) AS receipt_unit,
               ie.price AS event_price, pil.line_price_raw AS import_price
        FROM purchase_import_batches b
        JOIN receipt_tables rt ON b.source_reference = 'receipt:' || rt.id
                              AND rt.household_id = b.household_id
        JOIN purchase_import_lines pil ON pil.batch_id = b.id
        JOIN receipt_table_lines rtl ON pil.external_line_ref = 'receipt-line:' || rtl.id
                                    AND rtl.receipt_table_id = rt.id
        JOIN inventory_events ie ON ie.id = pil.processed_event_id
                                AND ie.household_id = b.household_id
        JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id
                            AND rr.household_id = b.household_id
        WHERE b.household_id = :household_id AND b.source_type = 'receipt'
          AND pil.processing_status = 'processed' AND rt.purchase_at IS NOT NULL
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rtl.is_deleted, FALSE) = FALSE
          AND rtl.line_role = 'product' AND CAST(rtl.inventory_eligible AS INTEGER) = 1
          AND ie.event_type = 'purchase' AND ie.source = 'store_import'
          AND ie.household_article_id = pil.matched_household_article_id
          AND ie.household_article_id = rtl.matched_article_id
          AND COALESCE(ie.article_number, '') = COALESCE(rtl.external_article_code, '')
          AND COALESCE(pil.external_article_code, '') = COALESCE(rtl.external_article_code, '')
          AND NOT EXISTS (SELECT 1 FROM purchase_import_lines other
                          WHERE other.processed_event_id = ie.id AND other.id <> pil.id)
          AND (ie.source_line_id IS DISTINCT FROM pil.id
               OR ie.source_reference IS DISTINCT FROM b.source_reference
               OR (NULLIF(TRIM(rt.store_name), '') IS NOT NULL
                   AND ie.supplier_name IS DISTINCT FROM TRIM(rt.store_name))
               OR ie.price IS DISTINCT FROM pil.line_price_raw
               OR ie.price IS DISTINCT FROM COALESCE(rtl.corrected_line_total, rtl.line_total)
               OR COALESCE(rtl.discount_amount, 0) < 0)
        ORDER BY b.id, pil.id
    """), {"household_id": str(household_id)}).mappings().all()
    result = []
    cache = {}
    for row in rows:
        item = dict(row)
        try:
            expected = _receipt_repair_proof(
                conn, household_id=str(household_id), source=item, cache=cache,
            )
        except (HTTPException, ValueError, ArithmeticError) as exc:
            item["repair_status"] = "review_required"
            item["reason"] = str(getattr(exc, "detail", "Ongeldig aankoopbedrag"))
            result.append(item)
            continue
        supplier = str(item.get("expected_supplier") or "").strip() or item["current_supplier"]
        item["expected_supplier"] = supplier
        item["expected_price"] = expected
        if (item["current_reference"] != item["expected_reference"]
                or item["current_line_id"] != item["line_id"]
                or item["current_supplier"] != supplier
                or item["event_price"] != expected or item["import_price"] != expected):
            item["repair_status"] = "proven"
            result.append(item)
    return result

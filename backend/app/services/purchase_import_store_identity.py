"""Authoritative store name from purchase-import batch metadata.

This source-only value must be shared by overview, OFF search and confirmation.
Never infer a store from product brand or user-supplied link payload.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text


def retailer_from_purchase_import_payload(raw_payload: Any) -> str:
    if not raw_payload:
        return ""
    try:
        payload = json.loads(raw_payload) if isinstance(raw_payload, (str, bytes, bytearray)) else raw_payload
    except (TypeError, ValueError):
        return ""
    if not isinstance(payload, dict):
        return ""

    metadata = payload.get("batch_metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    for value in (
        metadata.get("store_name"),
        metadata.get("store_label"),
        payload.get("store_name"),
        payload.get("store_label"),
        payload.get("retailer_code"),
        payload.get("retailer"),
    ):
        normalized = str(value or "").strip()
        if normalized and normalized.lower() not in {"-", "import", "onbekend", "unknown"}:
            return normalized
    return ""


def read_receipt_batch_retailer(conn, *, household_id: str, batch_id: str) -> str:
    """Return the retailer from the persisted receipt source, never its batch label.

    The synthetic 'receipt' provider remains the technical Uitpakken provider.
    A digital source is owned by the same household as the batch and raw receipt.
    Manual/scan sources retain their existing non-retailer route.
    """
    row = conn.execute(text("""
        SELECT rs.type AS source_type, rs.source_path AS source_path
        FROM purchase_import_batches b
        JOIN receipt_tables rt ON b.source_reference = 'receipt:' || rt.id
                              AND rt.household_id = b.household_id
        JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id
                            AND rr.household_id = rt.household_id
        JOIN receipt_sources rs ON rs.id = rr.source_id
                                AND rs.household_id = rr.household_id
        WHERE b.id = :batch_id AND b.household_id = :household_id
          AND b.source_type = 'receipt'
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
        LIMIT 1
    """), {"household_id": household_id, "batch_id": batch_id}).mappings().first()
    if not row or row.get("source_type") != "retailer_api":
        return ""
    retailer = str(row.get("source_path") or "").strip().lower()
    if retailer not in {"ah", "jumbo", "lidl"}:
        raise ValueError("Onbekende digitale winkelbron")
    return retailer

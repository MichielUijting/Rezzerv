"""Explicit operator repair of exact receipt purchase metadata and paid amounts.

Default is a read-only preview. Applying requires the unchanged preview digest.
No source receipts, stock quantities, dates, identities or catalog links change.
"""
from __future__ import annotations

import argparse
import hashlib
import json

from app.services.canonical_inventory_identity_service import (
    bind_receipt_purchase_event,
    read_receipt_purchase_metadata_repair_candidates,
)


def plan(conn, household_id):
    candidates = read_receipt_purchase_metadata_repair_candidates(conn, household_id=household_id)
    body = {"household_id": household_id, "candidates": candidates}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    return {**body, "preview_sha256": digest}


def apply_plan(conn, household_id, expected_sha):
    preview = plan(conn, household_id)
    if preview["preview_sha256"] != expected_sha:
        raise ValueError("Herstelbewijs gewijzigd; nieuwe voorvertoning vereist")
    count = 0
    for row in preview["candidates"]:
        if row["repair_status"] != "proven":
            continue
        if not bind_receipt_purchase_event(
            conn, household_id=household_id, batch_id=row["batch_id"],
            line_id=row["line_id"], event_id=row["event_id"], repair_existing=True,
        ):
            raise ValueError("Kassabonbron gewijzigd")
        count += 1
    remaining = plan(conn, household_id)
    if any(row["repair_status"] == "proven" for row in remaining["candidates"]):
        raise ValueError("Herstel niet idempotent; transactie afgebroken")
    return {"repaired": count, "remaining_review": remaining["candidates"]}


def main():
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--household-id", required=True)
    parser.add_argument("--apply-preview-sha256")
    args = parser.parse_args()
    owner = args.household_id.strip()
    if not owner or owner == "0":
        raise ValueError("Selecteer expliciet een gewoon huishouden")
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise ValueError("PostgreSQL vereist")
    from sqlalchemy import text
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE" +
                             ("" if args.apply_preview_sha256 else " READ ONLY"))
        if not conn.execute(text("SELECT 1 FROM household_registry WHERE id=:owner"),
                            {"owner": owner}).scalar():
            raise ValueError("Huishouden bestaat niet")
        result = (apply_plan(conn, owner, args.apply_preview_sha256)
                  if args.apply_preview_sha256 else plan(conn, owner))
    print(json.dumps({**result, "writes_database": bool(args.apply_preview_sha256)},
                     default=str, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

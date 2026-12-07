"""Explicit, conservative AH duplicate disposition; never a background writer.

Preview and apply use the same evidence. Apply is restricted to identical,
unapproved, entirely unlinked observations; all files and receipt lines remain.
No stock or cadence writer is called, because those cases are excluded.
"""
from __future__ import annotations

import hashlib
import json
from sqlalchemy import text
from app.maintenance.ah_duplicate_audit import audit
from app.services.receipt_duplicate_guard import archive_verified_duplicate_pair


def _eligible_group(group):
    records = group["records"]
    if len(records) != 2 or group["conflicting_source_payloads"] or group["conflicting_totals"] or group["conflicting_purchase_dates"]:
        return None
    if group["protected_user_data"] or group["article_matches_exist"] or group["linked_inventory_event_count"]:
        return None
    if any(r["archived_or_deleted"] or r["workflow_state"] != "active"
           or not r["receipt_table_id"] or r["source_pdf"] != "missing"
           or r["parse_status"] not in {"parsed", "review_needed", "partial"}
           for r in records):
        return None
    return sorted(records, key=lambda r: r["raw_receipt_id"])


def _dependency_evidence(conn, owner, record):
    rid = record["receipt_table_id"]
    # Preserve all line facts, including corrected/deleted/matched data, and
    # compare the stored observation, not just its raw source hash.
    rows = conn.execute(text("""
        SELECT to_jsonb(rtl) - ARRAY['id','receipt_table_id','logical_line_key','created_at','updated_at'] AS facts
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        WHERE rt.household_id=:owner AND rt.id=:rid
        ORDER BY rtl.line_index, rtl.id
        LIMIT 5001
    """), {"owner": owner, "rid": rid}).mappings().all()
    if not rows or len(rows) > 5000:
        return None
    facts = [row["facts"] for row in rows]
    if any(f.get("is_deleted") or f.get("is_validated") or
           f.get("matched_article_id") or f.get("matched_global_product_id") or
           f.get("article_match_status") not in (None, "unmatched") or
           any(v is not None for k,v in f.items() if k.startswith("corrected_"))
           for f in facts):
        return None
    dependencies = conn.execute(text("""
        SELECT (
          EXISTS (SELECT 1 FROM inventory_events e
                  WHERE e.household_id=:owner AND
                    (e.source_reference=:ref OR e.source_line_id IN
                       (SELECT id FROM receipt_table_lines WHERE receipt_table_id=:rid)))
          OR EXISTS (SELECT 1 FROM purchase_import_batches b
                     WHERE b.household_id=:owner AND b.source_reference=:ref)
          OR EXISTS (SELECT 1 FROM loyalty_stamp_transactions l
                     WHERE l.household_id=:owner AND l.receipt_table_id=:rid)
          OR EXISTS (SELECT 1 FROM raw_receipts rr
                     WHERE rr.household_id=:owner AND rr.duplicate_of_raw_receipt_id=:raw)
        ) AS dependent
    """), {"owner": owner, "rid": rid, "ref": "receipt:"+rid,
           "raw": record["raw_receipt_id"]}).scalar_one()
    return None if dependencies else facts


def build_repair_plan(conn, *, household_id, roots):
    report = audit(conn, household_id=household_id, roots=roots)
    actions = []
    if not report["unverified_source_counts"]:
        for group in report["exact_duplicates"]:
            pair = _eligible_group(group)
            if pair is None:
                continue
            keeper, duplicate = pair
            first = _dependency_evidence(conn, household_id, keeper)
            second = _dependency_evidence(conn, household_id, duplicate)
            if first is None or second is None or first != second:
                continue
            actions.append({"keeper_raw_id": keeper["raw_receipt_id"],
                            "duplicate_raw_id": duplicate["raw_receipt_id"],
                            "duplicate_table_id": duplicate["receipt_table_id"],
                            "source_sha256": duplicate["source_sha256"],
                            "line_facts_sha256": hashlib.sha256(json.dumps(first, sort_keys=True,
                                separators=(",", ":"), default=str).encode()).hexdigest()})
    payload = {"household_id": household_id, "actions": actions,
               "blocked_groups": report["exact_duplicate_groups"] - len(actions)}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True,
                            separators=(",", ":")).encode()).hexdigest()
    return {**payload, "plan_sha256": digest, "writes_inventory": False}


def apply_repair_plan(engine, *, household_id, roots, expected_plan_sha256):
    """Explicit operator-only call, atomic and stale-plan safe.

    No endpoint or scheduler invokes this function. Table locks are fail-fast
    and deliberately reserved for this separately authorized maintenance action.
    """
    if engine.dialect.name != "postgresql" or not household_id or household_id == "0":
        raise ValueError("PostgreSQL en regulier huishouden vereist")
    if not isinstance(expected_plan_sha256, str) or len(expected_plan_sha256) != 64:
        raise ValueError("Exact herstelplan vereist")
    with engine.begin() as conn:
        conn.exec_driver_sql("LOCK TABLE raw_receipts, receipt_sources, receipt_tables, "
                             "receipt_table_lines, inventory_events, purchase_import_batches, "
                             "loyalty_stamp_transactions IN SHARE ROW EXCLUSIVE MODE NOWAIT")
        plan = build_repair_plan(conn, household_id=household_id, roots=roots)
        if plan["plan_sha256"] != expected_plan_sha256:
            raise ValueError("Herstelplan gewijzigd; nieuwe diagnose vereist")
        for action in plan["actions"]:
            archive_verified_duplicate_pair(conn, household_id=household_id,
                duplicate_raw_id=action["duplicate_raw_id"],
                duplicate_table_id=action["duplicate_table_id"],
                keeper_raw_id=action["keeper_raw_id"])
        return {"archived_count": len(plan["actions"]), "plan_sha256": expected_plan_sha256,
                "writes_inventory": False}

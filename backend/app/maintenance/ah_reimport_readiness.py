"""Read-only AH history baseline before any separately authorized reimport.

This is deliberately NOT a repair plan. An authenticated AH availability scan,
backup and per-receipt preservation proof are still required before mutations.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from sqlalchemy import text

from app.maintenance.ah_duplicate_audit import (
    MAX_SOURCES, _AH_SOURCES, _identity_evidence, audit,
)

_DEPENDENCIES = """
SELECT
  (SELECT COUNT(*) FROM inventory_events e
   WHERE e.household_id=:owner AND
     (e.source_reference=:ref OR e.source_line_id IN
       (SELECT rtl.id FROM receipt_table_lines rtl WHERE rtl.receipt_table_id=:rid))) AS stock_events,
  (SELECT COUNT(*) FROM purchase_import_batches b
   WHERE b.household_id=:owner AND b.source_reference=:ref) AS import_batches,
  (SELECT COUNT(*) FROM loyalty_stamp_transactions l
   WHERE l.household_id=:owner AND l.receipt_table_id=:rid) AS loyalty_transactions,
  (SELECT COUNT(*) FROM receipt_table_lines rtl
   WHERE rtl.receipt_table_id=:rid AND
     (COALESCE(rtl.is_validated,FALSE) OR COALESCE(rtl.is_deleted,FALSE) OR
      rtl.corrected_raw_label IS NOT NULL OR rtl.corrected_quantity IS NOT NULL OR
      rtl.corrected_unit IS NOT NULL OR rtl.corrected_line_total IS NOT NULL)) AS protected_lines,
  (SELECT COUNT(DISTINCT b.household_article_id)
   FROM household_historical_auto_stock_baselines b
   JOIN receipt_table_lines rtl ON rtl.matched_article_id=b.household_article_id
   WHERE b.household_id=:owner AND rtl.receipt_table_id=:rid) AS baseline_articles,
  (SELECT COUNT(DISTINCT c.household_article_id)
   FROM household_historical_purchase_cadences c
   JOIN receipt_table_lines rtl ON rtl.matched_article_id=c.household_article_id
   WHERE c.household_id=:owner AND rtl.receipt_table_id=:rid) AS cadence_articles
"""

_CHECKPOINTS = """
SELECT known_receipt_ids_json
FROM personal_retailer_account_credentials
WHERE household_id=:owner AND provider='ah'
"""


def _checkpoint_counts(conn, household_id: str, external_ids: set[str]) -> dict:
    rows = conn.execute(text(_CHECKPOINTS), {"owner": household_id}).mappings().all()
    known = Counter()
    malformed = 0
    for row in rows:
        try:
            entries = json.loads(row["known_receipt_ids_json"] or "[]")
            if not isinstance(entries, list) or any(not isinstance(x, str) for x in entries):
                raise ValueError("bad checkpoint shape")
        except (ValueError, TypeError):
            malformed += 1
            continue
        for external_id in set(entries) & external_ids:
            known[external_id] += 1
    return {"personal_connections": len(rows), "malformed_checkpoints": malformed,
            "verified_receipts_known_by_any_person": len(known),
            "known_by_person_count": dict(sorted(known.items()))}


def build_readonly_snapshot(conn, *, household_id: str, roots: tuple[Path, ...]) -> dict:
    """Produce evidence, never automatic permission to remove or replay a receipt."""
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("Regulier huishouden vereist")
    duplicates = audit(conn, household_id=owner, roots=roots)
    rows = conn.execute(text(_AH_SOURCES), {"owner": owner, "limit": MAX_SOURCES + 1}).mappings().all()
    if len(rows) > MAX_SOURCES:
        raise ValueError("AH-bronnenlimiet overschreden")
    groups = defaultdict(list)
    unverified = Counter()
    review_indicators = Counter()
    parse_states = Counter()
    for row in rows:
        try:
            external_id, _, pdf_state, _ = _identity_evidence(row, roots)
        except (OSError, ValueError, TypeError, KeyError):
            # Never guess an external identity from a filename or source row.
            unverified["unverified_or_damaged_source"] += 1
            continue
        rid = str(row.get("receipt_id") or "")
        parse_status = str(row.get("parse_status") or "missing").strip().lower()
        parse_states[parse_status] += 1
        indicators = []
        if parse_status in {"failed", "partial", "review_needed", "missing"}:
            indicators.append("parse_or_review_state_needs_inspection")
        if row.get("total_amount") is None:
            indicators.append("receipt_total_missing")
        if row.get("purchase_at") is None:
            indicators.append("purchase_timestamp_missing")
        review_indicators.update(indicators)
        deps = {"stock_events": 0, "import_batches": 0, "loyalty_transactions": 0,
                "protected_lines": 0, "baseline_articles": 0, "cadence_articles": 0}
        if rid:
            result = conn.execute(text(_DEPENDENCIES), {
                "owner": owner, "rid": rid, "ref": "receipt:" + rid,
            }).mappings().one()
            deps = {key: int(result[key]) for key in deps}
        blockers = []
        if not rid:
            blockers.append("missing_receipt_table")
        if row.get("approved_at") is not None or deps["protected_lines"]:
            blockers.append("user_approval_or_manual_edits")
        if deps["stock_events"] or deps["import_batches"]:
            blockers.append("current_stock_or_unpack_dependencies")
        if deps["baseline_articles"] or deps["cadence_articles"]:
            blockers.append("historical_stock_or_cadence_dependencies")
        if deps["loyalty_transactions"]:
            blockers.append("loyalty_transactions_to_reconcile")
        if row.get("raw_deleted_at") or row.get("receipt_deleted_at") or row.get("duplicate_of_raw_receipt_id"):
            blockers.append("already_archived_or_removed")
        if pdf_state != "verified_sha256":
            blockers.append("original_pdf_not_verified")
        groups[external_id].append({
            "raw_receipt_id": str(row["raw_id"]), "receipt_table_id": rid or None,
            "original_pdf_state": pdf_state, "parse_status": parse_status,
            "review_indicators": indicators, "dependencies": deps,
            "blockers": sorted(set(blockers)),
        })
    verified_ids = set(groups)
    checkpoint = _checkpoint_counts(conn, owner, verified_ids)
    result = {
        "status": "read_only_incomplete", "household_id": owner,
        "stored_source_count": len(rows), "verified_external_receipt_count": len(verified_ids),
        "unverified_sources": dict(unverified),
        "duplicate_groups": duplicates["exact_duplicate_groups"],
        "duplicate_source_records": duplicates["extra_records_in_exact_groups"],
        "parse_status_counts": dict(sorted(parse_states.items())),
        "potential_review_indicators": dict(sorted(review_indicators.items())),
        "review_indicator_is_proof_of_wrong_import": False,
        "receipt_groups": [
            {"external_receipt_id": key, "observations": sorted(value, key=lambda x: x["raw_receipt_id"]),
             "duplicate": len(value) > 1}
            for key, value in sorted(groups.items())
        ],
        "personal_checkpoints": checkpoint,
        "provider_availability": "not_checked_offline",
        "financial_reconciliation": "not_checked",
        "backup_verified": False,
        "safe_to_apply": False, "writes_receipts": False, "writes_inventory": False,
        "next_required_evidence": ["verified_backup", "authenticated_account_history_per_owner",
                                    "financial_and_line_review", "historical_and_current_stock_replay",
                                    "loyalty_reconciliation", "explicit_po_approval"],
    }
    digest = hashlib.sha256(json.dumps(result, sort_keys=True, default=str,
                                       separators=(",", ":")).encode()).hexdigest()
    return {**result, "snapshot_sha256": digest}


def main(argv=None):
    import argparse
    import os
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info

    parser = argparse.ArgumentParser(description="Inhuis AH-herimport: read-only nulmeting")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--household-id")
    selection.add_argument("--household-index", type=int)
    selection.add_argument("--list-households", action="store_true")
    args = parser.parse_args(argv)
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise SystemExit("STOP: PostgreSQL runtime vereist")
    if engine.dialect.name != "postgresql":
        raise SystemExit("STOP: PostgreSQL vereist")
    roots = (Path("/app/data"), Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT", "/app/data/retailer-receipts/raw")))
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if args.list_households or args.household_index is not None:
                from app.maintenance.pr732_independent_stock_audit import list_audit_households
                choices = list_audit_households(conn)
                if args.list_households:
                    report = {"status": "choose_household", "writes_receipts": False,
                              "households": [{"index": n, "name": h["name"], "receipts": h["receipts"]}
                                             for n, h in enumerate(choices, 1)]}
                else:
                    if args.household_index < 1 or args.household_index > len(choices):
                        raise ValueError("Ongeldige huishoudkeuze")
                    report = build_readonly_snapshot(
                        conn, household_id=choices[args.household_index - 1]["id"], roots=roots)
                    report["household_name"] = choices[args.household_index - 1]["name"]
            else:
                report = build_readonly_snapshot(conn, household_id=args.household_id, roots=roots)
            conn.rollback()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except Exception as exc:
        # Do not log source payloads, database URLs, SQL or token material.
        print(json.dumps({"status": "BLOCKED", "error_type": type(exc).__name__,
                          "message": "Nulmeting onvolledig; geen gegevens gewijzigd."}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

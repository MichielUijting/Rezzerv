"""Read-only AH duplicate evidence: group only by verified external receipt ID.

No automatic survivor, repairs, receipt/stock writes or filename-only matching.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import sys

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from app.maintenance.ah_pdf_comparison import _read_bounded

MAX_SOURCES = 5000

_AH_SOURCES = """
SELECT rr.id AS raw_id, rr.storage_path, rr.sha256_hash, rr.original_filename,
       rr.deleted_at AS raw_deleted_at, rr.duplicate_of_raw_receipt_id,
       rt.id AS receipt_id, rt.parse_status, rt.workflow_state,
       rt.deleted_at AS receipt_deleted_at, rt.approved_at, rt.purchase_at,
       rt.total_amount, rt.discount_total,
       (SELECT COUNT(*) FROM receipt_table_lines rtl
        WHERE rtl.receipt_table_id=rt.id AND COALESCE(rtl.is_deleted,FALSE)=FALSE
          AND (COALESCE(rtl.is_validated,FALSE)=TRUE
               OR rtl.corrected_raw_label IS NOT NULL
               OR rtl.corrected_quantity IS NOT NULL
               OR rtl.corrected_unit IS NOT NULL
               OR rtl.corrected_line_total IS NOT NULL)) AS protected_lines,
       (SELECT COUNT(*) FROM receipt_table_lines rtl
        WHERE rtl.receipt_table_id=rt.id AND COALESCE(rtl.is_deleted,FALSE)=FALSE
          AND rtl.matched_article_id IS NOT NULL) AS matched_lines,
       (SELECT COUNT(*) FROM receipt_table_lines rtl
        WHERE rtl.receipt_table_id=rt.id AND COALESCE(rtl.is_deleted,FALSE)=FALSE
          AND rtl.inventory_eligible=1) AS inventory_candidates
FROM raw_receipts rr
JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rr.household_id
LEFT JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id AND rt.household_id=rr.household_id
WHERE rr.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='ah'
ORDER BY rr.id, rt.id LIMIT :limit
"""


def _identity_evidence(row, roots):
    path = Path(str(row["storage_path"] or ""))
    root = next((root for root in roots if path.resolve().is_relative_to(root.resolve())), None)
    if root is None:
        raise ValueError("outside_storage")
    raw = _read_bounded(path, root)
    if hashlib.sha256(raw).hexdigest() != str(row["sha256_hash"]):
        raise ValueError("source_hash_mismatch")
    try:
        envelope = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("invalid_source_json") from exc
    if not isinstance(envelope, dict) or envelope.get("provider") != "ah":
        raise ValueError("source_not_ah")
    external_id = envelope.get("external_receipt_id")
    if not isinstance(external_id, str) or not external_id.strip() or len(external_id) > 240:
        raise ValueError("external_identity_unverified")
    receipt = envelope.get("receipt")
    if not isinstance(receipt, dict):
        raise ValueError("receipt_source_unverified")
    companion = Path(str(path) + ".source-preview.pdf")
    if companion.exists() or companion.is_symlink():
        try:
            pdf = _read_bounded(companion, root)
            if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
                pdf_state = "invalid"
            elif receipt.get("_ah_pdf_fallback_source") == "authenticated_original_pdf_v1":
                pdf_state = ("verified_sha256" if hashlib.sha256(pdf).hexdigest() == receipt.get("_ah_pdf_sha256")
                             else "integrity_conflict")
            else:
                pdf_state = "present_without_source_digest"
        except (ValueError, OSError):
            pdf_state = "unverified"
    else:
        pdf_state = "missing"
    return external_id, receipt, pdf_state


def audit(conn, *, household_id, roots):
    if not household_id or str(household_id) == "0":
        raise ValueError("regular household required")
    rows = conn.execute(text(_AH_SOURCES),
                        {"owner": household_id, "limit": MAX_SOURCES + 1}).mappings().all()
    if len(rows) > MAX_SOURCES:
        raise ValueError("source_limit")
    groups = defaultdict(dict)
    rejected = Counter()
    collisions = defaultdict(set)
    for row in rows:
        try:
            external_id, payload, pdf_state = _identity_evidence(row, roots)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            code = str(exc) if isinstance(exc, ValueError) and str(exc) in {
                "outside_storage", "missing_or_oversized_source", "oversized_source",
                "source_hash_mismatch", "invalid_source_json", "source_not_ah",
                "external_identity_unverified", "receipt_source_unverified",
            } else "unverified_source"
            rejected[code] += 1
            continue
        collisions[str(row.get("original_filename") or "")].add(external_id)
        source_id = str(row.get("raw_id") or "")
        if source_id in groups[external_id]:
            rejected["multiple_table_rows_for_source"] += 1
            continue
        groups[external_id][source_id] = {
            "raw_receipt_id": source_id,
            "receipt_table_id": str(row.get("receipt_id") or ""),
            "source_sha256": str(row.get("sha256_hash") or ""),
            "source_pdf": pdf_state,
            "parse_status": row.get("parse_status"),
            "workflow_state": row.get("workflow_state"),
            "archived_or_deleted": bool(row.get("raw_deleted_at") or row.get("receipt_deleted_at")
                                        or row.get("duplicate_of_raw_receipt_id")),
            "purchase_date": str(row.get("purchase_at") or "")[:10] or None,
            "total_amount": str(row.get("total_amount")) if row.get("total_amount") is not None else None,
            "discount_total": str(row.get("discount_total")) if row.get("discount_total") is not None else None,
            "approved": row.get("approved_at") is not None,
            "protected_lines": int(row.get("protected_lines") or 0),
            "matched_lines": int(row.get("matched_lines") or 0),
            "inventory_candidates": int(row.get("inventory_candidates") or 0),
            "api_has_discounts": "discounts" in payload or "discountTotal" in payload,
            "api_has_payments": "payments" in payload,
            "api_has_return_payment": "returnPayment" in payload,
        }
    duplicates = []
    for external_id, matched in sorted(groups.items()):
        entries = list(matched.values())
        if len(entries) < 2:
            continue
        duplicates.append({
            "external_receipt_id": external_id,
            "source_count": len(entries),
            "conflicting_source_payloads": len({x["source_sha256"] for x in entries}) > 1,
            "conflicting_totals": len({x["total_amount"] for x in entries}) > 1,
            "conflicting_purchase_dates": len({x["purchase_date"] for x in entries}) > 1,
            "protected_user_data": any(x["approved"] or x["protected_lines"] for x in entries),
            "article_matches_exist": any(x["matched_lines"] for x in entries),
            "potential_stock_inputs": any(x["inventory_candidates"] for x in entries),
            "actual_stock_effect": "not_established_read_only",
            "safe_survivor": None,
            "records": entries,
        })
    return {
        "status": "read_only",
        "scope": "verified_household_ah_external_identity",
        "sources_examined": len(rows),
        "sources_with_verified_identity": sum(len(g) for g in groups.values()),
        "exact_duplicate_groups": len(duplicates),
        "extra_records_in_exact_groups": sum(g["source_count"] - 1 for g in duplicates),
        "filename_collisions_with_different_identities": sum(len(ids) > 1 for ids in collisions.values()),
        "unverified_source_counts": dict(rejected),
        "exact_duplicates": duplicates,
        "safe_to_auto_merge": False,
        "writes_receipts": False,
        "writes_inventory": False,
        "limitations": [
            "Unverified sources and same-filename entries are never assumed to be the same purchase.",
            "Potential inventory rows are not proof of actual stock mutations.",
            "No canonical survivor is chosen; user corrections and approvals are protected.",
        ],
    }


def main():
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    from app.maintenance.pr732_independent_stock_audit import list_audit_households
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise SystemExit("STOP: PostgreSQL runtime vereist")
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            choices = list_audit_households(conn)
            if sys.argv[1:] == ["--list-households"]:
                for index, option in enumerate(choices, 1):
                    print(f"{index}. {option['name']} ({option['receipts']} bonnen)")
                return
            if len(sys.argv) != 2 or not sys.argv[1].startswith("--household-index="):
                raise ValueError("explicit household choice required")
            index = int(sys.argv[1].split("=", 1)[1])
            if not 1 <= index <= len(choices):
                raise ValueError("invalid household choice")
            selected = choices[index - 1]
            roots = (Path("/app/data"), Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT", "/app/data/retailer-receipts/raw")))
            report = audit(conn, household_id=selected["id"], roots=roots)
            report["household_name"] = selected["name"]
            conn.rollback()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except Exception as exc:
        # Never export SQL text, connection URLs, parameters or source data.
        diagnostic = {"status": "BLOCKED", "reason": "Leescontrole niet volledig; data ongewijzigd.",
                      "error_type": type(exc).__name__}
        if isinstance(exc, DBAPIError):
            sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
            if isinstance(sqlstate, str) and len(sqlstate) == 5 and sqlstate.isascii() and sqlstate.isalnum():
                diagnostic["sqlstate"] = sqlstate
        print(json.dumps(diagnostic))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

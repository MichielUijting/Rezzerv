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


_STOCK_EVIDENCE = """
SELECT rt.id AS receipt_id, rtl.id AS line_id, rtl.line_role,
       rtl.inventory_eligible, rtl.is_deleted,
       ha.id AS household_article_id,
       e.id AS event_id, e.event_type, e.quantity AS event_quantity,
       b.household_article_id AS baseline_article_id,
       c.household_article_id AS cadence_article_id
FROM receipt_tables rt
JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
JOIN receipt_table_lines rtl ON rtl.receipt_table_id=rt.id
LEFT JOIN household_articles ha ON ha.id=rtl.matched_article_id AND ha.household_id=rt.household_id
LEFT JOIN inventory_events e ON e.source_line_id=rtl.id AND e.household_id=rt.household_id
LEFT JOIN household_historical_auto_stock_baselines b
  ON b.household_article_id=ha.id AND b.household_id=rt.household_id
LEFT JOIN household_historical_purchase_cadences c
  ON c.household_article_id=ha.id AND c.household_id=rt.household_id
WHERE rt.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='ah'
ORDER BY rt.id, rtl.id, e.id LIMIT :limit
"""
MAX_EVIDENCE_ROWS = 100000


def _stock_evidence(rows):
    """Distinguish persisted event evidence from merely related projections.

    A baseline/cadence on the same article does not prove that this receipt
    contributed to it. Never infer a reversible stock delta from these links.
    """
    by_receipt = defaultdict(lambda: {
        "events": {}, "financial_events": set(), "articles": set(),
        "baseline_articles": set(), "cadence_articles": set(),
    })
    for row in rows:
        record = by_receipt[str(row["receipt_id"])]
        article = row.get("household_article_id")
        if article:
            record["articles"].add(str(article))
        if row.get("baseline_article_id"):
            record["baseline_articles"].add(str(row["baseline_article_id"]))
        if row.get("cadence_article_id"):
            record["cadence_articles"].add(str(row["cadence_article_id"]))
        event = row.get("event_id")
        if event:
            record["events"][str(event)] = str(row.get("event_type") or "unknown")
            if row.get("line_role") == "financial" or row.get("inventory_eligible") == 0:
                record["financial_events"].add(str(event))
    return by_receipt


def _group_stock_evidence(entries, evidence):
    events = {}
    financial = set()
    articles = set()
    baseline = set()
    cadence = set()
    event_receipts = 0
    for entry in entries:
        found = evidence.get(entry["receipt_table_id"], {})
        linked = found.get("events", {})
        event_receipts += bool(linked)
        events.update(linked)
        financial.update(found.get("financial_events", ()))
        articles.update(found.get("articles", ()))
        baseline.update(found.get("baseline_articles", ()))
        cadence.update(found.get("cadence_articles", ()))
        entry["linked_inventory_event_count"] = len(linked)
        entry["linked_financial_event_count"] = len(found.get("financial_events", ()))
    return {
        "linked_inventory_event_count": len(events),
        "event_types": dict(Counter(events.values())),
        "receipts_with_linked_events": event_receipts,
        "linked_financial_event_count": len(financial),
        "affected_household_article_count": len(articles),
        "related_historical_baseline_count": len(baseline),
        "related_purchase_cadence_count": len(cadence),
        "actual_stock_effect": ("linked_events_present_net_effect_unproven" if events
                                else "no_direct_line_events_found_indirect_effect_unproven"),
        "safe_to_reverse": False,
    }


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
    evidence_rows = conn.execute(text(_STOCK_EVIDENCE),
                                 {"owner": household_id, "limit": MAX_EVIDENCE_ROWS + 1}).mappings().all()
    if len(evidence_rows) > MAX_EVIDENCE_ROWS:
        raise ValueError("stock_evidence_limit")
    evidence = _stock_evidence(evidence_rows)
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
            **_group_stock_evidence(entries, evidence),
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
        "stock_evidence_rows_examined": len(evidence_rows),
        "duplicate_groups_with_linked_events": sum(g["linked_inventory_event_count"] > 0 for g in duplicates),
        "duplicate_groups_with_related_cadences": sum(g["related_purchase_cadence_count"] > 0 for g in duplicates),
        "safe_to_auto_merge": False,
        "writes_receipts": False,
        "writes_inventory": False,
        "limitations": [
            "Unverified sources and same-filename entries are never assumed to be the same purchase.",
            "Direct line-linked events are recorded evidence, not proof of a reversible net stock effect.",
            "Historical baselines and cadence links are article-level associations only; indirect effects require canonical replay.",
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

"""Reassess only pre-fix, historical, source-proven Jumbo receipt parser status.

Default is a read-only preview. Applying requires the same preview digest and
an explicit household. No receipt reimport, line replacement, approval action,
stock booking, article change, original import evidence edit or worker signal.
"""
from __future__ import annotations

import argparse
from copy import copy
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path

from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt
from app.integrations.retailer_receipts.source_document_evidence import read_bounded
from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
from app.services.retailer_import_quality import build_import_quality

MAX_RECEIPTS = 5000
MAX_LINES = 250

_CANDIDATES = """
SELECT rt.id, rt.raw_receipt_id, rt.store_name, rt.purchase_at, rt.purchase_at_source,
       rt.total_amount, rt.discount_total, rt.currency, rt.line_count, rt.parse_status,
       rt.approved_at, rt.reviewed_at, rt.totals_overridden, rt.workflow_state,
       rt.retailer_import_quality_json, rt.updated_at,
       rr.storage_path, rr.sha256_hash, rr.raw_status
FROM receipt_tables rt
JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
WHERE rt.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='jumbo'
  AND rt.parse_status='review_needed' AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
  AND rr.duplicate_of_raw_receipt_id IS NULL
ORDER BY rt.id LIMIT :limit
"""

_LINES = """
SELECT id,line_index,raw_label,normalized_label,quantity,unit,unit_price,line_total,
       discount_amount,barcode,external_article_code,line_role,inventory_eligible,
       matched_article_id,matched_global_product_id,is_deleted,is_validated,
       corrected_raw_label,corrected_quantity,corrected_unit,corrected_unit_price,
       corrected_line_total
FROM receipt_table_lines WHERE receipt_table_id=:receipt
ORDER BY line_index,id LIMIT :limit
"""

_CORRECTIONS = ("corrected_raw_label", "corrected_quantity", "corrected_unit",
                "corrected_unit_price", "corrected_line_total")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(",", ":")).encode()).hexdigest()


def _number(value):
    return None if value is None else Decimal(str(value))


def _facts(line, *, persisted=False):
    line = dict(line)
    role = derive_receipt_line_semantics(line)
    return (
        line.get("raw_label"), line.get("normalized_label"),
        *(_number(line.get(k)) for k in ("quantity", "unit_price", "line_total", "discount_amount")),
        line.get("unit"), line.get("barcode"),
        line.get("external_article_code" if persisted else "retailer_sku"),
        role["line_role"], role["inventory_eligible"],
    )


def proven_status_correction(row, stored, raw, *, exclusion_rules):
    """Pure evidence check, retaining original quality as the old verdict.

    Reuse the canonical normalizer and final status authority for both
    conventions; never reconstruct or replace stored lines.
    """
    try:
        if hashlib.sha256(raw).hexdigest() != row["sha256_hash"]:
            return "source_hash_mismatch"
        envelope = RetailerReceiptEnvelope.model_validate_json(raw)
        if envelope.provider != "jumbo":
            return "source_provider_mismatch"
        canonical = normalize_retailer_receipt(
            envelope, scan_id="jumbo-status-repair", document_sha256=row["sha256_hash"],
            exclusion_rules=exclusion_rules,
        )
        parsed = canonical_to_receipt_parse_result(canonical)
        diagnostics = parsed.parser_diagnostics or {}
        if (diagnostics.get("jumbo_signed_amounts_source") is not True
                or diagnostics.get("jumbo_financial_review") is not False
                or determine_final_parse_status(parsed) != "approved"):
            return "current_source_requires_review"
        quality = build_import_quality(parsed, "jumbo")
        if quality["issues"] or quality["financial_check"] != "conditional_arithmetic_match":
            return "current_source_requires_review"
        if (_number(parsed.discount_total) is None or parsed.discount_total <= 0
                or not any(line["line_type"] == "discount" for line in parsed.lines)):
            return "not_signed_discount_case"

        # Reproduce the old calculation with the exact existing legacy authority.
        # Remove only the new source-convention markers, leaving all other evidence.
        old = copy(parsed)
        old.parser_diagnostics = {k: v for k, v in diagnostics.items()
                                  if k not in {"jumbo_signed_amounts_source", "jumbo_financial_review"}}
        original = row["retailer_import_quality_json"]
        if isinstance(original, str):
            original = json.loads(original)
        legacy_quality = build_import_quality(old, "jumbo")
        if (legacy_quality["parser_status"] != "review_needed"
                or legacy_quality["financial_check"] != "not_proven"
                or set(legacy_quality["issues"]) != {"parser_review", "financial_reconciliation_not_proven"}
                or original != legacy_quality):
            return "original_failure_not_exactly_reproduced"

        if (row["parse_status"] != "review_needed" or row["workflow_state"] != "active"
                or row["approved_at"] is not None or row["reviewed_at"] is not None
                or row["totals_overridden"]):
            return "receipt_user_action_or_workflow_state"
        if (row["store_name"] != parsed.store_name or row["currency"] != parsed.currency
                or row["purchase_at_source"] in (None, "", "import_default")
                or not row["purchase_at"] or not parsed.purchase_at
                or str(row["purchase_at"])[:10] != str(parsed.purchase_at)[:10]
                or _number(row["total_amount"]) != _number(parsed.total_amount)
                or _number(row["discount_total"]) != _number(parsed.discount_total)):
            return "stored_header_differs"
        if (not stored or len(stored) != row["line_count"] or len(stored) != len(parsed.lines)
                or len(stored) > MAX_LINES
                or len({line["line_index"] for line in stored}) != len(stored)
                or any(line["is_deleted"] or line["is_validated"] or
                       any(line[k] is not None for k in _CORRECTIONS) for line in stored)):
            return "stored_lines_changed_or_reviewed"
        if any(_facts(line, persisted=True) != _facts(expected)
               for line, expected in zip(stored, parsed.lines)):
            return "stored_line_facts_differ"
        return "proven"
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
        return "source_or_stored_evidence_invalid"


def plan(conn, household_id, root, *, lock=False):
    from sqlalchemy import text
    from app.services.receipt_exclusion_register import read_receipt_exclusions
    from app.services.receipt_historical_import_policy import classify_purchase_date, read_household_cutover
    if not household_id or household_id == "0":
        raise ValueError("Selecteer expliciet een gewoon huishouden")
    if not conn.execute(text("SELECT 1 FROM household_registry WHERE id=:owner"),
                        {"owner": household_id}).scalar():
        raise ValueError("Huishouden bestaat niet")
    cutoff = read_household_cutover(conn, household_id)
    if cutoff is None:
        raise ValueError("Historische datumgrens ontbreekt")
    rules = read_receipt_exclusions(conn)
    rows = conn.execute(text(_CANDIDATES + (" FOR UPDATE OF rt,rr" if lock else "")),
                        {"owner": household_id, "limit": MAX_RECEIPTS+1}).mappings().all()
    if len(rows) > MAX_RECEIPTS:
        raise ValueError("Te veel bonnen voor veilig begrensd herstel")
    candidates = []
    for row in rows:
        row = dict(row)
        rid = str(row["id"])
        key = _digest([household_id, rid, str(row["raw_receipt_id"])])
        case = {"receipt_id": rid, "receipt_key": key, "status": "not_proven"}
        stored = []
        if classify_purchase_date(row["purchase_at"], purchase_at_source=row["purchase_at_source"],
                                  first_current_purchase_date=cutoff) != "historical":
            reason = "not_historical"
        elif conn.execute(text("""
            SELECT 1 FROM purchase_import_batches
            WHERE household_id=:owner AND source_type='receipt' AND source_reference=:reference LIMIT 1
        """), {"owner": household_id, "reference": "receipt:" + rid}).scalar():
            reason = "ordinary_purchase_batch_exists"
        else:
            stored = [dict(line) for line in conn.execute(
                text(_LINES + (" FOR UPDATE" if lock else "")),
                {"receipt": rid, "limit": MAX_LINES+1}).mappings().all()]
            try:
                raw = read_bounded(Path(str(row["storage_path"])), root)
            except (OSError, ValueError, TypeError):
                reason = "stored_source_unavailable"
            else:
                reason = proven_status_correction(row, stored, raw, exclusion_rules=rules)
        # Bind the apply to exact receipt and line evidence, including matches.
        case.update(status="proven" if reason == "proven" else "not_proven", reason=reason,
                    evidence_sha256=_digest([row, stored]))
        candidates.append(case)
    preview = {"household_id": household_id, "historical_cutover": str(cutoff),
               "candidates": candidates, "proven_count": sum(c["status"] == "proven" for c in candidates)}
    return {**preview, "preview_sha256": _digest(preview)}


def apply_plan(conn, household_id, root, expected_sha):
    from sqlalchemy import text
    # Caller owns an isolated write transaction. Lock only rows in the selected
    # household's Jumbo candidate set, and re-prove the entire preview.
    preview = plan(conn, household_id, root, lock=True)
    if preview["preview_sha256"] != expected_sha:
        raise ValueError("Herstelbewijs gewijzigd; nieuwe voorvertoning vereist")
    count = 0
    for case in preview["candidates"]:
        if case["status"] != "proven":
            continue
        changed = conn.execute(text("""
            UPDATE receipt_tables SET parse_status='approved',updated_at=CURRENT_TIMESTAMP
            WHERE id=:receipt AND household_id=:owner AND parse_status='review_needed'
              AND workflow_state='active' AND approved_at IS NULL AND reviewed_at IS NULL
              AND NOT COALESCE(totals_overridden,FALSE) AND deleted_at IS NULL
        """), {"receipt": case["receipt_id"], "owner": household_id})
        if changed.rowcount != 1:
            raise ValueError("Bon gewijzigd tijdens veilig herstel")
        count += 1
    remaining = plan(conn, household_id, root)
    if remaining["proven_count"] != 0:
        raise ValueError("Herstel niet idempotent; transactie afgebroken")
    return {"repaired_count": count, "repaired_receipt_keys": [
        case["receipt_key"] for case in preview["candidates"] if case["status"] == "proven"
    ], "remaining_review": remaining, "applied_preview_sha256": expected_sha}


def configured_receipt_storage_root() -> Path:
    """Match the regular intake/queue storage for persisted raw_receipts.

    RETAILER_RECEIPT_STORAGE_ROOT is a distinct retailer-data storage volume,
    not the receipt_storage_root passed to ingest_receipt by app.main. Do not
    search either volume, match filenames, or widen the allowed path boundary.
    """
    return Path(os.getenv("RECEIPT_STORAGE_ROOT", "/app/data/receipts/raw"))


def main():
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    from app.maintenance.clean_household_import_quality import database_context_evidence, quality_read_connection
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--household-id", required=True)
    parser.add_argument("--expected-database-key", required=True)
    parser.add_argument("--apply-preview-sha256")
    args = parser.parse_args()
    owner = args.household_id.strip()
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise ValueError("PostgreSQL vereist")
    root = configured_receipt_storage_root()
    if args.apply_preview_sha256:
        # Official operator maintenance pattern, with current logical runtime
        # identity checked in the same serializable transaction.
        with engine.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            context = database_context_evidence(conn)
            if context["logical_database_key"] != args.expected_database_key:
                raise ValueError("Logische database is gewijzigd")
            result = apply_plan(conn, owner, root, args.apply_preview_sha256)
    else:
        with quality_read_connection(engine) as conn:
            context = database_context_evidence(conn)
            if context["logical_database_key"] != args.expected_database_key:
                raise ValueError("Logische database is gewijzigd")
            result = plan(conn, owner, root)
    print(json.dumps({**result, "database_context": context,
                      "writes_database": bool(args.apply_preview_sha256),
                      "writes_source_files": False, "writes_inventory": False,
                      "changes_explicit_approval": False}, default=str, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

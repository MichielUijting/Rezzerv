"""Persist only allowlisted AH import failure categories, per active owner."""
from __future__ import annotations

import json
import logging
from sqlalchemy import text

LOGGER = logging.getLogger(__name__)

_ALLOWED = frozenset({
    "detail_request_failed", "missing_article_lines", "missing_total_amount",
    "receipt_not_recognized", "inactive_source", "other_validation_failure",
    "other_import_failure", "sync_unavailable", "sync_failed",
})
_PDF_CODES = frozenset({"pdf_stored", "pdf_unavailable", "pdf_storage_failed"})


def _identity(household_id, user_id):
    house = str(household_id or "").strip()
    if not house:
        raise ValueError("Huishouden ontbreekt")
    return {"household_id": house, "user_id": str(user_id) if user_id is not None else "__household__"}


def _reasons(result, failure):
    codes = {}
    if failure:
        code = failure if failure in _ALLOWED else "sync_failed"
        codes[code] = 1
    errors = result.get("errors", []) if isinstance(result, dict) else []
    for item in errors if isinstance(errors, list) else ():
        code = item.get("reason_code") if isinstance(item, dict) else None
        code = code if isinstance(code, str) and code in _ALLOWED else "other_import_failure"
        codes[code] = codes.get(code, 0) + 1
    receipts = result.get("receipts", []) if isinstance(result, dict) else []
    for item in receipts if isinstance(receipts, list) else ():
        ingest = item.get("ingest") if isinstance(item, dict) else None
        status = ingest.get("source_pdf_status") if isinstance(ingest, dict) else None
        code = "pdf_" + status if isinstance(status, str) else None
        if code in _PDF_CODES:
            codes[code] = codes.get(code, 0) + 1
    return [{"code": code, "count": count} for code, count in sorted(codes.items())]


def save_ah_outcome(engine, household_id, user_id=None, *, result=None, failure=None):
    if result is None and not failure:
        raise ValueError("Importresultaat ontbreekt")
    values = result if isinstance(result, dict) else {}
    counts = {}
    for key in ("receipts_new", "receipts_processed", "receipts_failed"):
        value = values.get(key)
        counts[key] = value if type(value) is int and value >= 0 else None
    status = "failed" if failure else ("partial" if counts["receipts_failed"] else "completed")
    params = {**_identity(household_id, user_id), **counts, "status": status,
              "reasons_json": json.dumps(_reasons(values, failure), separators=(",", ":"))}
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO retailer_ah_import_outcomes
              (household_id,user_id,checked_at,status,receipts_new,receipts_processed,receipts_failed,reasons_json)
            VALUES (:household_id,:user_id,CURRENT_TIMESTAMP,:status,:receipts_new,:receipts_processed,:receipts_failed,:reasons_json)
            ON CONFLICT (household_id,user_id) DO UPDATE SET
              checked_at=CURRENT_TIMESTAMP,status=EXCLUDED.status,
              receipts_new=EXCLUDED.receipts_new,receipts_processed=EXCLUDED.receipts_processed,
              receipts_failed=EXCLUDED.receipts_failed,reasons_json=EXCLUDED.reasons_json
            WHERE NOT (
                EXCLUDED.status = 'completed'
                AND COALESCE(EXCLUDED.receipts_new, -1) = 0
                AND COALESCE(EXCLUDED.receipts_processed, -1) = 0
                AND COALESCE(EXCLUDED.receipts_failed, -1) = 0
            )
        """), params)


def try_save_ah_outcome(engine, household_id, user_id=None, *, result=None, failure=None):
    """Optional diagnostics must never turn a committed import into a retry.

    The caller remains inside its existing writer admission. The diagnostic
    transaction is independent of receipt ingestion and owns no receipt data.
    Do not log account identifiers, provider payloads or exception text.
    """
    try:
        save_ah_outcome(engine, household_id, user_id, result=result, failure=failure)
    except Exception:
        LOGGER.warning("AH import outcome could not be persisted")
        return False
    return True


def read_ah_outcome(conn, household_id, user_id=None):
    row = conn.execute(text("""
        SELECT checked_at,status,receipts_new,receipts_processed,receipts_failed,reasons_json
        FROM retailer_ah_import_outcomes
        WHERE household_id=:household_id AND user_id=:user_id
    """), _identity(household_id, user_id)).mappings().first()
    if row is None:
        return None
    try:
        stored = json.loads(row["reasons_json"])
    except (ValueError, TypeError):
        stored = []
    reasons = []
    pdf_counts = {}
    for item in stored if isinstance(stored, list) else ():
        if not isinstance(item, dict) or type(item.get("count")) is not int:
            continue
        if not 0 < item["count"] <= 1000000:
            continue
        code = item.get("code")
        if isinstance(code, str) and code in _PDF_CODES:
            pdf_counts[code.removeprefix("pdf_")] = item["count"]
            continue
        reasons.append({"code": code if isinstance(code, str) and code in _ALLOWED else "other_import_failure",
                        "count": item["count"]})
    when = row.get("checked_at")
    return {
        "checked_at": when.isoformat() if when is not None else None,
        "status": row["status"] if row["status"] in {"completed", "partial", "failed"} else "failed",
        "receipts_new": row.get("receipts_new"),
        "receipts_processed": row.get("receipts_processed"),
        "receipts_failed": row.get("receipts_failed"),
        "reasons": reasons,
        # No counts from older versions means not measured, not zero.
        "source_pdf": ({key: pdf_counts.get(key, 0)
                        for key in ("stored", "unavailable", "storage_failed")}
                       if pdf_counts else None),
    }

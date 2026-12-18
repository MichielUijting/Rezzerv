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
    "ah_member_identity_conflict", "ah_receipt_identity_conflict",
    "ah_existing_identity_review",
    "ah_pdf_unavailable", "ah_pdf_storage_failed", "ah_pdf_total_conflict",
    "ah_pdf_source_conflict", "ah_pdf_unverifiable",
})
# Supplemental evidence overlaps the primary failure counts; never count it as
# a second failed receipt or persist a raw provider payload.
_PDF_TOTAL_EVIDENCE_CODES = frozenset({
    "ah_pdf_api_total_missing", "ah_pdf_api_totals_conflict",
    "ah_pdf_detail_total_missing", "ah_pdf_original_total_unproven",
})
_PDF_VERIFICATION_EVIDENCE_CODES = frozenset({
    "ah_pdf_fallback_text_layer_missing",
    "ah_pdf_fallback_no_usable_lines",
    "ah_pdf_fallback_parser_blocking",
    "ah_pdf_fallback_line_limit",
    "ah_pdf_fallback_unclassified_line",
    "ah_pdf_fallback_unsupported_line_type",
    "ah_pdf_fallback_incomplete_line",
    "ah_pdf_fallback_invalid_physical_values",
    "ah_pdf_fallback_no_physical_lines",
})
_SOURCE_DIAGNOSTIC_CODES = _PDF_TOTAL_EVIDENCE_CODES | _PDF_VERIFICATION_EVIDENCE_CODES | frozenset({
    "basic_query_has_products", "basic_query_no_products", "basic_query_unavailable",
    "basic_query_identity_conflict", "missing_products_pdf_available", "missing_products_pdf_unavailable",
    "ah_pdf_fallback_review_required",
})
_PDF_RETRIEVAL_CODES = frozenset({
    "retrieved", "query_failed", "query_graphql_rejected", "query_shape_unverified",
    "document_unavailable", "document_url_missing", "url_rejected",
    "download_http_rejected", "download_media_rejected", "download_size_rejected",
    "download_content_rejected", "download_failed",
    # Retain historical URL/download codes for existing stored outcomes.
    "document_base64_missing", "document_size_rejected", "document_content_rejected",
    "query_http_bad_request", "query_http_auth_rejected", "query_http_rate_limited",
    "query_http_server_error", "query_http_rejected",
})
_SYNC_PREIMPORT_CODES = frozenset({
    "sync_session_missing", "sync_session_read_failed",
    "sync_list_auth_rejected", "sync_list_rate_limited",
    "sync_list_server_error", "sync_list_http_rejected",
    "sync_list_timeout", "sync_list_transport_failed",
    "sync_list_response_unverified", "sync_list_unclassified",
})
_SOURCE_DIAGNOSTIC_CODES = _SOURCE_DIAGNOSTIC_CODES | _SYNC_PREIMPORT_CODES | frozenset(
    "pdf_retrieval_" + code for code in _PDF_RETRIEVAL_CODES
)
_PDF_CODES = frozenset({"pdf_stored", "pdf_unavailable", "pdf_storage_failed"})
_BACKFILL_CODES = frozenset("backfill_" + code for code in _PDF_CODES)
_BACKFILL_RETRIEVAL_CODES = frozenset("backfill_pdf_retrieval_" + code for code in _PDF_RETRIEVAL_CODES)
_SCAN_FIELDS = ("receipts_found", "receipts_skipped_known", "receipts_skipped_household_known")
_SCAN_CODES = frozenset("scan_" + key for key in _SCAN_FIELDS)


def _identity(household_id, user_id):
    house = str(household_id or "").strip()
    if not house:
        raise ValueError("Huishouden ontbreekt")
    return {"household_id": house, "user_id": str(user_id) if user_id is not None else "__household__"}


def _reasons(result, failure, *, sync_diagnostic=None):
    codes = {}
    if isinstance(result, dict):
        for key in _SCAN_FIELDS:
            value = result.get(key)
            if type(value) is int and 0 <= value <= 1000000:
                codes["scan_" + key] = value
    if failure:
        code = failure if failure in _ALLOWED else "sync_failed"
        codes[code] = 1
        if code == "sync_unavailable" and isinstance(sync_diagnostic, str) and sync_diagnostic in _SYNC_PREIMPORT_CODES:
            codes[sync_diagnostic] = 1
    errors = result.get("errors", []) if isinstance(result, dict) else []
    for item in errors if isinstance(errors, list) else ():
        code = item.get("reason_code") if isinstance(item, dict) else None
        code = code if isinstance(code, str) and code in _ALLOWED else "other_import_failure"
        codes[code] = codes.get(code, 0) + 1
        evidence = item.get("pdf_total_evidence") if isinstance(item, dict) else None
        if code == "ah_pdf_total_conflict" and isinstance(evidence, str) and evidence in _PDF_TOTAL_EVIDENCE_CODES:
            codes[evidence] = codes.get(evidence, 0) + 1
        verification = item.get("pdf_verification_evidence") if isinstance(item, dict) else None
        if code == "ah_pdf_unverifiable" and isinstance(verification, str) and verification in _PDF_VERIFICATION_EVIDENCE_CODES:
            codes[verification] = codes.get(verification, 0) + 1
        diagnostic = item.get("structure_diagnostic") if isinstance(item, dict) else None
        if code in {
            "missing_article_lines", "ah_pdf_unavailable", "ah_pdf_storage_failed",
            "ah_pdf_total_conflict", "ah_pdf_source_conflict", "ah_pdf_unverifiable",
        } and isinstance(diagnostic, dict):
            probe = diagnostic.get("basic_query_status")
            probe_code = {"basic_query_has_products": "basic_query_has_products",
                          "basic_query_no_products": "basic_query_no_products",
                          "unavailable": "basic_query_unavailable",
                          "identity_conflict": "basic_query_identity_conflict"}.get(probe) if isinstance(probe, str) else None
            if probe_code:
                codes[probe_code] = codes.get(probe_code, 0) + 1
            available = diagnostic.get("original_pdf_available")
            if type(available) is bool:
                pdf_code = "missing_products_pdf_available" if available else "missing_products_pdf_unavailable"
                codes[pdf_code] = codes.get(pdf_code, 0) + 1
    receipts = result.get("receipts", []) if isinstance(result, dict) else []
    for item in receipts if isinstance(receipts, list) else ():
        ingest = item.get("ingest") if isinstance(item, dict) else None
        status = ingest.get("source_pdf_status") if isinstance(ingest, dict) else None
        code = "pdf_" + status if isinstance(status, str) else None
        if code in _PDF_CODES:
            codes[code] = codes.get(code, 0) + 1
        if isinstance(ingest, dict) and ingest.get("ah_pdf_fallback_review") is True:
            code = "ah_pdf_fallback_review_required"
            codes[code] = codes.get(code, 0) + 1
    # Count transport observations independently of whether ingestion succeeded.
    for collection in (errors, receipts):
        for item in collection if isinstance(collection, list) else ():
            observation = item.get("pdf_retrieval_observation") if isinstance(item, dict) else None
            if isinstance(observation, str) and observation in _PDF_RETRIEVAL_CODES:
                code = "pdf_retrieval_" + observation
                codes[code] = codes.get(code, 0) + 1
    backfill = result.get("source_pdf_backfill") if isinstance(result, dict) else None
    if isinstance(backfill, dict):
        for status in ("stored", "unavailable", "storage_failed"):
            count = backfill.get(status)
            if type(count) is int and 0 < count <= 20:
                codes["backfill_pdf_" + status] = count
    observations = result.get("source_pdf_backfill_observations") if isinstance(result, dict) else None
    if isinstance(observations, dict):
        for observation, count in observations.items():
            if (isinstance(observation, str) and observation in _PDF_RETRIEVAL_CODES
                    and type(count) is int and 0 < count <= 20):
                codes["backfill_pdf_retrieval_" + observation] = count
    return [{"code": code, "count": count} for code, count in sorted(codes.items())]


def _verified_empty_scan(values, counts):
    """Only a completed, fully accounted scan may replace a pre-import failure."""
    found, known, household_known = (values.get(key) for key in _SCAN_FIELDS)
    return (
        all(value == 0 for value in counts.values())
        and all(type(value) is int and 0 <= value <= 1000000
                for value in (found, known, household_known))
        and found == known and household_known <= known
        and values.get("errors") == [] and values.get("receipts") == []
    )


def save_ah_outcome(engine, household_id, user_id=None, *, result=None, failure=None, sync_diagnostic=None):
    if result is None and not failure:
        raise ValueError("Importresultaat ontbreekt")
    values = result if isinstance(result, dict) else {}
    counts = {}
    for key in ("receipts_new", "receipts_processed", "receipts_failed"):
        value = values.get(key)
        counts[key] = value if type(value) is int and value >= 0 else None
    status = "failed" if failure else ("partial" if counts["receipts_failed"] else "completed")
    reasons = _reasons(values, failure, sync_diagnostic=sync_diagnostic)
    backfill_only = not failure and all(value == 0 for value in counts.values())
    backfill = [item for item in reasons if item["code"] in _BACKFILL_CODES | _BACKFILL_RETRIEVAL_CODES]
    params = {**_identity(household_id, user_id), **counts, "status": status,
              "reasons_json": json.dumps(reasons, separators=(",", ":")),
              "backfill_only": backfill_only,
              "has_backfill": bool(backfill),
              "backfill_json": json.dumps(backfill, separators=(",", ":"))}
    with engine.begin() as conn:
        if user_id is not None:
            # Serialize against account deletion, which locks this same user
            # row before deleting personal state. A late worker cannot recreate
            # a diagnostic for an account that has already been removed.
            owner = conn.execute(text("""
                SELECT id FROM app_users WHERE id=:user_id FOR UPDATE
            """), {"user_id": str(user_id)}).scalar_one_or_none()
            if owner is None:
                raise ValueError("Persoonlijke eigenaar bestaat niet meer")
        if backfill_only and _verified_empty_scan(values, counts):
            # A completed scan with no new import work must clear ONLY a stale
            # pre-import failure, not the last meaningful receipt/partial result.
            # The exact scoped row is checked and replaced atomically. Preserve
            # the last backfill observations if the new scan did not measure them.
            recovered = conn.execute(text("""
                UPDATE retailer_ah_import_outcomes AS old
                SET checked_at=CURRENT_TIMESTAMP, status=:status,
                    receipts_new=:receipts_new, receipts_processed=:receipts_processed,
                    receipts_failed=:receipts_failed,
                    reasons_json=CAST(CAST(:reasons_json AS jsonb) ||
                        CASE WHEN :has_backfill THEN CAST('[]' AS jsonb)
                        ELSE COALESCE((SELECT jsonb_agg(item)
                            FROM jsonb_array_elements(CAST(old.reasons_json AS jsonb)) AS entries(item)
                            WHERE LEFT(item->>'code', 13) = 'backfill_pdf_'), CAST('[]' AS jsonb))
                        END AS text)
                WHERE old.household_id=:household_id AND old.user_id=:user_id
                  AND old.status='failed'
                  AND old.receipts_new IS NULL AND old.receipts_processed IS NULL
                  AND old.receipts_failed IS NULL
                  AND EXISTS (SELECT 1 FROM jsonb_array_elements(CAST(old.reasons_json AS jsonb)) AS entries(item)
                              WHERE item->>'code'='sync_unavailable')
                  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(CAST(old.reasons_json AS jsonb)) AS entries(item)
                                  WHERE NOT jsonb_exists(CAST(:recoverable_codes AS jsonb), COALESCE(item->>'code',''))
                                    AND LEFT(COALESCE(item->>'code',''), 13) <> 'backfill_pdf_')
            """), {**params, "recoverable_codes": json.dumps(sorted(_SYNC_PREIMPORT_CODES | {"sync_unavailable"}))})
            if recovered.rowcount == 1:
                return
        conn.execute(text("""
            INSERT INTO retailer_ah_import_outcomes
              (household_id,user_id,checked_at,status,receipts_new,receipts_processed,receipts_failed,reasons_json)
            VALUES (:household_id,:user_id,CURRENT_TIMESTAMP,:status,:receipts_new,:receipts_processed,:receipts_failed,:reasons_json)
            ON CONFLICT (household_id,user_id) DO UPDATE SET
              checked_at=CASE WHEN :backfill_only THEN retailer_ah_import_outcomes.checked_at ELSE CURRENT_TIMESTAMP END,
              status=CASE WHEN :backfill_only THEN retailer_ah_import_outcomes.status ELSE EXCLUDED.status END,
              receipts_new=CASE WHEN :backfill_only THEN retailer_ah_import_outcomes.receipts_new ELSE EXCLUDED.receipts_new END,
              receipts_processed=CASE WHEN :backfill_only THEN retailer_ah_import_outcomes.receipts_processed ELSE EXCLUDED.receipts_processed END,
              receipts_failed=CASE WHEN :backfill_only THEN retailer_ah_import_outcomes.receipts_failed ELSE EXCLUDED.receipts_failed END,
              reasons_json=CASE WHEN :backfill_only THEN CAST(
                  COALESCE((SELECT jsonb_agg(item)
                    FROM jsonb_array_elements(CAST(retailer_ah_import_outcomes.reasons_json AS jsonb)) AS entries(item)
                    WHERE LEFT(item->>'code', 13) <> 'backfill_pdf_'), CAST('[]' AS jsonb))
                  || CAST(:backfill_json AS jsonb) AS text)
                ELSE EXCLUDED.reasons_json END
            WHERE :has_backfill OR NOT (
                EXCLUDED.status = 'completed'
                AND COALESCE(EXCLUDED.receipts_new, -1) = 0
                AND COALESCE(EXCLUDED.receipts_processed, -1) = 0
                AND COALESCE(EXCLUDED.receipts_failed, -1) = 0
            )
        """), params)


def try_save_ah_outcome(engine, household_id, user_id=None, *, result=None, failure=None, sync_diagnostic=None):
    """Optional diagnostics must never turn a committed import into a retry.

    The caller remains inside its existing writer admission. The diagnostic
    transaction is independent of receipt ingestion and owns no receipt data.
    Do not log account identifiers, provider payloads or exception text.
    """
    try:
        save_ah_outcome(engine, household_id, user_id, result=result, failure=failure, sync_diagnostic=sync_diagnostic)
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
    backfill_counts = {}
    source_diagnostics = []
    scan_counts = {}
    for item in stored if isinstance(stored, list) else ():
        if not isinstance(item, dict) or type(item.get("count")) is not int:
            continue
        code = item.get("code")
        if isinstance(code,str) and code in _SCAN_CODES:
            if 0 <= item["count"] <= 1000000:
                scan_counts[code.removeprefix("scan_")] = item["count"]
            continue
        if not 0 < item["count"] <= 1000000:
            continue
        if isinstance(code, str) and code in _BACKFILL_CODES:
            backfill_counts[code.removeprefix("backfill_pdf_")] = item["count"]
            continue
        if isinstance(code, str) and code in _PDF_CODES:
            pdf_counts[code.removeprefix("pdf_")] = item["count"]
            continue
        if isinstance(code, str) and code in _SOURCE_DIAGNOSTIC_CODES | _BACKFILL_RETRIEVAL_CODES:
            source_diagnostics.append({"code": code, "count": item["count"]})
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
        "source_diagnostics": source_diagnostics,
        "scan_counts": scan_counts or None,
        # No counts from older versions means not measured, not zero.
        "source_pdf": ({key: pdf_counts.get(key, 0)
                        for key in ("stored", "unavailable", "storage_failed")}
                       if pdf_counts else None),
        "source_pdf_backfill": ({key: backfill_counts.get(key, 0)
                                for key in ("stored", "unavailable", "storage_failed")}
                               if backfill_counts else None),
    }

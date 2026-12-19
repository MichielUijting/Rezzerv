"""Albert Heijn digital receipt account synchronization service."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.engine import Engine

from app.integrations.retailer_accounts import AHReceiptClient
from app.services.ah_pdf_fallback import (
    AHPdfTotalConflict, AHPdfVerificationFailure, prepare_authenticated_ah_pdf_fallback,
)
from app.services.import_activity_service import measure_import_step, log_import_timing
from app.services.retailer_account_secure_store import (
    ah_session_status,
    delete_ah_session,
    get_ah_session,
    get_known_ah_receipt_ids,
    mark_ah_receipts_synced,
    save_ah_session,
    touch_ah_sync,
    load_ah_pdf_backfill_checkpoint,
    save_ah_pdf_backfill_checkpoint,
)
from app.services.retailer_receipt_import_service import (
    import_retailer_receipt, find_existing_ah_pdf_target, attach_existing_ah_pdf,
    find_existing_ah_receipt,
)


class AHPreImportFailure(Exception):
    """AH failed before any receipt import or persisted sync mutation began.

    The background scheduler may safely finish its maintenance admission for
    this failure only; failures after this boundary remain unresolved.
    """

    def __init__(self, message, *, diagnostic_code=None):
        super().__init__(message)
        self.diagnostic_code = diagnostic_code


def _safe_ah_list_failure_code(exc):
    # Never retain exception text, URLs, response content or account identifiers.
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in {401, 403}:
            return "sync_list_auth_rejected"
        if status == 429:
            return "sync_list_rate_limited"
        if 500 <= status <= 599:
            return "sync_list_server_error"
        return "sync_list_http_rejected"
    if isinstance(exc, httpx.TimeoutException):
        return "sync_list_timeout"
    if isinstance(exc, (httpx.RequestError, OSError)):
        return "sync_list_transport_failed"
    if isinstance(exc, ValueError):
        return "sync_list_response_unverified"
    return "sync_list_unclassified"


def connect_ah_account(
    engine: Engine,
    *,
    household_id: str,
    code_or_redirect: str,
    client: AHReceiptClient | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    owns_client = client is None
    active_client = client or AHReceiptClient()
    try:
        session = active_client.exchange_code(code_or_redirect)
        save_ah_session(engine, household_id, session, new_connection=True,
                        **({'user_id': user_id} if user_id is not None else {}))
        return ah_session_status(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))
    finally:
        if owns_client:
            active_client.close()


def disconnect_ah_account(engine: Engine, *, household_id: str, user_id: str | None = None) -> dict[str, Any]:
    delete_ah_session(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))
    return ah_session_status(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))



def count_pending_ah_receipts(
    engine: Engine,
    *,
    household_id: str,
    limit: int = 100,
    client: AHReceiptClient | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Count AH receipts that can still be imported without importing them."""
    session = get_ah_session(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))
    if session is None:
        return {
            "provider": "ah",
            "connected": False,
            "count_available": True,
            "pending_downloads": 0,
            "receipts_found": 0,
        }

    owns_client = client is None
    active_client = client or AHReceiptClient()
    try:
        session, summaries = active_client.list_receipts(session, limit=limit)
        save_ah_session(engine, household_id, session, **({'user_id': user_id} if user_id is not None else {}))
        known_ids = get_known_ah_receipt_ids(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))
        pending = [summary for summary in summaries if summary.receipt_id not in known_ids]
        return {
            "provider": "ah",
            "connected": True,
            "count_available": True,
            "pending_downloads": len(pending),
            "receipts_found": len(summaries),
        }
    finally:
        if owns_client:
            active_client.close()

def _safe_ah_import_failure_reason(exc: Exception, stage: str) -> str:
    """Public diagnostic category; never return raw provider/receipt error messages."""
    message = str(exc).lower() if isinstance(exc, ValueError) else ""
    if "actieve winkelidentiteit" in message:
        return "ah_member_identity_conflict"
    if "bonidentiteit wijkt af" in message:
        return "ah_receipt_identity_conflict"
    if any(fragment in message for fragment in (
        "vereisen identiteitscontrole", "bonidentiteit niet veilig vast te stellen",
        "geen bevestigd bonrecord",
    )):
        return "ah_existing_identity_review"
    if stage != "import":
        return "detail_request_failed"
    if not isinstance(exc, ValueError):
        return "other_import_failure"
    if "ah-pdf" in message:
        # Distinguish source availability, identity, financial and parser
        # failures without persisting provider payloads or private error text.
        if "ontbreekt" in message:
            return "ah_pdf_unavailable"
        if "niet duurzaam worden opgeslagen" in message:
            return "ah_pdf_storage_failed"
        if "bontotaal" in message:
            return "ah_pdf_total_conflict"
        if any(term in message for term in ("identiteit", "aankoopdatum", "winkelidentiteit", "conflicterende bronregels")):
            return "ah_pdf_source_conflict"
        return "ah_pdf_unverifiable"
    if "geen artikelregels" in message:
        return "missing_article_lines"
    if "geen bruikbaar totaalbedrag" in message:
        return "missing_total_amount"
    if "niet als bruikbare kassabon herkend" in message:
        return "receipt_not_recognized"
    if "bron is niet actief" in message:
        return "inactive_source"
    return "other_validation_failure"


# A fully enumerated scan can be partly successful for strictly receipt-local
# source/financial errors. Identity, authentication, transport, ambiguous
# duplicate or unexpected errors must still fail closed.
_PARTIAL_AH_RECEIPT_ERRORS = frozenset({
    "missing_article_lines", "missing_total_amount", "receipt_not_recognized",
    "ah_pdf_unavailable", "ah_pdf_storage_failed", "ah_pdf_total_conflict",
    "ah_pdf_unverifiable",
})


def _initial_ah_history_proof(summaries, pending, completed_ids, errors):
    pending_ids = {row.receipt_id for row in pending}
    failed_ids = {row["external_receipt_id"] for row in errors}
    if (len(failed_ids) != len(errors) or completed_ids & failed_ids
            or completed_ids | failed_ids != pending_ids):
        return None
    if not errors:
        return {"status": "success"}
    if (len(summaries) <= len(errors)
            or any(row["reason_code"] not in _PARTIAL_AH_RECEIPT_ERRORS for row in errors)):
        return None
    return {"status": "partial", "found": len(summaries), "failed": len(errors)}


AH_INITIAL_HISTORY_MAX_RECEIPTS = 5000
AH_INITIAL_HISTORY_PAGE_SIZE = 100


def _list_complete_ah_history(client, session, *, on_page=None, progress_callback=None):
    """Read every AH receipt page before declaring personal onboarding complete.

    Never turn a truncated or unstable provider response into a success proof.
    The extra terminal empty page establishes completeness on exact multiples.
    """
    summaries = []
    seen_ids = set()
    for offset in range(0, AH_INITIAL_HISTORY_MAX_RECEIPTS + 1, AH_INITIAL_HISTORY_PAGE_SIZE):
        session, page = client.list_receipts(
            session, limit=AH_INITIAL_HISTORY_PAGE_SIZE, offset=offset,
        )
        # Persist rotating OAuth refresh tokens between pages, not only after
        # the last page. A temporary later-page error must remain retryable.
        if on_page is not None:
            on_page(session)
        if len(page) > AH_INITIAL_HISTORY_PAGE_SIZE or (offset == AH_INITIAL_HISTORY_MAX_RECEIPTS and page):
            raise ValueError("AH-historie is groter dan de veilige importgrens; de onboarding is niet afgerond")
        for item in page:
            if item.receipt_id in seen_ids:
                raise ValueError("AH-bonnenpagina's overlappen; historie niet als volledig gemarkeerd")
            seen_ids.add(item.receipt_id)
        summaries.extend(page)
        if progress_callback is not None:
            progress_callback("listing", len(summaries))
        if len(page) < AH_INITIAL_HISTORY_PAGE_SIZE:
            return session, summaries
    raise ValueError("AH-historie kon niet volledig worden gelezen")


_PDF_BACKFILL_LIMIT = 20
_PDF_STATUSES = frozenset({"stored", "unavailable", "storage_failed"})
_LOGGER = logging.getLogger(__name__)


def _decode_pdf_backfill_state(raw: str) -> dict:
    if len(raw) > 1_000_000:
        raise ValueError("AH PDF-herstelstatus te groot")
    state = json.loads(raw)
    if state == {}:
        return {"offset": 0, "attempts": []}
    if not isinstance(state, dict) or set(state) != {"offset", "attempts"}:
        raise ValueError("AH PDF-herstelstatus ongeldig")
    offset, attempts = state["offset"], state["attempts"]
    if (type(offset) is not int or not 0 <= offset < AH_INITIAL_HISTORY_MAX_RECEIPTS
            or offset % AH_INITIAL_HISTORY_PAGE_SIZE
            or not isinstance(attempts, list) or len(attempts) > AH_INITIAL_HISTORY_MAX_RECEIPTS):
        raise ValueError("AH PDF-herstelstatus ongeldig")
    seen = set()
    for entry in attempts:
        if not isinstance(entry, dict) or set(entry) != {"key", "status"}:
            raise ValueError("AH PDF-herstelstatus ongeldig")
        key, status = entry["key"], entry["status"]
        if (not isinstance(key, str) or len(key) != 64
                or any(c not in "0123456789abcdef" for c in key) or key in seen
                or not isinstance(status, str) or status not in _PDF_STATUSES):
            raise ValueError("AH PDF-herstelstatus ongeldig")
        seen.add(key)
    return state


def _pdf_backfill_key(external_id: str) -> str:
    return hashlib.sha256(external_id.encode("utf-8")).hexdigest()


def _run_ah_pdf_backfill(engine, root, *, household_id, user_id, client, session,
                         summaries, known_ids, full_history, recent_limit,
                         retrieval_observations=None):
    counts = {"stored": 0, "unavailable": 0, "storage_failed": 0}
    candidates = [item for item in summaries if item.receipt_id in known_ids] if full_history else []
    if full_history and not candidates:
        return counts, False
    scope = {"user_id": user_id} if user_id is not None else {}
    try:
        previous, ciphertext = load_ah_pdf_backfill_checkpoint(engine, household_id, session, **scope)
        state = _decode_pdf_backfill_state(previous)

        def persist():
            nonlocal previous
            next_json = json.dumps(state, separators=(",", ":"), sort_keys=True)
            if next_json != previous:
                save_ah_pdf_backfill_checkpoint(engine, household_id, previous_json=previous,
                                                next_json=next_json, ciphertext=ciphertext, **scope)
                previous = next_json

        if not full_history:
            # One bounded historical page in addition to the normal recent sync.
            # Never import old receipts or infer onboarding completion here.
            offset = state["offset"]
            if offset == 0 and recent_limit == AH_INITIAL_HISTORY_PAGE_SIZE:
                candidates = list(summaries)
            else:
                session, candidates = client.list_receipts(
                    session, limit=AH_INITIAL_HISTORY_PAGE_SIZE, offset=offset,
                )
                save_ah_session(engine, household_id, session, **scope)
                current, ciphertext = load_ah_pdf_backfill_checkpoint(engine, household_id, session, **scope)
                if current != previous:
                    raise ValueError("AH PDF-herstelstatus tussentijds gewijzigd")
            if (len(candidates) > AH_INITIAL_HISTORY_PAGE_SIZE
                    or len({item.receipt_id for item in candidates}) != len(candidates)):
                raise ValueError("AH PDF-historiepagina niet betrouwbaar")
        positions = {item["key"]: i for i, item in enumerate(state["attempts"])}
        ordered = sorted(candidates, key=lambda item: (
            positions.get(_pdf_backfill_key(item.receipt_id), -1), item.receipt_id,
        ))
        for summary in ordered:
            if sum(counts.values()) >= _PDF_BACKFILL_LIMIT:
                break
            try:
                target = find_existing_ah_pdf_target(
                    engine, root, household_id=household_id, external_receipt_id=summary.receipt_id,
                )
                if target is None:
                    # Present, ambiguous or absent local identity: no download.
                    continue
                observe = getattr(client, "get_original_receipt_pdf_observation", None)
                if callable(observe):
                    document, observation = observe(session, summary.receipt_id)
                    if retrieval_observations is not None and isinstance(observation, str):
                        retrieval_observations[observation] = retrieval_observations.get(observation, 0) + 1
                else:
                    # Compatibility for older/injected clients: no invented transport reason.
                    document = client.get_original_receipt_pdf(session, summary.receipt_id)
            except Exception:
                status = "storage_failed"
            else:
                # A changed credential or lost membership blocks attachment.
                if load_ah_pdf_backfill_checkpoint(engine, household_id, session, **scope) != (previous, ciphertext):
                    raise ValueError("AH PDF-herstelkoppeling tussentijds gewijzigd")
                try:
                    status = attach_existing_ah_pdf(
                        engine, root, household_id=household_id,
                        external_receipt_id=summary.receipt_id, pdf_data_url=document,
                    )
                except Exception:
                    status = "storage_failed"
            if not isinstance(status, str) or status not in _PDF_STATUSES:
                status = "storage_failed"
            counts[status] += 1
            key = _pdf_backfill_key(summary.receipt_id)
            state["attempts"] = ([entry for entry in state["attempts"] if entry["key"] != key]
                                 + [{"key": key, "status": status}])[-AH_INITIAL_HISTORY_MAX_RECEIPTS:]
            # Durable least-recently-attempted ordering survives process restart.
            persist()
        if not full_history:
            next_offset = state["offset"] + AH_INITIAL_HISTORY_PAGE_SIZE
            state["offset"] = (next_offset if len(candidates) == AH_INITIAL_HISTORY_PAGE_SIZE
                               and next_offset < AH_INITIAL_HISTORY_MAX_RECEIPTS else 0)
            persist()
    except Exception:
        # Optional recovery must not turn a committed import into a failed one.
        # Never log account identifiers, provider errors or credential content.
        _LOGGER.warning("AH original PDF recovery deferred")
        return counts, True
    return counts, False


def sync_ah_receipts(
    engine: Engine,
    receipt_storage_root: Path,
    *,
    household_id: str,
    limit: int = 100,
    client: AHReceiptClient | None = None,
    user_id: str | None = None,
    classify_preimport_failures: bool = False,
    full_history: bool = False,
    repair_history_pdf: bool = False,
    progress_callback=None,
) -> dict[str, Any]:
    try:
        session = get_ah_session(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))
    except Exception as exc:
        if classify_preimport_failures:
            raise AHPreImportFailure("AH-synchronisatie gestopt voor de importfase",
                                     diagnostic_code="sync_session_read_failed") from exc
        raise
    if session is None:
        if classify_preimport_failures:
            raise AHPreImportFailure("AH-account is niet gekoppeld",
                                     diagnostic_code="sync_session_missing")
        raise ValueError("Albert Heijn-account is niet gekoppeld")

    owns_client = client is None
    active_client = client or AHReceiptClient()
    timings = {}
    try:
        if progress_callback is not None:
            progress_callback("listing", 0)
        try:
            if full_history:
                session, summaries = _list_complete_ah_history(
                    active_client, session,
                    on_page=lambda active: save_ah_session(
                        engine, household_id, active,
                        **({'user_id': user_id} if user_id is not None else {}),
                    ),
                    **({"progress_callback": progress_callback} if progress_callback is not None else {}),
                )
            else:
                session, summaries = active_client.list_receipts(session, limit=limit)
        except Exception as exc:
            if classify_preimport_failures:
                raise AHPreImportFailure("AH-bonnenlijst niet beschikbaar; geen import begonnen",
                                         diagnostic_code=_safe_ah_list_failure_code(exc)) from exc
            raise
        save_ah_session(engine, household_id, session, **({'user_id': user_id} if user_id is not None else {}))

        known_ids = get_known_ah_receipt_ids(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))
        pending = [summary for summary in summaries if summary.receipt_id not in known_ids]

        imported: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        completed_ids: set[str] = set()
        household_known_ids: set[str] = set()

        known_count = len(summaries) - len(pending)
        if progress_callback is not None:
            progress_callback("receipts", known_count, len(summaries))
        for checked, summary in enumerate(pending, start=1):
            stage = "import"
            envelope = None
            try:
                # The authenticated personal list is the sole source of IDs.
                # A household receipt may already exist even when this owner's
                # checkpoint is empty. Reuse the exact same identity authority
                # as ingestion; ambiguous evidence remains a retryable failure.
                try:
                    existing = find_existing_ah_receipt(
                        engine, receipt_storage_root, household_id=household_id,
                        external_receipt_id=summary.receipt_id,
                    )
                except ValueError:
                    # An earlier PDF import can have committed its source JSON
                    # just before an interrupted companion-PDF write. Repair
                    # only an exact intact source from this authenticated list,
                    # never a damaged or ambiguous receipt.
                    target = find_existing_ah_pdf_target(
                        engine, receipt_storage_root, household_id=household_id,
                        external_receipt_id=summary.receipt_id,
                    )
                    if target is None:
                        raise
                    with measure_import_step(timings, "details"):
                        document = active_client.get_original_receipt_pdf(session, summary.receipt_id)
                    if attach_existing_ah_pdf(
                        engine, receipt_storage_root, household_id=household_id,
                        external_receipt_id=summary.receipt_id, pdf_data_url=document,
                    ) != "stored":
                        raise
                    existing = find_existing_ah_receipt(
                        engine, receipt_storage_root, household_id=household_id,
                        external_receipt_id=summary.receipt_id,
                    )
                if existing is not None:
                    household_known_ids.add(summary.receipt_id)
                    completed_ids.add(summary.receipt_id)
                    continue
                stage = "details"
                with measure_import_step(timings, "details"):
                    session, envelope = active_client.get_receipt_envelope(session, summary)
                save_ah_session(engine, household_id, session, **({'user_id': user_id} if user_id is not None else {}))
                stage = "import"
                pdf_observation = envelope.receipt.get("_ah_pdf_retrieval_observation")
                needs_pdf = not (
                    isinstance(envelope.receipt.get("products"), list)
                    and any(isinstance(item, dict) for item in envelope.receipt["products"])
                )
                with measure_import_step(timings, "ingestion"):
                    if needs_pdf:
                        envelope = prepare_authenticated_ah_pdf_fallback(envelope, summary)
                    result = import_retailer_receipt(
                        engine,
                        receipt_storage_root,
                        household_id=household_id,
                        envelope=envelope,
                        **({"trusted_ah_pdf_fallback": True} if needs_pdf else {}),
                    )
                completed_ids.add(envelope.external_receipt_id)
                if result.get("duplicate_reason") == "exact_ah_external_identity":
                    household_known_ids.add(summary.receipt_id)
                    continue
                imported.append(
                    {
                        "external_receipt_id": envelope.external_receipt_id,
                        "date_time": summary.date_time,
                        "total_amount": summary.total_amount,
                        "ingest": result,
                        "pdf_retrieval_observation": pdf_observation,
                    }
                )
            except Exception as exc:
                errors.append(
                    {
                        "external_receipt_id": summary.receipt_id,
                        "date_time": summary.date_time,
                        "transaction_type": None,  # AH does not supply a verified type in the current contract.
                        "error": str(exc),
                        "stage": stage,
                        "pdf_retrieval_observation": (
                            envelope.receipt.get("_ah_pdf_retrieval_observation")
                            if envelope is not None else None
                        ),
                        "error_type": type(exc).__name__,
                        "reason_code": _safe_ah_import_failure_reason(exc, stage),
                        "pdf_total_evidence": exc.evidence_code if isinstance(exc, AHPdfTotalConflict) else None,
                        "pdf_verification_evidence": (
                            exc.evidence_code if isinstance(exc, AHPdfVerificationFailure) else None
                        ),
                        "structure_diagnostic": (
                            envelope.receipt.get("_ah_structure_diagnostic")
                            if stage == "import"
                            and envelope is not None
                            and _safe_ah_import_failure_reason(exc, stage) in {
                                "missing_article_lines", "ah_pdf_unavailable", "ah_pdf_storage_failed",
                                "ah_pdf_total_conflict", "ah_pdf_source_conflict", "ah_pdf_unverifiable",
                            }
                            else None
                        ),
                    }
                )

            finally:
                if progress_callback is not None:
                    progress_callback("receipts", known_count + checked, len(summaries))

        # Original-document recovery only; no reparse, stock or approval writes.
        pdf_backfill = {"stored": 0, "unavailable": 0, "storage_failed": 0}
        pdf_backfill_deferred = False
        pdf_backfill_observations = {}
        if full_history or repair_history_pdf:
            if progress_callback is not None:
                progress_callback("documents")
            pdf_backfill, pdf_backfill_deferred = _run_ah_pdf_backfill(
                engine, receipt_storage_root, household_id=household_id, user_id=user_id,
                client=active_client, session=session, summaries=summaries,
                known_ids=known_ids | household_known_ids, full_history=full_history,
                recent_limit=limit, retrieval_observations=pdf_backfill_observations,
            )

        if progress_callback is not None:
            progress_callback("finalizing")
        if completed_ids:
            mark_ah_receipts_synced(engine, household_id, completed_ids, **({'user_id': user_id} if user_id is not None else {}))
        else:
            touch_ah_sync(engine, household_id, **({"user_id": user_id} if user_id is not None else {}))

        if user_id is not None and full_history:
            proof = _initial_ah_history_proof(summaries, pending, completed_ids, errors)
            if proof is not None:
                from app.services.store_onboarding_progress_service import confirm_personal_ah_sync
                with engine.begin() as conn:
                    if proof["status"] == "success":
                        confirm_personal_ah_sync(conn, household_id, user_id)
                    else:
                        confirm_personal_ah_sync(
                            conn, household_id, user_id,
                            partial_counts=(proof["found"], proof["failed"]),
                        )
                from app.services.article_recognition_background_worker import signal_receipt_committed
                signal_receipt_committed()

        return {
            "provider": "ah",
            "receipts_found": len(summaries),
            "receipts_new": len(pending) - len(household_known_ids),
            "receipts_skipped_known": len(summaries) - len(pending) + len(household_known_ids),
            "receipts_skipped_household_known": len(household_known_ids),
            "receipts_processed": len(imported),
            "receipts_failed": len(errors),
            "receipts": imported,
            "source_pdf_backfill": pdf_backfill,
            "source_pdf_backfill_deferred": pdf_backfill_deferred,
            "source_pdf_backfill_observations": pdf_backfill_observations,
            "errors": errors,
            "persistence": "encrypted_database",
            "last_sync_at": ah_session_status(engine, household_id, **({"user_id": user_id} if user_id is not None else {})).get("last_sync_at"),
        }
    finally:
        for phase, (seconds, count) in timings.items():
            log_import_timing("ah", phase, seconds, count, "observed")
        if owns_client:
            active_client.close()

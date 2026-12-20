"""
Technical Design Reference:
- TD Section: TD-05 Datastore en services
- Module Role: Household-scoped digital retailer receipt source and ingest service
- Runtime Type: production
- Used By: retailer receipt API routes
- Depends On: receipt_service.ingest_receipt
- Reads Data: yes
- Writes Data: yes
- Status Authority: no
- Refactor Status: keep
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import tempfile
from pathlib import Path
from contextlib import contextmanager, nullcontext
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.integrations.retailer_receipts import (
    RETAILER_RECEIPT_MIME,
    RetailerReceiptEnvelope,
)
from app.services.receipt_service import ingest_receipt, reparse_receipt
from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import
from app.integrations.retailer_receipts.source_document_evidence import (
    expected_pdf_capture, late_pdf_capture_bytes, late_pdf_capture_path,
    observe_original_pdf, original_pdf_path, read_bounded,
)

_PROVIDER_LABELS = {
    "ah": "Albert Heijn digitaal",
    "jumbo": "Jumbo digitaal",
    "lidl": "Lidl Plus digitaal",
    "picnic": "Picnic digitaal",
}


def ensure_retailer_receipt_source(
    engine: Engine,
    *,
    household_id: str,
    provider: str,
) -> dict[str, Any]:
    source_id = f"{household_id}-retailer-{provider}"
    label = _PROVIDER_LABELS[provider]
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO receipt_sources (
                    id, household_id, type, label, source_path, is_active
                ) VALUES (
                    :id, :household_id, 'retailer_api', :label, :source_path, TRUE
                )
                ON CONFLICT (id) DO UPDATE SET
                    household_id = EXCLUDED.household_id,
                    type = EXCLUDED.type,
                    label = EXCLUDED.label,
                    source_path = EXCLUDED.source_path,
                    is_active = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                """
            ),
            {
                "id": source_id,
                "household_id": str(household_id),
                "label": label,
                "source_path": provider,
            },
        )
        row = conn.execute(
            text(
                """
                SELECT id, household_id, type, label, source_path, is_active,
                       last_scan_at, created_at, updated_at
                FROM receipt_sources
                WHERE id = :id AND household_id = :household_id
                LIMIT 1
                """
            ),
            {"id": source_id, "household_id": str(household_id)},
        ).mappings().first()
    return dict(row or {})


_SOURCE_SNAPSHOT_KEY = "_sourceSnapshotDataUrl"
_MAX_SOURCE_SNAPSHOT_BYTES = 8 * 1024 * 1024
_SOURCE_PDF_KEY = "_sourcePdfDataUrl"


def _decode_source_pdf_data_url(value: Any) -> bytes | None:
    prefix = "data:application/pdf;base64,"
    if not isinstance(value, str) or not value.startswith(prefix):
        return None
    encoded = value[len(prefix):]
    if len(encoded) > 4 * ((_MAX_SOURCE_SNAPSHOT_BYTES + 2) // 3):
        return None
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return None
    if not decoded.startswith(b"%PDF-") or len(decoded) > _MAX_SOURCE_SNAPSHOT_BYTES:
        return None
    if not decoded.rstrip().endswith(b"%%EOF"):
        return None
    return decoded


def _source_pdf_path(storage_path: Path) -> Path:
    return original_pdf_path(storage_path)


def _decode_source_snapshot_data_url(value: Any) -> bytes | None:
    text_value = str(value or "").strip()
    prefix = "data:image/png;base64,"
    if not text_value.startswith(prefix):
        return None
    encoded = text_value[len(prefix):]
    if not encoded:
        return None
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not decoded or len(decoded) > _MAX_SOURCE_SNAPSHOT_BYTES:
        return None
    if not decoded.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return decoded


def _sanitize_envelope_and_snapshot(
    envelope: RetailerReceiptEnvelope,
    *,
    trusted_ah_pdf_fallback: bool = False,
) -> tuple[RetailerReceiptEnvelope, bytes | None]:
    receipt_payload = dict(envelope.receipt or {})
    # Optional transport diagnostics do not belong to stable receipt identity.
    receipt_payload.pop("_ah_pdf_retrieval_observation", None)
    # Never trust a client-supplied digest; derive it from received document bytes.
    receipt_payload.pop("_ah_pdf_sha256", None)
    # External JSON cannot impersonate authenticated PDF recovery.
    if not trusted_ah_pdf_fallback or envelope.provider != "ah":
        receipt_payload.pop("_ah_pdf_fallback_source", None)
        receipt_payload.pop("_ah_pdf_fallback_lines", None)
    snapshot_bytes = _decode_source_snapshot_data_url(receipt_payload.pop(_SOURCE_SNAPSHOT_KEY, None))
    pdf_value = receipt_payload.pop(_SOURCE_PDF_KEY, None)
    if envelope.provider == "ah":
        pdf_bytes = _decode_source_pdf_data_url(pdf_value)
        if pdf_bytes is not None:
            snapshot_bytes = pdf_bytes
            # Reuse the same digest field as authenticated PDF fallback.
            # The raw envelope itself is protected by raw_receipts.sha256_hash.
            receipt_payload["_ah_pdf_sha256"] = hashlib.sha256(pdf_bytes).hexdigest()
    sanitized = RetailerReceiptEnvelope(
        schema_version=envelope.schema_version,
        provider=envelope.provider,
        external_receipt_id=envelope.external_receipt_id,
        receipt=receipt_payload,
    )
    return sanitized, snapshot_bytes


def _source_preview_path(storage_path: Path) -> Path:
    return Path(str(storage_path) + ".source-preview.png")


def _publish_create_only(path, content, root):
    """Atomic, non-overwriting publication; existing different bytes fail closed."""
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        return False
    if path.exists():
        return read_bounded(path, root) == content
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(content)
        try:
            path.hardlink_to(temp_path)
        except FileExistsError:
            return read_bounded(path, root) == content
        return True
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _store_source_preview(
    engine: Engine,
    receipt_storage_root: Path,
    *,
    raw_receipt_id: str | None,
    snapshot_bytes: bytes | None,
    household_id: str,
    source_id: str | None,
    filename: str,
) -> bool:
    if not raw_receipt_id or not snapshot_bytes:
        return False
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                SELECT storage_path, sha256_hash
                FROM raw_receipts
                WHERE id = :raw_receipt_id
                  AND household_id = :household_id
                  AND source_id = :source_id
                  AND original_filename = :filename
                  AND deleted_at IS NULL
                LIMIT 1
                """
            ),
            {"raw_receipt_id": str(raw_receipt_id), "household_id": str(household_id),
             "source_id": source_id, "filename": filename},
        ).mappings().first()
    if not row or not row.get("storage_path"):
        return False
    storage_path = Path(str(row["storage_path"]))
    try:
        storage_path.resolve().relative_to(receipt_storage_root.resolve())
    except Exception:
        return False
    is_pdf = snapshot_bytes.startswith(b"%PDF-")
    preview_path = _source_pdf_path(storage_path) if is_pdf else _source_preview_path(storage_path)
    if not storage_path.is_file() or preview_path.is_symlink():
        return False
    try:
        preview_path.resolve().relative_to(receipt_storage_root.resolve())
    except ValueError:
        return False
    if is_pdf:
        try:
            # Anchor the PDF to this exact verified, household-scoped source,
            # including when the receipt was already imported before the PDF.
            raw = read_bounded(storage_path, receipt_storage_root)
            raw_sha = hashlib.sha256(raw).hexdigest()
            if raw_sha != row["sha256_hash"]:
                return False
            envelope = json.loads(raw)
            receipt = envelope.get("receipt")
            if envelope.get("provider") != "ah" or not isinstance(receipt, dict):
                return False
            expected, _ = expected_pdf_capture(storage_path, receipt_storage_root, receipt, raw_sha)
            observed = hashlib.sha256(snapshot_bytes).hexdigest()
            if expected is not None and observed != expected:
                return False
            if preview_path.exists():
                # Do not backfill a historical digest by hashing an old file,
                # even if a later download happens to contain identical bytes.
                return read_bounded(preview_path, receipt_storage_root) == snapshot_bytes
            if expected is None:
                # A genuine later download has no digest in the original
                # JSON. Publish a distinct receipt-bound capture record BEFORE
                # publishing the new PDF, so retries cannot replace evidence.
                if not _publish_create_only(late_pdf_capture_path(storage_path),
                        late_pdf_capture_bytes(raw_sha, observed), receipt_storage_root):
                    return False
            return _publish_create_only(preview_path, snapshot_bytes, receipt_storage_root)
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            return False
    # Preserve the existing replaceable browser screenshot behavior.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=preview_path.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(snapshot_bytes)
        temp_path.replace(preview_path)
        return True
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _stable_envelope_bytes(envelope: RetailerReceiptEnvelope) -> bytes:
    return json.dumps(
        envelope.model_dump(mode="json", exclude_none=True),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _safe_external_id(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip())
    return normalized.strip(".-_")[:96] or hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:24]



def _refresh_existing_retailer_receipt_if_safe(
    engine: Engine,
    receipt_storage_root: Path,
    *,
    household_id: str,
    source_id: str | None,
    filename: str,
    file_bytes: bytes,
    duplicate_result: dict[str, Any],
) -> dict[str, Any] | None:
    raw_receipt_id = str(duplicate_result.get("raw_receipt_id") or "").strip()
    receipt_table_id = str(duplicate_result.get("receipt_table_id") or "").strip()
    if not raw_receipt_id or not receipt_table_id:
        return None

    digest = hashlib.sha256(file_bytes).hexdigest()
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                SELECT
                    rr.id AS raw_receipt_id,
                    rr.source_id,
                    rr.original_filename,
                    rr.storage_path,
                    rr.deleted_at AS raw_deleted_at,
                    rt.id AS receipt_table_id,
                    rt.approved_at,
                    rt.workflow_state,
                    rt.deleted_at AS receipt_deleted_at,
                    EXISTS (
                        SELECT 1
                        FROM receipt_table_lines rtl
                        WHERE rtl.receipt_table_id = rt.id
                          AND (
                              COALESCE(rtl.is_validated, FALSE) = TRUE
                              OR rtl.corrected_raw_label IS NOT NULL
                              OR rtl.corrected_line_total IS NOT NULL
                          )
                    ) AS has_user_line_edits
                FROM raw_receipts rr
                JOIN receipt_tables rt ON rt.raw_receipt_id = rr.id
                WHERE rr.id = :raw_receipt_id
                  AND rt.id = :receipt_table_id
                  AND rr.household_id = :household_id
                  AND rt.household_id = :household_id
                LIMIT 1
                """
            ),
            {
                "raw_receipt_id": raw_receipt_id,
                "receipt_table_id": receipt_table_id,
                "household_id": str(household_id),
            },
        ).mappings().first()
        if not row:
            return None

        workflow_state = str(row.get("workflow_state") or "active").strip().lower()
        if (
            row.get("raw_deleted_at") is not None
            or row.get("receipt_deleted_at") is not None
            or row.get("approved_at") is not None
            or bool(row.get("has_user_line_edits"))
            or workflow_state not in {"active", "returned_to_kassa"}
            or str(row.get("source_id") or "") != str(source_id or "")
            or str(row.get("original_filename") or "") != filename
        ):
            return None

        hash_conflict = conn.execute(
            text(
                """
                SELECT 1
                FROM raw_receipts
                WHERE household_id = :household_id
                  AND sha256_hash = :sha256_hash
                  AND id <> :raw_receipt_id
                  AND deleted_at IS NULL
                LIMIT 1
                """
            ),
            {
                "household_id": str(household_id),
                "sha256_hash": digest,
                "raw_receipt_id": raw_receipt_id,
            },
        ).first()
        if hash_conflict:
            return None

    storage_path = Path(str(row.get("storage_path") or ""))
    try:
        storage_path.resolve().relative_to(receipt_storage_root.resolve())
    except Exception:
        return None
    if not storage_path.exists() or not storage_path.is_file():
        return None

    old_bytes = storage_path.read_bytes()
    temp_path = storage_path.with_suffix(storage_path.suffix + ".refresh.tmp")
    temp_path.write_bytes(file_bytes)
    temp_path.replace(storage_path)

    try:
        reparsed = reparse_receipt(
            engine,
            receipt_storage_root,
            receipt_table_id,
        )
        if not reparsed or reparsed.get("deleted"):
            raise RuntimeError("Bestaande retailerbon kon niet veilig worden herparsed")
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE raw_receipts
                    SET sha256_hash = :sha256_hash,
                        mime_type = :mime_type,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :raw_receipt_id
                      AND household_id = :household_id
                    """
                ),
                {
                    "sha256_hash": digest,
                    "mime_type": RETAILER_RECEIPT_MIME,
                    "raw_receipt_id": raw_receipt_id,
                    "household_id": str(household_id),
                },
            )
    except Exception:
        restore_path = storage_path.with_suffix(storage_path.suffix + ".restore.tmp")
        restore_path.write_bytes(old_bytes)
        restore_path.replace(storage_path)
        raise

    return {
        **duplicate_result,
        "refreshed_existing_receipt": True,
        "parse_status": reparsed.get("parse_status"),
        "line_count": reparsed.get("line_count"),
    }

def find_existing_ah_pdf_target(engine, receipt_storage_root, *, household_id, external_receipt_id):
    """Only attach evidence to one intact, exact original receipt.

    The caller must have obtained the external ID from its authenticated AH
    history. A sanitized filename alone is not proof of receipt identity.
    No receipt, stock, approval or checkpoint changes are performed.
    """
    filename = f"ah-{_safe_external_id(external_receipt_id)}.inhuis-receipt.json"
    source_id = f"{household_id}-retailer-ah"
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT rr.id, rr.storage_path, rr.sha256_hash
            FROM raw_receipts rr
            JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id AND rt.household_id=rr.household_id
            JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rr.household_id
            WHERE rr.household_id=:household_id AND rr.source_id=:source_id
              AND rr.original_filename=:filename AND rs.type='retailer_api' AND rs.source_path='ah'
              AND rr.deleted_at IS NULL AND rt.deleted_at IS NULL
              AND rr.duplicate_of_raw_receipt_id IS NULL
              AND COALESCE(rt.workflow_state, 'active')='active'
            LIMIT 2
        """), {"household_id": household_id, "source_id": source_id, "filename": filename}).mappings().all()
    if len(rows) != 1:
        return None
    row = rows[0]
    try:
        path = Path(str(row["storage_path"]))
        path.resolve().relative_to(receipt_storage_root.resolve())
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_SOURCE_SNAPSHOT_BYTES:
            return None
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != row["sha256_hash"]:
            return None
        payload = json.loads(original)
        if not isinstance(payload, dict) or payload.get("provider") != "ah" or payload.get("external_receipt_id") != external_receipt_id:
            return None
        pdf_path = _source_pdf_path(path)
        if pdf_path.exists() or pdf_path.is_symlink():
            return None
        receipt = payload.get("receipt")
        expected_pdf_sha256, _ = expected_pdf_capture(
            path, receipt_storage_root, receipt if isinstance(receipt, dict) else {},
            row["sha256_hash"])
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return {"raw_receipt_id": str(row["id"]), "source_id": source_id,
            "filename": filename, "expected_pdf_sha256": expected_pdf_sha256}


def attach_existing_ah_pdf(engine, receipt_storage_root, *, household_id, external_receipt_id, pdf_data_url):
    pdf = _decode_source_pdf_data_url(pdf_data_url)
    if pdf is None:
        return "unavailable"
    target = find_existing_ah_pdf_target(
        engine, receipt_storage_root, household_id=household_id,
        external_receipt_id=external_receipt_id,
    )
    if target is None:
        return "storage_failed"
    expected_hash = target.get("expected_pdf_sha256")
    if expected_hash is not None and hashlib.sha256(pdf).hexdigest() != expected_hash:
        # Never attach a regenerated, differing PDF to a recovered receipt.
        return "storage_failed"
    try:
        return "stored" if _store_source_preview(
            engine, receipt_storage_root, household_id=household_id,
            snapshot_bytes=pdf, raw_receipt_id=target["raw_receipt_id"],
            source_id=target["source_id"], filename=target["filename"],
        ) else "storage_failed"
    except OSError:
        return "storage_failed"


@contextmanager
def _ah_receipt_identity_lock(engine, household_id, external_id):
    if engine.dialect.name != "postgresql":
        yield
        return
    key = int.from_bytes(hashlib.sha256(
        json.dumps(["inhuis:ah:receipt", household_id, external_id],
                   separators=(",", ":")).encode()
    ).digest()[:8], "big", signed=True)
    with engine.connect() as conn:
        acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:key)"),
                                     {"key": key}).scalar())
        if not acquired:
            raise ValueError("AH-bon wordt al verwerkt; probeer later opnieuw")
        try:
            conn.commit()
            yield
        finally:
            try:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                conn.commit()
            except BaseException:
                conn.invalidate()
                raise


def find_existing_ah_receipt(engine, receipt_storage_root, *, household_id, external_receipt_id):
    """Match exact, intact source identity within the household, not file hash alone.

    Archived receipts also block reimport. Ambiguous or damaged candidates
    fail closed; never select a survivor or overwrite user corrections here.
    """
    filename = f"ah-{_safe_external_id(external_receipt_id)}.inhuis-receipt.json"
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT rr.id AS raw_receipt_id, rr.storage_path, rr.sha256_hash,
                   rt.id AS receipt_table_id, rt.parse_status, rt.workflow_state
            FROM raw_receipts rr
            LEFT JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id AND rt.household_id=rr.household_id
            JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rr.household_id
            WHERE rr.household_id=:household_id AND rr.source_id=:source_id
              AND rr.original_filename=:filename AND rs.type='retailer_api' AND rs.source_path='ah'
              AND rr.deleted_at IS NULL AND (rt.id IS NULL OR rt.deleted_at IS NULL)
              AND rr.duplicate_of_raw_receipt_id IS NULL
            LIMIT 3
        """), {"household_id": household_id, "source_id": f"{household_id}-retailer-ah",
                "filename": filename}).mappings().all()
    matches = []
    for row in rows:
        try:
            path = Path(str(row["storage_path"]))
            path.resolve().relative_to(receipt_storage_root.resolve())
            if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_SOURCE_SNAPSHOT_BYTES:
                raise ValueError("invalid source")
            with path.open("rb") as stream:
                raw = stream.read(_MAX_SOURCE_SNAPSHOT_BYTES + 1)
            if len(raw) > _MAX_SOURCE_SNAPSHOT_BYTES or hashlib.sha256(raw).hexdigest() != row["sha256_hash"]:
                raise ValueError("invalid source")
            payload = RetailerReceiptEnvelope.model_validate_json(raw)
            if payload.provider != "ah":
                raise ValueError("invalid source")
            if payload.receipt.get("_ah_pdf_fallback_source"):
                state, _ = observe_original_pdf(path, receipt_storage_root, payload.receipt, row["sha256_hash"])
                if state != "verified_sha256":
                    raise ValueError("original PDF integrity mismatch")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ValueError("AH-bonidentiteit niet veilig vast te stellen") from exc
        if payload.external_receipt_id == external_receipt_id:
            matches.append(row)
    if len(rows) >= 3 or len(matches) > 1:
        raise ValueError("Meerdere bestaande AH-bonnen vereisen identiteitscontrole")
    if not matches:
        return None
    row = matches[0]
    if not row.get("receipt_table_id"):
        raise ValueError("Bestaande AH-bron heeft geen bevestigd bonrecord")
    return {"raw_receipt_id": str(row["raw_receipt_id"]),
            "receipt_table_id": str(row["receipt_table_id"]),
            "duplicate": True, "duplicate_reason": "exact_ah_external_identity",
            "parse_status": row.get("parse_status"), "workflow_state": row.get("workflow_state")}


def import_retailer_receipt(
    engine: Engine,
    receipt_storage_root: Path,
    *,
    household_id: str,
    envelope: RetailerReceiptEnvelope,
    trusted_ah_pdf_fallback: bool = False,
) -> dict[str, Any]:
    if trusted_ah_pdf_fallback and envelope.provider != "ah":
        raise ValueError("PDF-terugval is uitsluitend toegestaan voor AH")
    if envelope.provider == "picnic":
        # Contract/normalization is testable, but live account orders are not
        # certified against final Picnic invoices. Do not write Kassa data.
        raise ValueError("Picnic-import naar Kassa wacht op definitieve factuurvalidatie")
    validate_jumbo_receipt_for_import(envelope)
    sanitized_envelope, snapshot_bytes = _sanitize_envelope_and_snapshot(
        envelope, trusted_ah_pdf_fallback=trusted_ah_pdf_fallback,
    )
    if trusted_ah_pdf_fallback and (
        not snapshot_bytes or not snapshot_bytes.startswith(b"%PDF-")
        or sanitized_envelope.receipt.get("_ah_pdf_fallback_source") != "authenticated_original_pdf_v1"
    ):
        raise ValueError("Gecontroleerde AH-PDF ontbreekt voor terugvalverwerking")
    lock = (_ah_receipt_identity_lock(engine, household_id, envelope.external_receipt_id)
            if envelope.provider == "ah" else nullcontext())
    with lock:
        return _import_retailer_receipt_locked(engine, receipt_storage_root,
            household_id=household_id, sanitized_envelope=sanitized_envelope,
            snapshot_bytes=snapshot_bytes)



def repair_verified_ah_stamp_settlement(conn, root, *, household_id, receipt_id):
    """Repair only a proven settlement on the original owned receipt.

    Caller owns the transaction. No reparse/delete of stored article lines,
    no inventory writes, no original-source or original-import evidence edits.
    """
    from collections import Counter
    from decimal import Decimal
    from uuid import uuid4
    from app.integrations.retailer_receipts import normalize_retailer_receipt
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status

    row = conn.execute(text("""
        SELECT rt.id, rt.total_amount, rt.discount_total, rt.purchase_at,
               rt.line_count, rr.id AS raw_id, rr.storage_path, rr.sha256_hash
        FROM receipt_tables rt
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
        WHERE rt.id=:receipt AND rt.household_id=:owner
          AND rs.type='retailer_api' AND rs.source_path='ah'
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
          AND rt.workflow_state='active' AND rt.approved_at IS NULL
          AND NOT COALESCE(rt.totals_overridden,FALSE)
          AND rt.reviewed_at IS NULL AND rt.parse_status='review_needed'
        FOR UPDATE OF rt,rr
    """), {"receipt": receipt_id, "owner": household_id}).mappings().first()
    if not row:
        return False

    def number(value):
        return None if value is None else Decimal(str(value))

    try:
        path = Path(str(row["storage_path"]))
        raw = read_bounded(path, root)
        digest = hashlib.sha256(raw).hexdigest()
        if digest != row["sha256_hash"]:
            return False
        envelope = RetailerReceiptEnvelope.model_validate_json(raw)
        if envelope.provider != "ah" or not envelope.receipt.get("returnPayment"):
            return False
        state, pdf = observe_original_pdf(path, root, envelope.receipt, digest)
        if state != "verified_sha256":
            return False
        from app.services.receipt_exclusion_register import read_receipt_exclusions
        rules = read_receipt_exclusions(conn)
        previous = normalize_retailer_receipt(envelope, scan_id="stamp-repair", document_sha256=digest, exclusion_rules=rules)
        if {w["code"] for w in previous.receipt.warnings} != {"AH_RETURN_PAYMENT_REVIEW_REQUIRED"}:
            return False
        verified = normalize_retailer_receipt(envelope, scan_id="stamp-repair",
                                              document_sha256=digest, original_ah_pdf=pdf, exclusion_rules=rules)
        parsed = canonical_to_receipt_parse_result(verified)
        if determine_final_parse_status(parsed) != "approved" or len(verified.receipt.lines) != len(previous.receipt.lines) + 1:
            return False
        settlement = verified.receipt.lines[-1]
        if settlement.line_type != "payment" or settlement.raw_text != "Koopzegels verzilverd":
            return False
        if (number(row["total_amount"]) != number(parsed.total_amount)
                or number(row["discount_total"]) != number(parsed.discount_total)
                or not parsed.purchase_at or not row["purchase_at"]
                or str(row["purchase_at"])[:10] != str(parsed.purchase_at)[:10]):
            return False
        stored = conn.execute(text("""
            SELECT id,line_index,raw_label,normalized_label,quantity,unit,unit_price,line_total,
                   discount_amount,barcode,external_article_code,line_role,inventory_eligible,
                   is_deleted,is_validated,corrected_raw_label,corrected_quantity,corrected_unit,
                   corrected_unit_price,corrected_line_total
            FROM receipt_table_lines WHERE receipt_table_id=:receipt
            ORDER BY line_index,id LIMIT 2001 FOR UPDATE
        """), {"receipt": receipt_id}).mappings().all()
        if (not stored or len(stored) > 2000 or len(stored) != row["line_count"]
                or len({line["line_index"] for line in stored}) != len(stored)
                or any(line["is_deleted"] or line["is_validated"] or any(
                    line[field] is not None for field in ("corrected_raw_label","corrected_quantity",
                    "corrected_unit","corrected_unit_price","corrected_line_total")) for line in stored)):
            return False
        def facts(line, *, persisted=False):
            # SQLAlchemy mappings() yields RowMapping, not dict. The shared
            # semantics authority deliberately accepts only a dictionary.
            line = dict(line)
            role = derive_receipt_line_semantics(line)
            return (line["raw_label"], line.get("normalized_label"),
                    *(number(line.get(key)) for key in ("quantity","unit_price","line_total","discount_amount")),
                    line.get("unit"), line.get("barcode"),
                    line.get("external_article_code" if persisted else "retailer_sku"),
                    role["line_role"], role["inventory_eligible"])
        before = canonical_to_receipt_parse_result(previous)
        if Counter(facts(line, persisted=True) for line in stored) != Counter(facts(line) for line in before.lines):
            return False
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError, AttributeError):
        return False

    # Financial-only append; retain every existing line ID and match.
    conn.execute(text("""
        INSERT INTO receipt_table_lines
            (id,receipt_table_id,line_index,logical_line_key,raw_label,normalized_label,
             line_total,line_role,inventory_eligible,article_match_status,is_validated)
        VALUES (:id,:receipt,:index,:key,:label,:label,:amount,'financial',0,'unmatched',FALSE)
    """), {"id": uuid4().hex, "receipt": receipt_id,
           "index": max(line["line_index"] for line in stored)+1, "key": uuid4().hex,
           "label": settlement.raw_text, "amount": settlement.line_total})
    changed = conn.execute(text("""
        UPDATE receipt_tables SET parse_status=:status,line_count=:count,updated_at=CURRENT_TIMESTAMP
        WHERE id=:receipt AND household_id=:owner AND parse_status='review_needed'
    """), {"status": determine_final_parse_status(parsed), "count": len(stored)+1,
           "receipt": receipt_id, "owner": household_id})
    if changed.rowcount != 1:
        raise ValueError("AH settlement receipt changed during repair")
    conn.execute(text("""
        UPDATE raw_receipts SET raw_status=:status
        WHERE id=:raw_id AND household_id=:owner
    """), {"status": parsed.parse_status, "raw_id": row["raw_id"], "owner": household_id})
    return True



def repair_verified_ah_item_discounts(conn, root, *, household_id, receipt_id):
    """Update financial observations only, never reparse or replace line IDs.

    Source bytes, line order/identity/amounts, user corrections and downstream
    processing must all be checked in the caller's existing transaction.
    """
    from decimal import Decimal
    from app.integrations.retailer_receipts import normalize_retailer_receipt
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    from app.services.receipt_exclusion_register import read_receipt_exclusions

    if not household_id or str(household_id) == "0":
        return 0
    row = conn.execute(text("""
        SELECT rt.id,rt.total_amount,rt.discount_total,rt.purchase_at,rt.line_count,
               rr.storage_path,rr.sha256_hash
        FROM receipt_tables rt
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
        WHERE rt.id=:receipt AND rt.household_id=:owner
          AND rs.type='retailer_api' AND rs.source_path='ah'
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rt.workflow_state,'active')='active'
          AND rt.parse_status='approved' AND rt.approved_at IS NULL
          AND rt.reviewed_at IS NULL AND NOT COALESCE(rt.totals_overridden,FALSE)
          AND rt.discount_total<0
          AND NOT EXISTS (
              SELECT 1 FROM purchase_import_batches b
              WHERE b.household_id=:owner AND b.source_type='receipt'
                AND b.source_reference=:source_reference)
        FOR UPDATE OF rt,rr
    """), {"receipt": receipt_id, "owner": household_id,
           "source_reference": f"receipt:{receipt_id}"}).mappings().first()
    if not row:
        return 0

    def number(value):
        return None if value is None else Decimal(str(value))

    try:
        path = Path(str(row["storage_path"]))
        raw = read_bounded(path, root)
        digest = hashlib.sha256(raw).hexdigest()
        if digest != row["sha256_hash"]:
            return 0
        envelope = RetailerReceiptEnvelope.model_validate_json(raw)
        if envelope.provider != "ah" or not envelope.receipt.get("discounts"):
            return 0
        state, pdf = observe_original_pdf(path, root, envelope.receipt, digest)
        if state != "verified_sha256":
            return 0
        rules = read_receipt_exclusions(conn)
        options = dict(scan_id="ah-item-discount-repair", document_sha256=digest, exclusion_rules=rules)
        before = canonical_to_receipt_parse_result(normalize_retailer_receipt(envelope, **options))
        from app.services.receipt_discount_aliases import read_discount_aliases, record_discount_evidence
        aliases = read_discount_aliases(conn, household_id=household_id, provider="ah",
                                        exclude_receipt_id=receipt_id)
        evidence = []
        after = canonical_to_receipt_parse_result(normalize_retailer_receipt(
            envelope, original_ah_pdf=pdf, discount_aliases=aliases,
            discount_evidence=evidence, **options))
        if (determine_final_parse_status(before) != "approved"
                or determine_final_parse_status(after) != "approved"
                or not (after.parser_diagnostics or {}).get("ah_item_discounts_allocated")
                or len(before.lines) != len(after.lines)
                or number(row["total_amount"]) != number(before.total_amount)
                or not before.purchase_at or not row["purchase_at"]
                or str(row["purchase_at"])[:10] != str(before.purchase_at)[:10]):
            return 0

        stored = conn.execute(text("""
            SELECT rtl.id,rtl.line_index,rtl.raw_label,rtl.normalized_label,
                   rtl.quantity,rtl.unit,rtl.unit_price,rtl.line_total,rtl.discount_amount,
                   rtl.barcode,rtl.external_article_code,rtl.line_role,rtl.inventory_eligible,
                   rtl.is_deleted,rtl.is_validated,rtl.corrected_raw_label,
                   rtl.corrected_quantity,rtl.corrected_unit,rtl.corrected_unit_price,
                   rtl.corrected_line_total,
                   EXISTS (SELECT 1 FROM inventory_events e
                           WHERE e.household_id=:owner AND
                             (e.source_line_id=rtl.id OR e.source_reference=:source_reference)) AS has_event
            FROM receipt_table_lines rtl WHERE rtl.receipt_table_id=:receipt
            ORDER BY rtl.line_index,rtl.id LIMIT 2001 FOR UPDATE OF rtl
        """), {"receipt": receipt_id, "owner": household_id,
               "source_reference": f"receipt:{receipt_id}"}).mappings().all()
        if (not stored or len(stored) > 2000 or len(stored) != row["line_count"]
                or len(stored) != len(before.lines)
                or len({line["line_index"] for line in stored}) != len(stored)
                or any(line["is_deleted"] or line["is_validated"] or line["has_event"] or any(
                    line[field] is not None for field in ("corrected_raw_label","corrected_quantity",
                    "corrected_unit","corrected_unit_price","corrected_line_total")) for line in stored)):
            return 0

        def facts(line, *, persisted=False):
            line = dict(line)
            role = derive_receipt_line_semantics(line)
            sku = line.get("external_article_code" if persisted else "retailer_sku")
            # Already repaired nonphysical zero-code campaign rows retain
            # their historical original code; it is not an article identity.
            quantity = number(line.get("quantity"))
            price = number(line.get("unit_price"))
            amount = number(line.get("line_total"))
            if (role["line_role"] == "metadata" and not role["inventory_eligible"]
                    and str(sku or "").strip().strip("0") == ""):
                sku = None
                # A historically repaired free campaign line can retain its
                # explicit zero price; the current canonical footer has no
                # price observation. Compare only these economically identical
                # representations. Both complete original/proposed facts must
                # still match; a physical or nonzero line cannot pass here.
                if (amount == Decimal(0) and quantity is not None and quantity > 0
                        and line.get("barcode") in (None, "")
                        and price in (None, Decimal(0))):
                    price = None
            return (line["raw_label"], line.get("normalized_label"),
                    quantity, price, amount,
                    line.get("unit"), line.get("barcode"), sku,
                    role["line_role"], bool(role["inventory_eligible"]))

        changes = []
        prior_discount = Decimal(0)
        for current, original, proposed in zip(stored, before.lines, after.lines):
            if (facts(current, persisted=True) != facts(original)
                    or facts(original) != facts(proposed)):
                return 0
            existing = number(current["discount_amount"])
            base = number(original.get("discount_amount"))
            discount = number(proposed.get("discount_amount"))
            if existing != base:
                # A partially repaired receipt can advance, never revise a
                # prior allocation based on newer or conflicting observations.
                if existing != discount or existing is None or existing >= 0 or base not in (None, Decimal(0)):
                    return 0
                prior_discount += existing
                continue
            if discount != base:
                if discount is None or discount >= 0 or current["line_role"] != "product":
                    return 0
                changes.append((current["id"], discount))
        if (not changes or number(row["discount_total"]) != number(before.discount_total) - prior_discount
                or number(row["discount_total"]) !=
                   number(after.discount_total) + sum((d for _, d in changes), Decimal(0))):
            return 0
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError, AttributeError):
        return 0

    for line_id, discount in changes:
        changed = conn.execute(text("""
            UPDATE receipt_table_lines SET discount_amount=:discount, updated_at=CURRENT_TIMESTAMP
            WHERE id=:line AND receipt_table_id=:receipt
              AND COALESCE(discount_amount,0)=0
              AND NOT COALESCE(is_validated,FALSE) AND NOT COALESCE(is_deleted,FALSE)
        """), {"line": line_id, "receipt": receipt_id, "discount": discount})
        if changed.rowcount != 1:
            raise ValueError("AH-kortingsregel gewijzigd tijdens veilig herstel")
    changed = conn.execute(text("""
        UPDATE receipt_tables SET discount_total=:remainder,updated_at=CURRENT_TIMESTAMP
        WHERE id=:receipt AND household_id=:owner AND discount_total=:previous
          AND approved_at IS NULL AND reviewed_at IS NULL
          AND NOT COALESCE(totals_overridden,FALSE)
    """), {"remainder": number(after.discount_total), "previous": number(row["discount_total"]),
           "receipt": receipt_id, "owner": household_id})
    if changed.rowcount != 1:
        raise ValueError("AH-bon gewijzigd tijdens veilig kortingsherstel")
    record_discount_evidence(conn, household_id=household_id, provider="ah",
                             receipt_id=receipt_id, source_digest=digest,
                             external_id=envelope.external_receipt_id, observations=evidence)
    return len(changes)


def repair_verified_ah_item_discounts_for_household(conn, root, *, household_id):
    """Bounded household replay, using exactly the same per-receipt repair."""
    rows = conn.execute(text("""
        SELECT rt.id FROM receipt_tables rt
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
        WHERE rt.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='ah'
          AND rt.discount_total<0 AND rt.parse_status='approved'
          AND rt.approved_at IS NULL AND rt.reviewed_at IS NULL
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND COALESCE(rt.workflow_state,'active')='active'
          AND NOT COALESCE(rt.totals_overridden,FALSE)
          AND NOT EXISTS (SELECT 1 FROM purchase_import_batches b
                          WHERE b.household_id=:owner AND b.source_type='receipt'
                            AND b.source_reference='receipt:' || rt.id)
          AND NOT EXISTS (SELECT 1 FROM receipt_table_lines l
                          WHERE l.receipt_table_id=rt.id AND
                            (COALESCE(l.discount_amount,0)>0 OR COALESCE(l.is_validated,FALSE)
                             OR COALESCE(l.is_deleted,FALSE) OR l.corrected_raw_label IS NOT NULL
                             OR l.corrected_quantity IS NOT NULL OR l.corrected_unit IS NOT NULL
                             OR l.corrected_unit_price IS NOT NULL OR l.corrected_line_total IS NOT NULL))
        ORDER BY rt.id LIMIT 5001
    """), {"owner": household_id}).scalars().all()
    if len(rows) > 5000:
        return 0
    return sum(repair_verified_ah_item_discounts(conn, root, household_id=household_id,
                                                  receipt_id=receipt_id) for receipt_id in rows)


def _import_retailer_receipt_locked(engine, receipt_storage_root, *, household_id,
                                    sanitized_envelope, snapshot_bytes):
    is_ah = sanitized_envelope.provider == "ah"
    existing = (find_existing_ah_receipt(engine, receipt_storage_root,
                    household_id=household_id, external_receipt_id=sanitized_envelope.external_receipt_id)
                if is_ah else None)
    source = ({"id": f"{household_id}-retailer-ah"} if existing else
              ensure_retailer_receipt_source(engine, household_id=household_id,
                                             provider=sanitized_envelope.provider))
    file_bytes = _stable_envelope_bytes(sanitized_envelope)
    filename = f"{sanitized_envelope.provider}-{_safe_external_id(sanitized_envelope.external_receipt_id)}.inhuis-receipt.json"
    result = existing or ingest_receipt(
        engine,
        receipt_storage_root,
        household_id,
        filename,
        file_bytes,
        source_id=source.get("id"),
        mime_type=RETAILER_RECEIPT_MIME,
        reject_non_receipt=True,
    )
    if is_ah and result.get("duplicate") and result.get("duplicate_reason") != "exact_ah_external_identity":
        # The generic content duplicate guard is not proof of AH source identity.
        # Do not mark a different external receipt as successfully imported.
        raise ValueError("AH-bon lijkt op een bestaande bon, maar externe identiteit is niet bevestigd")
    if result.get("duplicate") and not is_ah:
        refreshed = _refresh_existing_retailer_receipt_if_safe(
            engine,
            receipt_storage_root,
            household_id=household_id,
            source_id=source.get("id"),
            filename=filename,
            file_bytes=file_bytes,
            duplicate_result=result,
        )
        if refreshed is not None:
            result = refreshed
    is_pdf = bool(snapshot_bytes and snapshot_bytes.startswith(b"%PDF-"))
    try:
        preview_stored = _store_source_preview(
            engine,
            receipt_storage_root,
            raw_receipt_id=result.get("raw_receipt_id"),
            snapshot_bytes=snapshot_bytes,
            household_id=household_id,
            source_id=source.get("id"),
            filename=filename,
        )
    except OSError:
        if not (is_ah and is_pdf):
            raise
        # The canonical receipt was already imported. Do not retry its
        # ingestion merely because optional source-document storage failed.
        preview_stored = False
    pdf_status = (
        "stored" if is_pdf and preview_stored else
        "storage_failed" if is_pdf else "unavailable"
    )
    if sanitized_envelope.receipt.get("_ah_pdf_fallback_source") and pdf_status != "stored":
        # A PDF-derived import cannot complete without its original evidence.
        raise ValueError("Originele AH-PDF kon niet duurzaam worden opgeslagen")
    if (is_ah and pdf_status == "stored" and result.get("receipt_table_id")
            and result.get("parse_status") == "review_needed"
            and sanitized_envelope.receipt.get("returnPayment")):
        with engine.begin() as conn:
            repaired = repair_verified_ah_stamp_settlement(conn, receipt_storage_root,
                household_id=household_id, receipt_id=result["receipt_table_id"])
        if repaired:
            result = {**result, "parse_status": "approved", "ah_stamp_settlement_verified": True}
    if (is_ah and pdf_status == "stored" and result.get("receipt_table_id")
            and result.get("parse_status") == "approved" and sanitized_envelope.receipt.get("discounts")):
        with engine.begin() as conn:
            allocated = repair_verified_ah_item_discounts(conn, receipt_storage_root,
                household_id=household_id, receipt_id=result["receipt_table_id"])
        if allocated:
            result = {**result, "ah_item_discounts_allocated": allocated}
    return {
        **result,
        "provider": sanitized_envelope.provider,
        "external_receipt_id": sanitized_envelope.external_receipt_id,
        "source_id": source.get("id"),
        "source_preview_stored": preview_stored,
        **({"source_pdf_status": pdf_status} if is_ah else {}),
        **({"ah_pdf_fallback_review": True}
           if sanitized_envelope.receipt.get("_ah_pdf_fallback_source") == "authenticated_original_pdf_v1"
           else {}),
    }

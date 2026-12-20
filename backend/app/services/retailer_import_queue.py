"""Atomic encrypted staging of retailer receipts already confirmed by a user.

The worker is the only consumer; no staged receipt is considered imported until
the canonical ingestion result has been recorded and its maintenance operation
closed in the same transaction.
"""
from __future__ import annotations

import hashlib
import logging
from time import monotonic
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.integrations.retailer_receipts import RetailerReceiptEnvelope
from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import
from app.services.retailer_account_secure_store import _fernet

# Existing canonical receipt importer accepts an 8 MiB source-preview image;
# allow the base64 overhead without introducing a silent regression.
MAX_STAGED_RECEIPT_BYTES = 12 * 1024 * 1024
MAX_STAGED_JUMBO_BATCH = 10
LOGGER = logging.getLogger(__name__)


def known_lidl_receipts(
    conn, household_id: str, *, user_id: str | None,
    receipt_id: str | None = None, limit: int = 2000,
    legacy_household: bool = False,
) -> dict[str, str]:
    """Reuse durable Lidl queue identities; personal callers require own ACK evidence.

    The retained household caller must explicitly opt in to legacy scope.
    A missing or malformed personal owner never selects household-wide data.
    A lookup is not a new run acknowledgement.
    """
    if (not isinstance(household_id, str) or not household_id
            or household_id != household_id.strip() or household_id == "0"):
        raise ValueError("Ongeldige Lidl-herkenningsscope")
    if legacy_household:
        if user_id is not None:
            raise ValueError("Ongeldige Lidl-herkenningsscope")
    elif not isinstance(user_id, str) or not user_id or user_id != user_id.strip():
        raise ValueError("Ongeldige Lidl-herkenningsscope")
    scope = ""
    if not legacy_household:
        scope = """
          AND EXISTS (
            SELECT 1 FROM personal_retailer_history_queue a
            WHERE a.household_id=q.household_id AND a.provider=q.provider
              AND a.user_id=:user_id AND a.queue_id=q.id
          )
          AND NOT EXISTS (
            SELECT 1 FROM retailer_import_queue other
            WHERE other.household_id=q.household_id AND other.provider=q.provider
              AND other.external_receipt_id=q.external_receipt_id AND other.id<>q.id
          )
        """
    exact = "AND q.external_receipt_id=:receipt_id" if receipt_id is not None else ""
    rows = conn.execute(text(f"""
        SELECT DISTINCT ON (q.external_receipt_id) q.external_receipt_id,q.id
        FROM retailer_import_queue q
        WHERE q.household_id=:household_id AND q.provider='lidl'
          AND q.status IN ('pending','processing','completed','review_required')
          {scope} {exact}
        ORDER BY q.external_receipt_id, q.created_at DESC, q.id
        LIMIT :limit
    """), {"household_id": household_id, "user_id": user_id,
           "receipt_id": receipt_id, "limit": limit + 1}).mappings().all()
    if len(rows) > limit:
        return {}
    return {str(row["external_receipt_id"]): str(row["id"]) for row in rows}


def _checked_receipt(envelope: RetailerReceiptEnvelope) -> tuple[bytes, str]:
    if envelope.provider not in {"jumbo", "lidl"}:
        raise ValueError("Alleen bevestigde Jumbo- en Lidl-bonnen kunnen worden geparkeerd")
    if envelope.provider == "jumbo":
        validate_jumbo_receipt_for_import(envelope)
    source = envelope.stable_json_bytes()
    if len(source) > MAX_STAGED_RECEIPT_BYTES:
        raise ValueError("De winkelbon is te groot voor veilige opslag")
    return source, hashlib.sha256(source).hexdigest()


def stage_confirmed_receipts(
    engine: Engine, *, household_id: str,
    envelopes: list[RetailerReceiptEnvelope], user_id: str | None = None,
    run_id: str | None = None,
) -> list[dict[str, str]]:
    """All-or-none database staging. Never trust household identity in payload.

    A returned `queued` is **not** proof of successful Kassa ingestion.
    Repeated receipt+content returns the existing queue identity.
    """
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Duurzame winkelimport vereist PostgreSQL")
    if not household_id or not envelopes or len(envelopes) > MAX_STAGED_JUMBO_BATCH:
        raise ValueError("Ongeldige of te grote bevestigde bonnenbatch")
    if (user_id is None) != (run_id is None):
        raise ValueError("Persoonlijke winkelimport vereist een exacte importregistratie")
    started = monotonic()
    checked = [_checked_receipt(envelope) for envelope in envelopes]
    identities = [(envelope.provider, envelope.external_receipt_id) for envelope in envelopes]
    if len(set(identities)) != len(identities):
        raise ValueError("Dubbel bonnummer in bevestigde winkelbatch")
    providers = {receipt.provider for receipt in envelopes}
    if len(providers) != 1 or ("lidl" in providers and len(envelopes) != 1):
        raise ValueError("Lidl-bonnen afzonderlijk aanleveren; Jumbo-batch maximaal tien")
    # Encrypt before entering the transaction. The same stable digest is used
    # only for an idempotency comparison and never exposes receipt plaintext.
    encrypted = [_fernet().encrypt(body).decode("ascii") for body, _ in checked]

    prepared = monotonic()
    results = []
    with engine.begin() as conn:
        acquired = monotonic()
        owner = None
        if user_id is not None:
            from app.services.personal_retailer_history_service import (
                require_open_personal_history_run, record_personal_queue,
            )
            owner, _ = require_open_personal_history_run(
                conn, household_id, user_id, next(iter(providers)), run_id,
            )
        locked = monotonic()
        for envelope, (_, digest), ciphertext in zip(envelopes, checked, encrypted):
            queue_id = str(uuid4())
            row = conn.execute(text("""
                INSERT INTO retailer_import_queue
                  (id, household_id, provider, external_receipt_id,
                   payload_sha256, payload_ciphertext)
                VALUES (:id, :household_id, :provider, :external_receipt_id,
                        :payload_sha256, :payload_ciphertext)
                ON CONFLICT (household_id,provider,external_receipt_id,payload_sha256)
                  DO NOTHING
                RETURNING id,status
            """), {
                "id": queue_id,
                "household_id": household_id,
                "provider": envelope.provider,
                "external_receipt_id": envelope.external_receipt_id,
                "payload_sha256": digest,
                "payload_ciphertext": ciphertext,
            }).mappings().first()
            if row is None:
                row = conn.execute(text("""
                    SELECT id,status FROM retailer_import_queue
                    WHERE household_id=:household_id AND provider=:provider
                      AND external_receipt_id=:external_receipt_id
                      AND payload_sha256=:payload_sha256
                """), {
                    "household_id": household_id,
                    "provider": envelope.provider,
                    "external_receipt_id": envelope.external_receipt_id,
                    "payload_sha256": digest,
                }).mappings().one()
            if owner is not None:
                record_personal_queue(conn, owner, str(row["id"]))
            results.append({"queue_id": str(row["id"]), "status": str(row["status"])})
        stored = monotonic()
    committed = monotonic()
    if providers == {"lidl"} and committed - started >= 1:
        LOGGER.warning(
            "Lidl ACK storage timing: prepare_ms=%d connection_ms=%d run_lock_ms=%d "
            "store_ms=%d commit_ms=%d",
            (prepared - started) * 1000, (acquired - prepared) * 1000,
            (locked - acquired) * 1000, (stored - locked) * 1000,
            (committed - stored) * 1000,
        )
    return results

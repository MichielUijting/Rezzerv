"""Bounded personal AH background receipt sync into shared household receipts.

Only explicitly owned encrypted AH credentials are scheduled. Legacy
household-only credentials are retained but never used for new imports.
The household advisory lock serializes shared receipt writes.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections.abc import Callable
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.services.maintenance_runtime import writer_operation
from app.services.ah_import_outcomes import try_save_ah_outcome
from app.services.platform_feature_flag_service import (
    FEATURE_FLAG_RETAILER_AUTO_IMPORT, is_platform_feature_enabled,
)

LOGGER = logging.getLogger(__name__)
AH_AUTO_SYNC_INTERVAL_SECONDS = 15 * 60
AH_AUTO_SYNC_STARTUP_DELAY_SECONDS = 60
AH_AUTO_SYNC_LIMIT = 100
AH_MAINTENANCE_POLL_SECONDS = 5
INVITATION_EXPIRY_INTERVAL_SECONDS = 15 * 60


def _imports_allowed(engine: Engine) -> bool:
    """Read the durable admission state; an absent state must stop scheduling."""
    with engine.connect() as conn:
        value = conn.execute(text(
            "SELECT state FROM maintenance_control WHERE id=1"
        )).scalar_one_or_none()
        return value in {"normal", "announced"} and is_platform_feature_enabled(conn, FEATURE_FLAG_RETAILER_AUTO_IMPORT)


def _lock_key(household_id: str) -> int:
    payload = b"inhuis:ah:background:" + household_id.encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big", signed=True)


@contextmanager
def ah_household_sync_lock(engine, household_id):
    """Same nonblocking session lock for manual and scheduled imports."""
    if engine.dialect.name != "postgresql":
        yield True
        return
    with engine.connect() as conn:
        key = _lock_key(household_id)
        acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:lock_key)"),
                                     {"lock_key": key}).scalar())
        try:
            conn.commit()
            yield acquired
        finally:
            if acquired:
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": key})
                    conn.commit()
                except BaseException:
                    conn.invalidate()
                    raise


def _due(last_sync_at, now: datetime) -> bool:
    if last_sync_at is None:
        return True
    if not isinstance(last_sync_at, datetime):
        return False
    if last_sync_at.tzinfo is None:
        last_sync_at = last_sync_at.replace(tzinfo=timezone.utc)
    return now - last_sync_at >= timedelta(seconds=AH_AUTO_SYNC_INTERVAL_SECONDS)


@writer_operation
def _admitted_ah_sync(engine: Engine, receipt_root: Path, household_id: str, *, user_id: str | None = None, full_history: bool = False) -> bool:
    # Admission is durable until the entire receipt import finishes.
    # During server maintenance, the existing write barrier refuses new work.
    # Import on the actual execution path, not during application registration
    # or isolated contract tests; failures remain behind maintenance admission.
    from app.services.ah_receipt_sync_service import AHPreImportFailure, sync_ah_receipts
    try:
        outcome = sync_ah_receipts(
            engine,
            receipt_root,
            household_id=household_id,
            limit=AH_AUTO_SYNC_LIMIT,
            classify_preimport_failures=True,
            repair_history_pdf=True,
            **({"full_history": True} if full_history else {}),
            **({'user_id': user_id} if user_id is not None else {}),
        )
    except AHPreImportFailure as exc:
        # No receipt import was attempted. Record only the allowlisted phase
        # category within this writer admission, then finish the admission.
        diagnostic = {"sync_diagnostic": exc.diagnostic_code} if exc.diagnostic_code is not None else {}
        try_save_ah_outcome(engine, household_id, user_id, failure="sync_unavailable", **diagnostic)
        return False
    # Unknown/interrupted imports deliberately escape the handler above and
    # leave their existing maintenance admission unresolved.
    try_save_ah_outcome(engine, household_id, user_id, result=outcome)
    return True


def sync_due_ah_households(
    engine: Engine, receipt_root: Path, stop_requested: Callable[[], bool] | None = None,
    *, only_household_id: str | None = None,
) -> dict[str, int]:
    """One safe iteration; PostgreSQL session locks protect multiple API workers."""
    result = {"due": 0, "completed": 0, "failed": 0, "locked": 0}
    if engine.dialect.name != "postgresql":
        return result

    if not _imports_allowed(engine):
        return result

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT household_id, last_sync_at, user_id
            FROM personal_retailer_account_credentials
            WHERE provider = 'ah' AND trim(user_id) <> ''
            ORDER BY household_id, user_id
        """)).mappings().all()

    now = datetime.now(timezone.utc)
    for row in rows:
        # Re-check between households; a running receipt import completes
        # safely, while subsequent households do not start during draining.
        if (stop_requested is not None and stop_requested()) or not _imports_allowed(engine):
            break
        household_id = str(row.get("household_id") or "").strip()
        user_id = str(row.get("user_id") or "").strip()
        if not user_id:
            continue
        if only_household_id is not None and household_id != only_household_id:
            continue
        if not household_id or not _due(row.get("last_sync_at"), now):
            continue
        result["due"] += 1
        with ah_household_sync_lock(engine, household_id) as acquired:
            if not acquired:
                result["locked"] += 1
                continue
            # Recheck freshness under the lock: another API process may
            # already have finished this household while we were waiting.
            params = {"household_id": household_id, "user_id": user_id}
            with engine.connect() as freshness_conn:
                last_run = freshness_conn.execute(text("""
                SELECT last_sync_at
                FROM personal_retailer_account_credentials
                WHERE provider = 'ah' AND household_id = :household_id
                  AND user_id = :user_id
            """), params).scalar_one_or_none()
                # The explicit first full-history scan belongs to personal
                # onboarding, including a previous incomplete attempt.
                from app.services.store_onboarding_progress_service import read_store_onboarding, personal_ah_sync_proof
                onboarding = read_store_onboarding(freshness_conn, household_id, user_id=user_id)
                if onboarding.get("pending") is True:
                    continue
                # A partial first scan may contain rejected old receipts beyond
                # the regular recent-page limit. Reuse the full-history retry
                # until the same credential has a complete proof.
                retry_history = (onboarding.get("results", {}).get("ah") == "partial" and
                    (personal_ah_sync_proof(freshness_conn, household_id, user_id) or {}).get("status") == "partial")
            if not _due(last_run, datetime.now(timezone.utc)):
                continue
            try:
                completed = _admitted_ah_sync(engine, receipt_root, household_id, user_id=user_id,
                    **({"full_history": True} if retry_history else {}))
            except Exception:
                # Fail closed for this household. Do not log provider errors,
                # access tokens, receipt IDs or potentially sensitive bodies.
                LOGGER.warning("AH background sync failed for one household")
                result["failed"] += 1
            else:
                if completed is False:
                    LOGGER.warning("AH background sync failed before receipt import")
                    result["failed"] += 1
                else:
                    result["completed"] += 1
    return result


@writer_operation
def _expire_due_invitations(engine: Engine) -> int:
    """Canonical expiration and one notification per invitation.

    This reuses the established background cycle and durable maintenance
    admission, independent of automatic AH imports being enabled.
    """
    if engine.dialect.name != "postgresql":
        return 0
    from app.services.household_invitation_service import expire_pending_invitations
    with engine.begin() as conn:
        return expire_pending_invitations(conn)


async def run_ah_background_sync(engine: Engine, receipt_root: Path, stop: asyncio.Event) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=AH_AUTO_SYNC_STARTUP_DELAY_SECONDS)
        return
    except asyncio.TimeoutError:
        pass

    was_paused = False
    next_run = 0.0
    next_invitation_expiry = 0.0
    loop = asyncio.get_running_loop()
    while not stop.is_set():
        if loop.time() >= next_invitation_expiry:
            try:
                await asyncio.to_thread(_expire_due_invitations, engine)
            except Exception:
                LOGGER.warning("Invitation expiry background iteration failed")
            next_invitation_expiry = loop.time() + INVITATION_EXPIRY_INTERVAL_SECONDS
        try:
            allowed = await asyncio.to_thread(_imports_allowed, engine)
            if not allowed:
                was_paused = True
            elif was_paused or loop.time() >= next_run:
                await asyncio.to_thread(sync_due_ah_households, engine, receipt_root, stop.is_set)
                was_paused = False
                next_run = loop.time() + AH_AUTO_SYNC_INTERVAL_SECONDS
        except Exception:
            LOGGER.warning("AH background sync iteration failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=AH_MAINTENANCE_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass


def register_ah_background_sync(app, engine: Engine, receipt_root: Path) -> None:
    """Register a background task; do not block app startup or start a new DB."""
    @app.on_event("startup")
    async def start_ah_background_sync() -> None:
        stop = asyncio.Event()
        app.state.ah_background_stop = stop
        app.state.ah_background_task = asyncio.create_task(
            run_ah_background_sync(engine, receipt_root, stop)
        )

    @app.on_event("shutdown")
    async def stop_ah_background_sync() -> None:
        stop = getattr(app.state, "ah_background_stop", None)
        task = getattr(app.state, "ah_background_task", None)
        if stop is not None:
            stop.set()
        if task is not None:
            await task

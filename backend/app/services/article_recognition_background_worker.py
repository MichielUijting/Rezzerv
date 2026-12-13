"""Bounded, server-owned matching of independently proven receipt identities.

Not an HTTP endpoint. Unprivileged receipt ingestion may wake the worker only
after its transaction commits; it cannot supply a product ID or impersonate a
Superuser. Missing in-process signals are recovered by a periodic server scan.
"""
from __future__ import annotations

import asyncio
import logging
from threading import Event
from time import perf_counter

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.services.article_recognition_service_actor import SERVICE_ACTOR_ID
from app.services.import_activity_service import (
    observe_import_activity, has_recent_ah_receipt_transfer,
)

LOG = logging.getLogger(__name__)

# Event only: no credentials, household IDs or raw bonnen are cached here.
_RECEIPT_COMMITTED = Event()
_GLOBAL_AUTO_WORKER_LOCK = 753909141
_STARTUP_DELAY_SECONDS = 20
_RETRY_INTERVAL_SECONDS = 15 * 60
_CONTENTION_RETRY_SECONDS = 15
_MAX_PASSES_PER_WAKE = 8
_HOUSEHOLD_PAGE_SIZE = 200


def signal_receipt_committed() -> None:
    """Non-blocking post-commit wake-up; repeated signals coalesce safely."""
    _RECEIPT_COMMITTED.set()


def perform_recognition_pass(conn, *, classification_after: str = "") -> dict:
    """One serialized scan with independent, committed household transactions."""
    if getattr(getattr(conn, "dialect", None), "name", "") != "postgresql":
        return {"status": "unavailable", "linked": 0, "limit_reached": False}
    status = conn.execute(text("SELECT state FROM maintenance_control WHERE id=1")).scalar_one_or_none()
    if status not in {"normal", "announced"}:
        return {"status": "paused", "linked": 0, "limit_reached": False}
    acquired = conn.execute(text(
        "SELECT pg_try_advisory_lock(:lock)"
    ), {"lock": _GLOBAL_AUTO_WORKER_LOCK}).scalar_one()
    if acquired is not True:
        return {"status": "busy", "linked": 0, "limit_reached": False}
    try:
        return _perform_locked_recognition_pass(conn, classification_after=classification_after)
    finally:
        # A session lock spans the independently committed phases. Never
        # return a locked physical connection to the pool, even after errors.
        try:
            conn.rollback()
            released = conn.execute(text("SELECT pg_advisory_unlock(:lock)"),
                                    {"lock": _GLOBAL_AUTO_WORKER_LOCK}).scalar_one()
            if released is not True:
                raise RuntimeError("Herkenningsvergrendeling niet vrijgegeven")
            conn.commit()
        except BaseException:
            conn.invalidate()
            raise


def _perform_locked_recognition_pass(conn, *, classification_after: str = "") -> dict:
    # These are the EXACT same evidence/commit authorities as the Superuser's
    # Matchen POST. The curated matcher in system mode deliberately excludes
    # variant creation/synonym edges requiring a human approval.
    from app.services.automatic_curated_identity_matching_service import automatically_match_curated_receipts
    from app.services.proven_exact_receipt_name_service import automatically_match_proven_exact_names
    matching_started = perf_counter()
    family = automatically_match_curated_receipts(
        conn, actor_id=SERVICE_ACTOR_ID, actor_type="system_service"
    )
    names = automatically_match_proven_exact_names(
        conn, actor_id=SERVICE_ACTOR_ID, actor_type="system_service"
    )
    if (family.get("ok") is not True or names.get("ok") is not True
        or family.get("barcode_written") is not False
        or names.get("barcode_written") is not False
        or int(family.get("synonyms_created") or 0) != 0):
        raise RuntimeError("Interne herkenningscontrole gaf geen veilig resultaat.")
    linked = int(family.get("linked") or 0) + int(names.get("linked") or 0)
    if linked < 0:
        raise RuntimeError("Ongeldige herkenningssamenvatting.")

    # Publish central recognition before opening a household transaction.
    conn.commit()
    LOG.info("historical_recognition_matching_seconds=%.3f", perf_counter() - matching_started)

    # Historical receipts are not ordinary Kassa approvals: after confirmed
    # identity matching, replay them asynchronously against canonical
    # household repurchase settings. Each household has its own committed
    # transaction; a failure cannot roll back another household or matching.
    from app.services.historical_household_stock_writer import (
        refresh_automatic_historical_stock, record_historical_stock_failure,
    )
    historic_households = conn.execute(text("""
        SELECT hrc.household_id
        FROM household_receipt_history_cutovers hrc
        WHERE EXISTS (
            SELECT 1
            FROM receipt_tables rt
            WHERE rt.household_id = hrc.household_id
              AND rt.deleted_at IS NULL
              AND rt.purchase_at IS NOT NULL
              AND CAST(rt.purchase_at AS DATE) < hrc.first_current_purchase_date
        )
        OR EXISTS (
            SELECT 1
            FROM inventory_events e
            WHERE e.household_id = hrc.household_id
              AND e.household_article_id IS NOT NULL
              AND e.event_type IN ('purchase', 'auto_repurchase')
              AND COALESCE(e.quantity, 0) > 0
        )
        ORDER BY hrc.household_id
        LIMIT 201
    """)).scalars().all()
    conn.commit()
    historical = {"processed": 0, "created": 0, "revised": 0,
                  "skipped": 0, "failed": 0}
    if len(historic_households) > 200:
        # Never silently materialize an arbitrary first subset. A future
        # bulk worker may use a persistent cursor for larger installations.
        historical["status"] = "household_limit_reached"
    else:
        historical["status"] = "checked"
        for household_id in historic_households:
            # Do not keep replaying an expanding history during a measured
            # local AH transfer. Other households and central recognition
            # continue. This hint is not a completion or isolation guard;
            # cross-process races remain covered by the writer's proof.
            if has_recent_ah_receipt_transfer(household_id):
                historical["retry_pending"] = True
                historical["deferred_active_import"] = historical.get("deferred_active_import", 0) + 1
                continue
            with observe_import_activity(("stock", str(household_id))) as report_progress:
                report_progress("preflight")
                household_started = perf_counter()
                savepoint = conn.begin_nested()
                attempt_evidence = {}
                try:
                    report = refresh_automatic_historical_stock(
                        conn, household_id=str(household_id), attempt_evidence=attempt_evidence,
                        progress_callback=report_progress,
                    )
                    savepoint.commit()
                    historical["processed"] += 1
                    if report.get("retry_pending"):
                        historical["retry_pending"] = True
                    for key in ("created", "revised", "skipped"):
                        historical[key] += int(report.get(key) or 0)
                except Exception as error:
                    savepoint.rollback()
                    historical["failed"] += 1
                    # Never log receipt content or household identifiers.
                    LOG.warning("Automatische historische voorraad niet afgerond (%s)", type(error).__name__)
                    # The failed stock writes were rolled back. Persist only a
                    # safe marker of that same attempted source, in its own savepoint.
                    # A failed evidence read must not abort other households.
                    try:
                        with conn.begin_nested():
                            record_historical_stock_failure(
                                conn, household_id=str(household_id), attempt_evidence=attempt_evidence,
                            )
                    except Exception as marker_error:
                        LOG.warning("Historische verwerkingsstatus niet bevestigd (%s)", type(marker_error).__name__)
                # Keep each household replay atomic, but publish it before the
                # next household or classification sweep can delay visibility.
                conn.commit()
                LOG.info("historical_stock_household_seconds=%.3f", perf_counter() - household_started)

    # Catalogus classification changes also apply to already linked legacy
    # households without a cutover. The private worker derives ownership from
    # persisted links and invokes the same household-scoped classification writer.
    from app.services.household_consumable_review import sync_confirmed_catalog_consumables
    classification_households = conn.execute(text("""
        SELECT DISTINCT ha.household_id
        FROM household_articles ha
        JOIN global_product_consumable_decisions d ON d.global_product_id = ha.global_product_id
        WHERE ha.household_id IS NOT NULL AND ha.household_id <> '0'
          AND ha.household_id > :after
          AND COALESCE(ha.status, 'active') = 'active'
        ORDER BY ha.household_id LIMIT :limit
    """), {"after": classification_after,
           "limit": _HOUSEHOLD_PAGE_SIZE + 1}).scalars().all()
    conn.commit()
    classifications = {"processed": 0, "updated": 0, "failed": 0, "status": "checked"}
    # A private keyset cursor is held only by the existing worker lifecycle.
    # Advance across failed households too, so one bad history cannot starve
    # later households. Retry failures and new rows on the next periodic sweep.
    page = classification_households[:_HOUSEHOLD_PAGE_SIZE]
    if len(classification_households) > _HOUSEHOLD_PAGE_SIZE:
        classifications["status"] = "page_remaining"
        classifications["next_after"] = str(page[-1])
    for household_id in page:
        savepoint = conn.begin_nested()
        try:
            count = sync_confirmed_catalog_consumables(conn, household_id=str(household_id))
            savepoint.commit()
            classifications["processed"] += 1
            classifications["updated"] += count
        except Exception as error:
            savepoint.rollback()
            classifications["failed"] += 1
            LOG.warning("Catalogus-verbruiksclassificatie niet afgerond (%s)", type(error).__name__)
        conn.commit()
    return {"status": "applied", "linked": linked,
            "limit_reached": bool(family.get("limit_reached") or names.get("limit_reached")),
            "historical_auto_stock": historical,
            "catalog_consumable_sync": classifications}


def run_one_recognition_pass(engine: Engine, *, classification_after: str = "") -> dict:
    """Maintenance-admitted private call; no household session or API actor."""
    if engine.dialect.name != "postgresql":
        return {"status": "unavailable", "linked": 0, "limit_reached": False}
    # The maintenance infrastructure depends on full application/Alembic
    # startup contracts. Import it only for a live PostgreSQL write, not
    # while importing read-only test helpers in isolated CI environments.
    from app.services.maintenance_runtime import writer_operation

    @writer_operation
    def admitted_pass():
        with engine.connect() as conn:
            return perform_recognition_pass(conn, classification_after=classification_after)

    return admitted_pass()


async def _recognition_worker(engine: Engine, stop: asyncio.Event) -> None:
    # Startup should never wait for a full ED2 scan. A periodic scan also
    # recovers any post-commit signal lost to shutdown / another worker process.
    try:
        await asyncio.wait_for(stop.wait(), timeout=_STARTUP_DELAY_SECONDS)
        return
    except asyncio.TimeoutError:
        _RECEIPT_COMMITTED.set()
    classification_after = ""
    retry_interval = _RETRY_INTERVAL_SECONDS
    while not stop.is_set():
        await asyncio.to_thread(_RECEIPT_COMMITTED.wait, retry_interval)
        retry_interval = _RETRY_INTERVAL_SECONDS
        _RECEIPT_COMMITTED.clear()
        if stop.is_set():
            break
        try:
            last = None
            for _ in range(_MAX_PASSES_PER_WAKE):
                if stop.is_set():
                    break
                last = await asyncio.to_thread(
                    run_one_recognition_pass, engine,
                    classification_after=classification_after,
                )
                if last.get("status") != "applied":
                    if last.get("status") in {"busy", "paused"}:
                        retry_interval = _CONTENTION_RETRY_SECONDS
                    break
                # Changed inputs require another bounded pass, even without
                # new Catalogus matches or an in-process receipt signal.
                if last.get("historical_auto_stock", {}).get("retry_pending"):
                    retry_interval = _CONTENTION_RETRY_SECONDS
                # Only advance after the owning transaction has committed.
                classification_after = last.get("catalog_consumable_sync", {}).get("next_after", "")
                if not classification_after and last.get("linked", 0) == 0:
                    break
            # Continue a finite keyset sweep or genuine new identity work.
            # Maintenance/busy/failure is retried at the normal periodic interval,
            # never in a tight loop.
            if last and last.get("status") == "applied" and (
                classification_after or last.get("linked", 0) > 0
            ):
                _RECEIPT_COMMITTED.set()
        except Exception as exc:
            # Raw receipts, account IDs, product names and connection details
            # must not be copied into general application logs.
            LOG.warning("Interne artikelherkenning niet afgerond (%s)", type(exc).__name__)


def register_article_recognition_worker(app, engine: Engine) -> None:
    """Register one lifecycle-managed private task per application process."""
    if getattr(app.state, "article_recognition_registered", False):
        return
    app.state.article_recognition_registered = True

    async def on_startup():
        stop = asyncio.Event()
        app.state.article_recognition_stop = stop
        app.state.article_recognition_task = asyncio.create_task(
            _recognition_worker(engine, stop)
        )

    async def on_shutdown():
        stop = getattr(app.state, "article_recognition_stop", None)
        if stop is not None:
            stop.set()
        _RECEIPT_COMMITTED.set()
        task = getattr(app.state, "article_recognition_task", None)
        if task is not None:
            await task

    app.add_event_handler("startup", on_startup)
    app.add_event_handler("shutdown", on_shutdown)

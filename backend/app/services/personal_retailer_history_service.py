"""Personal browser history runs; shared receipts retain canonical household deduplication."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
from sqlalchemy import text, bindparam
from app.services.retailer_account_secure_store import _credential_scope
from app.services.retailer_import_queue import known_lidl_receipts, _checked_receipt

PROVIDERS = {"jumbo", "lidl"}
MAX_RECEIPTS = 2000


def _identity(conn, household_id, user_id, provider):
    if provider not in PROVIDERS or not user_id:
        raise ValueError("Persoonlijke winkelimport vereist")
    _credential_scope(conn, household_id, user_id)
    return {"household_id": household_id, "user_id": user_id, "provider": provider}


def _sync_setting_params(identity):
    # The existing personal household settings pattern, never another
    # member's history or a legacy household-wide checkpoint.
    return {
        "household_id": identity["household_id"],
        "setting_key": "personal_retailer_sync_v1:" + identity["provider"] + ":"
                       + sha256(identity["user_id"].encode("utf-8")).hexdigest(),
    }


def _sync_state(conn, identity):
    raw = conn.execute(text("""
        SELECT setting_value FROM household_settings
        WHERE household_id=:household_id AND setting_key=:setting_key
    """), _sync_setting_params(identity)).scalar_one_or_none()
    if raw is None:
        return {}
    state = json.loads(raw)
    if not isinstance(state, dict) or set(state) - {"run_id", "scan_completed_at", "last_success_at"}:
        raise ValueError("Ongeldig opgeslagen persoonlijk synchronisatiebewijs")
    return state


def _write_sync_state(conn, identity, state):
    conn.execute(text("""
        INSERT INTO household_settings
            (id,household_id,setting_key,setting_value,updated_at)
        VALUES (:id,:household_id,:setting_key,:value,CURRENT_TIMESTAMP)
        ON CONFLICT (household_id,setting_key) DO UPDATE SET
            setting_value=EXCLUDED.setting_value,updated_at=CURRENT_TIMESTAMP
    """), {**_sync_setting_params(identity), "id": uuid4().hex,
           "value": json.dumps(state, sort_keys=True, separators=(",", ":"))})


def _proof_time(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def _last_successful_sync(conn, identity, state, run):
    previous = _proof_time(state.get("last_success_at"))
    scan = _proof_time(state.get("scan_completed_at"))
    # Old scans have no recorded completion timestamp. Do not invent one
    # from purchase dates, upload dates, or the time this read is performed.
    if not run or not run["scan_complete"] or state.get("run_id") != run["run_id"] or scan is None:
        return previous
    progress = _read_personal_run_progress(conn, identity, run, include_finished_at=True)
    if not progress["queue_completed"] or not progress["completion_times_proven"]:
        return previous
    candidate = max(scan, progress["last_queue_finished_at"] or scan)
    return max(candidate, previous) if previous is not None else candidate


def begin_personal_history(engine, household_id, user_id, provider, *, from_date=None, to_date=None):
    today = datetime.now(ZoneInfo("Europe/Amsterdam")).date()
    # Until a provider-specific purchase checkpoint is proven, deliberately
    # rescan the canonical initial range. Another member's dates never apply.
    manual = from_date is not None or to_date is not None
    if manual and (not isinstance(from_date, date) or not isinstance(to_date, date)
                   or from_date > to_date or to_date > today):
        raise ValueError("Ongeldige persoonlijke winkelimportperiode")
    first = from_date if manual else date(today.year - 1, 1, 1)
    last = to_date if manual else today
    run_id = str(uuid4())
    with engine.begin() as conn:
        params = _identity(conn, household_id, user_id, provider)
        if manual:
            from app.services.store_onboarding_progress_service import read_store_onboarding
            if read_store_onboarding(conn, household_id, user_id=user_id).get("pending"):
                raise ValueError("Rond de eerste persoonlijke winkelonboarding af of sla deze over.")
        known = {}
        previous = conn.execute(text("""
            SELECT scan_complete,run_id,queue_ids FROM personal_retailer_history_runs
            WHERE household_id=:household_id AND user_id=:user_id AND provider=:provider
            FOR UPDATE
        """), params).mappings().first()
        if provider == "lidl":
            if previous is not None:
                if previous["scan_complete"]:
                    # Preserve the exact completed scan until its durable queue is
                    # reconciled. The existing onboarding resume path follows it.
                    if not _read_personal_run_progress(conn, params, previous)["queue_completed"]:
                        raise ValueError(
                            "De vorige Lidl-scan is ontvangen maar nog niet volledig in Kassa verwerkt. "
                            "Controleer de bestaande import voordat je een nieuwe start."
                        )
                elif not manual:
                    # Only an interrupted automatic scan enables prior receipt hints.
                    # Keep older ACK evidence even if several retry runs receive no
                    # new receipts. The canonical queue remains the only payload store.
                    known = known_lidl_receipts(conn, household_id, user_id=user_id, limit=MAX_RECEIPTS)
        # Preserve the last proven successful sync before replacing a run.
        # This is serialized by the same run lock as completion/ACK writes.
        if previous is not None and previous["scan_complete"]:
            state = _sync_state(conn, params)
            last_success = _last_successful_sync(conn, params, state, previous)
            if last_success is not None:
                _write_sync_state(conn, params, {"last_success_at": last_success.isoformat()})
        row = conn.execute(text("""
            INSERT INTO personal_retailer_history_runs
                (household_id,user_id,provider,run_id,from_date,to_date,scan_complete)
            VALUES (:household_id,:user_id,:provider,:run_id,:first,:last,false)
            ON CONFLICT (household_id,user_id,provider) DO UPDATE SET
                run_id=EXCLUDED.run_id,
                from_date=CASE WHEN :manual THEN EXCLUDED.from_date
                    ELSE LEAST(personal_retailer_history_runs.from_date,EXCLUDED.from_date) END,
                to_date=EXCLUDED.to_date,scan_complete=false,queue_ids='[]'
            RETURNING from_date
        """), {**params,"run_id":run_id,"first":first,"last":last,"manual":manual}).scalar_one()
    return {"run_id":run_id,"from_date":row.isoformat(),"to_date":last.isoformat(),
            "scan_complete":False,"known_receipts":known}


def require_open_personal_history_run(conn, household_id, user_id, provider, run_id):
    """Lock the exact authenticated run before any receipt or ACK is staged."""
    try:
        if str(UUID(run_id)) != run_id:
            raise ValueError()
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Ongeldige persoonlijke winkelimportidentiteit") from exc
    params = _identity(conn, household_id, user_id, provider)
    row = conn.execute(text("""
        SELECT run_id,from_date,to_date,scan_complete FROM personal_retailer_history_runs
        WHERE household_id=:household_id AND user_id=:user_id AND provider=:provider
        FOR UPDATE
    """), params).mappings().first()
    if not row or row["run_id"] != run_id or row["scan_complete"]:
        raise ValueError("Persoonlijke winkelimport is verlopen")
    return {**params, "run_id": run_id}, row


def record_personal_queue(conn, owner, queue_id):
    """Attach an ACK to the previously locked exact run in this transaction."""
    # The canonical receipt can already belong to this shared household.
    conn.execute(text("""
        INSERT INTO personal_retailer_history_queue
          (household_id,user_id,provider,run_id,queue_id)
        VALUES (:household_id,:user_id,:provider,:run_id,:queue_id)
        ON CONFLICT DO NOTHING
    """), {**owner, "queue_id": queue_id})


def acknowledge_known_lidl_receipt(
    engine, household_id, user_id, *, run_id, receipt_id, queue_id,
):
    """Confirm an observed known receipt on the exact new personal run.

    Recheck durable ownership and unambiguous identity while the run is locked.
    Never attach the entire previous scan, trust a client queue ID, or stage a
    second payload. Missing/changed evidence falls back to the normal detail read.
    """
    if not re.fullmatch(r"[0-9]{8,40}", str(receipt_id or "")):
        raise ValueError("Ongeldig Lidl-bonnummer")
    try:
        if str(UUID(queue_id)) != queue_id:
            raise ValueError()
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Ongeldige Lidl-wachtrijidentiteit") from exc
    with engine.begin() as conn:
        owner, _ = require_open_personal_history_run(
            conn, household_id, user_id, "lidl", run_id,
        )
        known = known_lidl_receipts(
            conn, household_id, user_id=user_id, receipt_id=receipt_id, limit=MAX_RECEIPTS,
        )
        if known.get(receipt_id) != queue_id:
            return {"known": False, "queue_id": None}
        record_personal_queue(conn, owner, queue_id)
    return {"known": True, "queue_id": queue_id}


def read_lidl_receipt_ack(engine, household_id, user_id, *, run_id, receipt_id,
                          queue_id=None, envelope=None):
    """Read committed evidence for the exact open personal run, without staging.

    A new source must match the original staging digest; a known source must
    match its previously selected queue UUID. An absent row is not a failure
    or proof that the original request did not commit later.
    """
    if not re.fullmatch(r"[0-9]{8,40}", str(receipt_id or "")):
        raise ValueError("Ongeldig Lidl-bonnummer")
    if (queue_id is None) == (envelope is None):
        raise ValueError("Exact Lidl-ontvangstbewijs vereist")
    try:
        if str(UUID(run_id)) != run_id or (queue_id is not None and str(UUID(queue_id)) != queue_id):
            raise ValueError()
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Ongeldige Lidl-importidentiteit") from exc
    if envelope is not None:
        if envelope.provider != "lidl" or envelope.external_receipt_id != receipt_id:
            raise ValueError("Lidl-bronidentiteit komt niet overeen")
        _, digest = _checked_receipt(envelope)
        selector = "AND q.payload_sha256=:digest"
    else:
        digest = None
        selector = "AND q.id=:queue_id"
    with engine.connect() as conn:
        identity = _identity(conn, household_id, user_id, "lidl")
        row = conn.execute(text(f"""
            SELECT q.id,q.status
            FROM personal_retailer_history_runs r
            JOIN personal_retailer_history_queue a ON a.household_id=r.household_id
              AND a.user_id=r.user_id AND a.provider=r.provider AND a.run_id=r.run_id
            JOIN retailer_import_queue q ON q.id=a.queue_id
              AND q.household_id=a.household_id AND q.provider=a.provider
            WHERE r.household_id=:household_id AND r.user_id=:user_id
              AND r.provider=:provider AND r.run_id=:run_id AND r.scan_complete=false
              AND q.external_receipt_id=:receipt_id
              AND q.status IN ('pending','processing','completed','review_required')
              {selector}
        """), {**identity, "run_id": run_id, "receipt_id": receipt_id,
               "queue_id": queue_id, "digest": digest}).mappings().first()
        if row is None:
            return {"item": None}
        return {"item": {"queue_id": str(row["id"]), "status": str(row["status"])}}


def complete_personal_history(engine, household_id, user_id, provider, *, run_id, queue_ids, from_date=None, to_date=None):
    try:
        if str(UUID(run_id)) != run_id:
            raise ValueError()
        ids = [str(UUID(value)) for value in queue_ids]
    except (ValueError,TypeError,AttributeError) as exc:
        raise ValueError("Ongeldige persoonlijke winkelimportidentiteit") from exc
    if len(ids) != len(set(ids)) or len(ids)>MAX_RECEIPTS:
        raise ValueError("Dubbele of te veel winkelbonnen")
    with engine.begin() as conn:
        params, row = require_open_personal_history_run(conn, household_id, user_id, provider, run_id)
        if provider=="lidl" and (row["from_date"],row["to_date"])!=(from_date,to_date):
            raise ValueError("Persoonlijke Lidl-importperiode komt niet overeen")
        acknowledged = conn.execute(text("""
            SELECT q.id,q.status FROM personal_retailer_history_queue a
            JOIN retailer_import_queue q ON q.id=a.queue_id AND q.household_id=a.household_id
              AND q.provider=a.provider
            WHERE a.household_id=:household_id AND a.user_id=:user_id
              AND a.provider=:provider AND a.run_id=:run_id
        """),{**params,"run_id":run_id}).mappings().all()
        if {str(item["id"]) for item in acknowledged} != set(ids) or any(
            item["status"] not in {"pending","processing","completed","review_required"} for item in acknowledged
        ):
            raise ValueError("Niet alle persoonlijke winkelbonnen zijn veilig ontvangen")
        conn.execute(text("""
            UPDATE personal_retailer_history_runs SET scan_complete=true,queue_ids=:ids
            WHERE household_id=:household_id AND user_id=:user_id AND provider=:provider AND run_id=:run_id
        """),{**params,"run_id":run_id,"ids":json.dumps(ids)})
        state = _sync_state(conn, params)
        # Recorded atomically with the exact accepted scan manifest, including
        # empty scans and scans containing exclusively already-known receipts.
        _write_sync_state(conn, params, {
            "last_success_at": state.get("last_success_at"),
            "run_id": run_id,
            "scan_completed_at": datetime.now(timezone.utc).isoformat(),
        })
    return {"run_id":run_id,"scan_complete":True,"queue_completed":all(item["status"]=="completed" for item in acknowledged),
            "staged_receipts":len(ids),"message":"De persoonlijke historie is gecontroleerd; ontvangen bonnen worden in Kassa verwerkt."}



def read_personal_history_progress(conn, household_id, user_id, provider):
    """Report only the current authenticated member's acknowledged receipts."""
    identity = _identity(conn, household_id, user_id, provider)
    run = conn.execute(text("""
        SELECT run_id, scan_complete, queue_ids FROM personal_retailer_history_runs
        WHERE household_id=:household_id AND user_id=:user_id AND provider=:provider
    """), identity).mappings().first()
    if not run:
        return {"available": False, "run_id": None, "scan_complete": False,
                "total": 0, "processed": 0, "review_required": 0,
                "queue_completed": False, "queue_id": None}
    return _read_personal_run_progress(conn, identity, run)


def _read_personal_run_progress(conn, identity, run, *, include_finished_at=False):
    """Single progress authority, also used under the begin transaction's run lock."""
    try:
        ids = json.loads(run["queue_ids"])
    except (ValueError, TypeError) as exc:
        raise ValueError("Ongeldige persoonlijke winkelwachtrij") from exc
    if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
        raise ValueError("Ongeldige persoonlijke winkelwachtrij")
    rows = conn.execute(text("""
        SELECT q.id, q.status, q.finished_at FROM personal_retailer_history_queue a
        JOIN retailer_import_queue q ON q.id=a.queue_id
          AND q.household_id=a.household_id AND q.provider=a.provider
        WHERE a.household_id=:household_id AND a.user_id=:user_id
          AND a.provider=:provider AND a.run_id=:run_id
    """), {**identity, "run_id": run["run_id"]}).mappings().all()
    statuses = {str(item["id"]): item["status"] for item in rows}
    if identity["provider"] == "lidl" and not run["scan_complete"]:
        # queue_ids is the final scan manifest, not an in-flight counter.
        # Report committed ACKs for this exact run even after a lost response.
        # This count is received-so-far, not the expected retailer scan total.
        ids = list(statuses)
    processed = sum(statuses.get(queue_id) == "completed" for queue_id in ids)
    review = sum(statuses.get(queue_id) == "review_required" for queue_id in ids)
    complete = bool(run["scan_complete"] and len(ids) == len(set(ids))
                    and set(statuses) == set(ids) and processed == len(ids))
    result = {"available": True, "run_id": run["run_id"], "scan_complete": bool(run["scan_complete"]),
              "total": len(ids), "processed": processed, "review_required": review,
              "queue_completed": complete, "queue_id": ids[0] if complete and ids else None}
    if include_finished_at:
        times = [_proof_time(item.get("finished_at")) for item in rows]
        result["completion_times_proven"] = complete and all(value is not None for value in times)
        result["last_queue_finished_at"] = max(times, default=None) if result["completion_times_proven"] else None
    return result


def personal_history_sync_dates(engine, household_id, user_id):
    """Actual successful synchronization dates, read-only and personal.

    Purchase dates are separately retained for the inclusive import window.
    The existing worker's finished_at is the completion authority; no new
    queue/worker and no writes on status reads.
    """
    result = {"jumbo": None, "lidl": None}
    with engine.connect() as conn:
        for provider in result:
            identity = _identity(conn, household_id, user_id, provider)
            state = _sync_state(conn, identity)
            run = conn.execute(text("""
                SELECT run_id, scan_complete, queue_ids FROM personal_retailer_history_runs
                WHERE household_id=:household_id AND user_id=:user_id AND provider=:provider
            """), identity).mappings().first()
            stamp = _last_successful_sync(conn, identity, state, run)
            if stamp is not None:
                result[provider] = stamp.astimezone(ZoneInfo("Europe/Amsterdam")).date().isoformat()
    return result


def personal_history_dates(engine, household_id, user_id):
    """Personal inclusive PURCHASE checkpoints, never synchronization dates."""
    result = {"jumbo": None, "lidl": None}
    with engine.connect() as conn:
        for provider in result:
            params = _identity(conn, household_id, user_id, provider)
            value = conn.execute(text("""
                SELECT MAX(CAST(rt.purchase_at AS date))
                FROM personal_retailer_history_queue a
                JOIN retailer_import_queue q ON q.id=a.queue_id
                  AND q.household_id=a.household_id AND q.provider=a.provider
                JOIN receipt_tables rt ON rt.raw_receipt_id=q.raw_receipt_id
                  AND rt.household_id=a.household_id AND rt.deleted_at IS NULL
                WHERE a.household_id=:household_id AND a.user_id=:user_id
                  AND a.provider=:provider AND q.status='completed'
                  AND rt.purchase_at IS NOT NULL
                  AND LOWER(TRIM(COALESCE(rt.purchase_at_source, ''))) <> 'import_default'
                  AND LOWER(TRIM(COALESCE(rt.parse_status, ''))) IN ('parsed', 'approved')
            """), params).scalar_one_or_none()
            result[provider] = value.isoformat() if value is not None else None
    return result

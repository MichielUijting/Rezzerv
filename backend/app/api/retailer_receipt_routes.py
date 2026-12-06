"""Household-scoped API for structured digital retailer receipts."""

from __future__ import annotations

import os
from pathlib import Path
from datetime import date
from typing import Optional

import httpx
from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db import engine
from app.api.receipt_ah_oauth_proxy_routes import (
    build_ah_oauth_launch_url,
    ah_oauth_attempt_status,
    create_ah_oauth_flow,
)
from app.integrations.retailer_receipts import (
    SUPPORTED_RETAILER_PROVIDERS,
    RetailerReceiptEnvelope,
)
from app.services.ah_receipt_background_sync import ah_household_sync_lock
from app.services.ah_import_outcomes import try_save_ah_outcome, read_ah_outcome
from app.services.ah_receipt_sync_service import (
    connect_ah_account,
    count_pending_ah_receipts,
    disconnect_ah_account,
    sync_ah_receipts,
)
from app.services.household_context_adapter import household_context_from_runtime_context
from app.services.retailer_account_secure_store import ah_session_status
from app.integrations.picnic_auth_protocol import PicnicAuthClient, PicnicAuthError
from app.integrations.picnic_http_transport import PicnicHttpTransport
from app.integrations.picnic_readonly_probe import PicnicReadOnlyProbe, PicnicReadOnlyContractError
from app.services.picnic_account_secure_store import (
    picnic_status, save_picnic_auth, get_picnic_auth, delete_picnic_auth, reserve_picnic_sms_request,
)

from app.services.retailer_receipt_import_service import import_retailer_receipt
from app.services.retailer_import_queue import stage_confirmed_receipts
from app.services.personal_retailer_history_service import begin_personal_history, complete_personal_history, personal_history_dates, read_personal_history_progress
from app.services.retailer_receipt_import_dates import latest_retailer_import_dates
from app.services.jumbo_history_import_service import (
    begin_jumbo_history, complete_jumbo_history,
)
from app.services.lidl_browser_import_service import (
    begin_lidl_browser_import, complete_lidl_browser_import,
)
from app.services.retailer_history_progress import (
    load_retailer_history_progress,
    load_retailer_history_evidence,
)
from app.services.lidl_import_window_service import get_window, save_window, complete_import
from app.api.household_profile_routes import _context_and_membership
from app.services.authorization_foundation_service import evaluate_household_permission
from app.services.authorization_membership_service import resolve_effective_household_role

router = APIRouter(prefix="/api/receipts/retailers", tags=["receipts-retailers"])

RECEIPT_STORAGE_ROOT = Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT", "/app/data/retailer-receipts/raw"))


class LidlImportWindowRequest(BaseModel):
    from_date: date | None = None
    to_date: date | None = None


@router.get("/lidl/import-window")
def get_lidl_import_window(
    automatic: bool = Query(default=False), authorization: Optional[str] = Header(None),
):
    # Permission to edit household settings is not the same thing as ownership
    # of the active retailer account. Keep the two signals separate.
    household_id, personal_scope = _ah_account_scope(authorization)
    with engine.connect() as conn:
        context, membership_id = _context_and_membership(conn)
        decision = evaluate_household_permission(
            conn, household_id=str(context.active_household_id),
            membership_id=membership_id, permission_key="household_settings.manage",
        )
    return {
        **get_window(engine, household_id, force_automatic=automatic),
        "can_manage": bool(decision.allowed),
        "personal_import": bool(personal_scope),
    }


@router.put("/lidl/import-window")
def update_lidl_import_window(payload: LidlImportWindowRequest):
    with engine.connect() as conn:
        context, membership_id = _context_and_membership(conn)
        decision = evaluate_household_permission(
            conn, household_id=str(context.active_household_id),
            membership_id=membership_id, permission_key="household_settings.manage",
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail="Alleen een bevoegde beheerder kan de Lidl-importperiode wijzigen.")
    try:
        return {**save_window(engine, str(context.active_household_id), payload.from_date, payload.to_date), "can_manage": True}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class LidlImportCompleteRequest(BaseModel):
    from_date: date
    to_date: date
    last_imported_date: date | None = None


@router.post("/lidl/complete")
def complete_lidl_import(payload: LidlImportCompleteRequest, authorization: Optional[str] = Header(None)):
    household_id, personal_scope = _ah_account_scope(authorization)
    if personal_scope:
        # This compatibility route advances a shared household import checkpoint.
        # Personal Lidl runs must use /lidl/history/complete instead.
        raise HTTPException(status_code=403, detail="Gebruik de persoonlijke Lidl-importafronding.")
    try:
        return complete_import(
            engine, household_id,
            payload.last_imported_date, payload.from_date, payload.to_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class AHConnectRequest(BaseModel):
    code_or_redirect: str = Field(min_length=1, max_length=4096)


class AHSyncRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    full_history: bool = False


def _authorized_household_id(authorization: str | None) -> str:
    from app.main import require_household_context

    runtime_context = require_household_context(authorization)
    household_context = household_context_from_runtime_context(runtime_context)
    return household_context.active_household_id


def _check_expected_retailer_context(
    runtime_context: dict, expected_user: str | None, expected_household: str | None,
) -> str:
    """Only a backend-confirmed matching user/household may accept a bound import.

    This is an extra context-match check, never a replacement for authentication.
    Legacy browser and Lidl clients which send neither header keep the existing
    authorization route. Partial headers and mismatches fail closed.
    """
    actual_household = str(runtime_context.get("active_household_id") or "").strip()
    if expected_user is None and expected_household is None:
        return actual_household
    actual_user = str(runtime_context.get("user_id") or "").strip()
    if (
        not expected_user or not expected_household
        or len(expected_user) > 128 or len(expected_household) > 128
        or expected_user != actual_user or expected_household != actual_household
    ):
        raise HTTPException(
            status_code=409,
            detail="Inhuis-gebruiker of huishouden is veranderd; winkelimport veilig gestopt.",
        )
    return actual_household


def _import_bound_household_id(
    authorization: str | None, expected_user: str | None, expected_household: str | None,
) -> str:
    from app.main import require_household_context

    runtime_context = require_household_context(authorization)
    household_context = household_context_from_runtime_context(runtime_context)
    _check_expected_retailer_context(runtime_context, expected_user, expected_household)
    # The authorized household remains the backend-derived authority.
    return household_context.active_household_id


@router.get("/history-progress")
def get_retailer_history_progress(authorization: Optional[str] = Header(None)):
    """Shared receipt history but never another member's import queue status."""
    household_id, scope = _ah_account_scope(authorization)
    return load_retailer_history_progress(engine, household_id=household_id, **scope)


@router.post("/history-recalculate")
def request_historical_stock_recalculation(authorization: Optional[str] = Header(None)):
    """Wake only the established maintenance-admitted, idempotent worker.

    This request never accepts receipt, article or household identifiers from
    the browser, runs no inventory writes itself, and does not claim that a
    recalculation finished. Existing stored receipts are reused in place.
    """
    household_id = _authorized_household_id(authorization)
    with engine.connect() as conn:
        context, membership_id = _context_and_membership(conn)
        if str(context.active_household_id) != str(household_id):
            raise HTTPException(status_code=403, detail="Actief huishouden komt niet overeen.")
        decision = evaluate_household_permission(
            conn, household_id=household_id, membership_id=membership_id,
            permission_key="household_settings.manage",
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail="Alleen een huishoudbeheerder kan de historische controle aanvragen.")
        from app.services.receipt_historical_import_policy import read_household_cutover
        if read_household_cutover(conn, household_id) is None:
            raise HTTPException(status_code=409, detail="Dit huishouden heeft geen historische datumgrens.")
    from app.services.article_recognition_background_worker import signal_receipt_committed
    signal_receipt_committed()
    return {
        "queued": True,
        "completed": False,
        "message": "Historische bonnen worden opnieuw gecontroleerd door de bestaande achtergrondverwerking.",
    }


@router.get("/history-evidence")
def get_retailer_history_evidence(
    provider: str,
    authorization: Optional[str] = Header(None),
):
    """Minimal receipt provenance for the authorized active household only."""
    household_id = _authorized_household_id(authorization)
    if provider not in {"ah", "lidl", "jumbo"}:
        raise HTTPException(status_code=400, detail="Winkel niet ondersteund")
    return load_retailer_history_evidence(
        engine, household_id=household_id, provider=provider,
    )


@router.get("/last-updated")
def get_retailer_import_dates(authorization: Optional[str] = Header(None)):
    household_id, scope = _ah_account_scope(authorization)
    if scope:
        return {"dates": personal_history_dates(engine, household_id, scope["user_id"])}
    return {"dates": latest_retailer_import_dates(engine, household_id=household_id)}


@router.get("/personal-history/progress")
def get_personal_history_progress(provider: str = Query(...), authorization: Optional[str] = Header(None)):
    """Read-only processing evidence scoped to the logged-in member and active household."""
    if provider not in {"jumbo", "lidl"}:
        raise HTTPException(status_code=422, detail="Ongeldige winkel")
    household_id, scope = _ah_account_scope(authorization)
    if not scope:
        raise HTTPException(status_code=403, detail="Persoonlijke winkelimport vereist")
    with engine.connect() as conn:
        return read_personal_history_progress(conn, household_id, scope["user_id"], provider)


class JumboHistoryCompleteRequest(BaseModel):
    run_id: str = Field(min_length=36, max_length=36)
    queue_ids: list[str] = Field(default_factory=list, max_length=2000)


@router.post("/jumbo/history/begin")
def begin_jumbo_history_import(
    authorization: Optional[str] = Header(None),
    x_inhuis_expected_user: str | None = Header(default=None),
    x_inhuis_expected_household: str | None = Header(default=None),
):
    household_id = _import_bound_household_id(authorization, x_inhuis_expected_user, x_inhuis_expected_household)
    try:
        _, scope = _ah_account_scope(authorization)
        if scope:
            return begin_personal_history(engine, household_id, scope["user_id"], "jumbo")
        return begin_jumbo_history(engine, household_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/jumbo/history/complete")
def complete_jumbo_history_import(
    payload: JumboHistoryCompleteRequest,
    authorization: Optional[str] = Header(None),
    x_inhuis_expected_user: str | None = Header(default=None),
    x_inhuis_expected_household: str | None = Header(default=None),
):
    household_id = _import_bound_household_id(authorization, x_inhuis_expected_user, x_inhuis_expected_household)
    try:
        _, scope = _ah_account_scope(authorization)
        if scope:
            return complete_personal_history(engine, household_id, scope["user_id"], "jumbo",
                run_id=payload.run_id, queue_ids=payload.queue_ids,)
        return complete_jumbo_history(
            engine, household_id, run_id=payload.run_id, queue_ids=payload.queue_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class LidlBrowserCompleteRequest(BaseModel):
    run_id: str = Field(min_length=36, max_length=36)
    queue_ids: list[str] = Field(default_factory=list, max_length=2000)
    from_date: date
    to_date: date


@router.post("/lidl/history/begin")
def begin_lidl_browser_history(
    authorization: Optional[str] = Header(None),
    x_inhuis_expected_user: str | None = Header(default=None),
    x_inhuis_expected_household: str | None = Header(default=None),
):
    household_id = _import_bound_household_id(authorization, x_inhuis_expected_user, x_inhuis_expected_household)
    try:
        # The browser must use the automatic historical range during onboarding.
        _, scope = _ah_account_scope(authorization)
        if scope:
            return begin_personal_history(engine, household_id, scope["user_id"], "lidl")
        return begin_lidl_browser_import(engine, household_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/lidl/history/complete")
def complete_lidl_browser_history(
    payload: LidlBrowserCompleteRequest,
    authorization: Optional[str] = Header(None),
    x_inhuis_expected_user: str | None = Header(default=None),
    x_inhuis_expected_household: str | None = Header(default=None),
):
    household_id = _import_bound_household_id(authorization, x_inhuis_expected_user, x_inhuis_expected_household)
    try:
        _, scope = _ah_account_scope(authorization)
        if scope:
            return complete_personal_history(engine, household_id, scope["user_id"], "lidl",
                run_id=payload.run_id, queue_ids=payload.queue_ids, from_date=payload.from_date, to_date=payload.to_date,)
        return complete_lidl_browser_import(
            engine, household_id, run_id=payload.run_id,
            queue_ids=payload.queue_ids, from_date=payload.from_date,
            to_date=payload.to_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/providers")
def list_retailer_receipt_providers(
    authorization: Optional[str] = Header(None),
):
    _authorized_household_id(authorization)
    return {
        "providers": [
            {
                "code": code,
                "supports_structured_import": code != "picnic",
                "account_connection": (
                    "experimental_encrypted" if code == "picnic"
                    else "persistent_encrypted" if code == "ah"
                    else "browser_assisted" if code == "lidl"
                    else "not_configured"
                ),
            }
            for code in SUPPORTED_RETAILER_PROVIDERS
        ],
        "credential_storage": True,
    }


@router.post("/import")
def import_structured_retailer_receipt(
    payload: RetailerReceiptEnvelope,
    authorization: Optional[str] = Header(None),
):
    household_id = _authorized_household_id(authorization)
    try:
        return import_retailer_receipt(
            engine,
            RECEIPT_STORAGE_ROOT,
            household_id=household_id,
            envelope=payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/import-queue")
def stage_structured_retailer_receipts(
    payload: list[RetailerReceiptEnvelope],
    authorization: Optional[str] = Header(None),
    x_inhuis_expected_user: str | None = Header(default=None),
    x_inhuis_expected_household: str | None = Header(default=None),
):
    """Durably accept confirmed receipts; does NOT claim Kassa completion."""
    household_id = _import_bound_household_id(authorization, x_inhuis_expected_user, x_inhuis_expected_household)
    try:
        _, scope = _ah_account_scope(authorization)
        rows = stage_confirmed_receipts(
            engine, household_id=household_id, envelopes=payload, **scope,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"received": len(rows), "items": rows, "import_completed": False}


@router.get("/import-queue/status")
def get_structured_retailer_receipt_queue_status(
    ids: str = Query(min_length=36, max_length=400),
    authorization: Optional[str] = Header(None),
):
    """Read only the caller's household queue entries; never reveal payloads."""
    from uuid import UUID
    from sqlalchemy import text

    household_id, scope = _ah_account_scope(authorization)
    candidates = ids.split(",")
    if not 1 <= len(candidates) <= 10:
        raise HTTPException(status_code=422, detail="Ongeldige bonnenbatch")
    try:
        normalized = [str(UUID(value)) for value in candidates]
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail="Ongeldige bonidentiteit") from exc
    if len(set(normalized)) != len(normalized):
        raise HTTPException(status_code=422, detail="Dubbele bonidentiteit")
    with engine.connect() as conn:
        # Dynamic input *values* are bound, never interpolated into SQL.
        placeholders = ",".join(f":q{i}" for i in range(len(normalized)))
        # Shared receipt processing remains household-wide, but a regular
        # member's personal retailer import status is never exposed to a
        # different member merely because a queue UUID is known.
        personal_owner = """
          AND EXISTS (
            SELECT 1 FROM personal_retailer_history_queue owner
            WHERE owner.household_id = retailer_import_queue.household_id
              AND owner.provider = retailer_import_queue.provider
              AND owner.queue_id = retailer_import_queue.id
              AND owner.user_id = :user_id
          )
        """ if scope else ""
        result = conn.execute(text(f"""
            SELECT id,provider,status,raw_receipt_id,last_error_code
            FROM retailer_import_queue
            WHERE household_id=:household_id AND id IN ({placeholders})
            {personal_owner}
        """), {"household_id": household_id,
               **({"user_id": scope["user_id"]} if scope else {}),
               **{f"q{i}": value for i, value in enumerate(normalized)}}).mappings().all()
    return {"items": [dict(row) for row in result]}


def _ah_account_scope(authorization: str | None) -> tuple[str, dict]:
    """Select an authenticated person's own store scope across role changes.

    A legacy household-wide AH credential is used only by an authorized admin
    with no pre-existing personal retailer identity; it is never handed out to
    a member simply because someone granted a settings permission.
    """
    from sqlalchemy import text
    from app.main import require_household_context
    from app.services.store_onboarding_progress_service import read_store_onboarding

    runtime = require_household_context(authorization)
    household_id = household_context_from_runtime_context(runtime).active_household_id
    with engine.connect() as conn:
        context, membership_id = _context_and_membership(conn)
        if str(context.active_household_id) != str(household_id):
            raise HTTPException(status_code=403, detail="Ongeldige winkelcontext")
        user_id = str(context.user_id or "").strip()
        if not user_id or context.context_type != "regular":
            raise HTTPException(status_code=403, detail="Regulier gebruikersaccount vereist")
        # Authorize from the active canonical membership, never a presentation
        # role in the runtime payload. Non-admin members own their connections,
        # even when an unrelated settings permission has been granted.
        role_key = resolve_effective_household_role(
            conn, household_id=str(household_id), membership_id=membership_id,
        )
        if role_key in {"household.member", "household.advanced_member"}:
            return household_id, {"user_id": user_id}
        if role_key != "household.admin":
            raise HTTPException(status_code=403, detail="Regulier huishoudlid vereist")
        decision = evaluate_household_permission(
            conn, household_id=str(household_id), membership_id=membership_id,
            permission_key="household_settings.manage",
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail="Winkelbeheerrechten ontbreken")
        # A promoted member retains existing personal connections and import
        # runs. No legacy administrator credential is silently assigned to them.
        onboarded = read_store_onboarding(conn, str(household_id), user_id=user_id)
        if onboarded.get("available") or conn.execute(text("""
            SELECT 1 WHERE EXISTS (
                SELECT 1 FROM personal_retailer_account_credentials
                WHERE household_id=:household_id AND user_id=:user_id
            ) OR EXISTS (
                SELECT 1 FROM personal_retailer_history_runs
                WHERE household_id=:household_id AND user_id=:user_id
            )
        """), {"household_id": str(household_id), "user_id": user_id}).scalar_one_or_none():
            return household_id, {"user_id": user_id}
    return household_id, {}


@router.get("/ah/connect")
def start_ah_account_connection(
    request: Request,
    return_to: str | None = Query(default=None, max_length=2048),
    onboarding: bool = Query(default=False),
    authorization: Optional[str] = Header(None),
):
    household_id, scope = _ah_account_scope(authorization)
    flow = create_ah_oauth_flow(
        request,
        household_id=household_id,
        return_to=return_to,
        onboarding=onboarding,
        **scope,
    )
    return {
        **ah_session_status(engine, household_id, **scope),
        "login_url": build_ah_oauth_launch_url(flow),
        "attempt_id": flow.attempt_id,
        "redirect_uri": "automatic",
        "expires_at": flow.expires_at.isoformat(),
        "instructions": (
            "Open de AH-login en rond de aanmelding af. "
            "Inhuis ontvangt de AH-callback automatisch en slaat de koppeling versleuteld op."
        ),
    }


@router.post("/ah/connect")
def complete_ah_account_connection(
    payload: AHConnectRequest,
    authorization: Optional[str] = Header(None),
):
    household_id, scope = _ah_account_scope(authorization)
    try:
        return connect_ah_account(
            engine,
            household_id=household_id,
            code_or_redirect=payload.code_or_redirect,
            **scope,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Albert Heijn-login kon niet worden voltooid") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/ah/status")
def get_ah_account_status(
    authorization: Optional[str] = Header(None),
    attempt_id: str | None = Query(default=None, max_length=36),
):
    household_id, scope = _ah_account_scope(authorization)
    status = ah_session_status(engine, household_id, **scope)
    if scope.get("user_id"):
        from app.services.store_onboarding_progress_service import personal_ah_sync_confirmed
        with engine.connect() as conn:
            status["full_history_confirmed"] = personal_ah_sync_confirmed(conn, household_id, scope["user_id"])
    if isinstance(attempt_id, str):
        status["attempt_status"] = ah_oauth_attempt_status(household_id, attempt_id, **scope)
    return status


@router.delete("/ah/connect")
def remove_ah_account_connection(
    authorization: Optional[str] = Header(None),
):
    household_id, scope = _ah_account_scope(authorization)
    return disconnect_ah_account(engine, household_id=household_id, **scope)



def _authorized_picnic_manager(authorization: str | None) -> str:
    household_id = _authorized_household_id(authorization)
    with engine.connect() as conn:
        context, membership_id = _context_and_membership(conn)
        if str(context.active_household_id) != str(household_id):
            raise HTTPException(status_code=403, detail="Huishouden komt niet overeen.")
        decision = evaluate_household_permission(
            conn, household_id=str(household_id), membership_id=membership_id,
            permission_key="household_settings.manage",
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail="Alleen een bevoegde beheerder mag Picnic koppelen.")
    return household_id


class PicnicLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class PicnicSmsRequest(BaseModel):
    code: str = Field(min_length=4, max_length=10)


@router.get("/picnic/status")
def get_picnic_account_status(authorization: Optional[str] = Header(None)):
    household_id = _authorized_household_id(authorization)
    return picnic_status(engine, household_id)


@router.post("/picnic/connect")
def connect_picnic_account(
    payload: PicnicLoginRequest,
    authorization: Optional[str] = Header(None),
):
    household_id = _authorized_picnic_manager(authorization)
    transport = PicnicHttpTransport()
    try:
        result = PicnicAuthClient(transport.send).login(payload.username, payload.password)
        save_picnic_auth(engine, household_id, result.auth_key, pending_2fa=result.requires_2fa)
        return picnic_status(engine, household_id)
    except PicnicAuthError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    finally:
        transport.close()


@router.post("/picnic/request-sms")
def request_picnic_sms(authorization: Optional[str] = Header(None)):
    household_id = _authorized_picnic_manager(authorization)
    try:
        reserved_token = reserve_picnic_sms_request(engine, household_id)
    except ValueError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    transport = PicnicHttpTransport()
    try:
        PicnicAuthClient(transport.send).request_sms(reserved_token)
        return {"verification_required": True, "sms_requested": True}
    except PicnicAuthError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    finally:
        transport.close()


@router.post("/picnic/verify-sms")
def verify_picnic_sms(
    payload: PicnicSmsRequest,
    authorization: Optional[str] = Header(None),
):
    household_id = _authorized_picnic_manager(authorization)
    auth = get_picnic_auth(engine, household_id)
    if not auth or not auth["pending_2fa"]:
        raise HTTPException(status_code=409, detail="Geen Picnic-sms-verificatie actief.")
    transport = PicnicHttpTransport()
    try:
        verified_key = PicnicAuthClient(transport.send).verify_sms(auth["auth_key"], payload.code)
        save_picnic_auth(engine, household_id, verified_key, pending_2fa=False)
        return picnic_status(engine, household_id)
    except PicnicAuthError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    finally:
        transport.close()


@router.delete("/picnic/connect")
def disconnect_picnic_account(authorization: Optional[str] = Header(None)):
    household_id = _authorized_picnic_manager(authorization)
    delete_picnic_auth(engine, household_id)
    return picnic_status(engine, household_id)


@router.get("/picnic/deliveries")
def list_picnic_deliveries(authorization: Optional[str] = Header(None)):
    household_id = _authorized_household_id(authorization)
    auth = get_picnic_auth(engine, household_id)
    if not auth or auth["pending_2fa"]:
        raise HTTPException(status_code=409, detail="Picnic-account is niet geverifieerd.")
    transport = PicnicHttpTransport()
    try:
        probe = PicnicReadOnlyProbe(lambda method, path, data: transport.send(method, path, data, auth["auth_key"])[0])
        delivery_rows = probe.list_deliveries()
        return {
            "provider": "picnic",
            "count": len(delivery_rows),
            "deliveries": delivery_rows,
            "read_only": True,
            "receipt_import_enabled": False,
        }
    except (PicnicAuthError, PicnicReadOnlyContractError):
        raise HTTPException(status_code=502, detail="Picnic-bezorggeschiedenis kon niet veilig worden opgehaald.") from None
    finally:
        transport.close()


@router.get("/picnic/deliveries/{delivery_id}")
def preview_picnic_delivery(delivery_id: str, authorization: Optional[str] = Header(None)):
    household_id = _authorized_household_id(authorization)
    auth = get_picnic_auth(engine, household_id)
    if not auth or auth["pending_2fa"]:
        raise HTTPException(status_code=409, detail="Picnic-account is niet geverifieerd.")
    transport = PicnicHttpTransport()
    try:
        probe = PicnicReadOnlyProbe(lambda method, path, data: transport.send(method, path, data, auth["auth_key"])[0])
        return probe.get_delivery_preview(delivery_id)
    except (PicnicAuthError, PicnicReadOnlyContractError):
        raise HTTPException(status_code=502, detail="Picnic-bezorging kon niet veilig worden opgehaald.") from None
    finally:
        transport.close()


@router.get("/pending-summary")
def get_retailer_pending_receipt_summary(
    authorization: Optional[str] = Header(None),
):
    household_id, scope = _ah_account_scope(authorization)
    try:
        ah = count_pending_ah_receipts(
            engine,
            household_id=household_id,
            limit=100,
            **scope,
        )
    except (httpx.HTTPError, ValueError):
        status = ah_session_status(engine, household_id, **scope)
        ah = {
            "provider": "ah",
            "connected": bool(status.get("connected")),
            "count_available": False,
            "pending_downloads": None,
            "receipts_found": None,
        }

    # No connected AH account means zero AH downloads, not an unknown count.
    # Connection failures of a connected account remain explicitly unavailable.
    if not ah.get("connected"):
        ah = {**ah, "pending_downloads": 0, "count_available": True}
    return {
        "pending_downloads": ah.get("pending_downloads"),
        "count_available": bool(ah.get("count_available")),
        "providers": [ah],
        "coverage": "persistent_retailer_connections",
        "browser_assisted_providers": ["lidl", "jumbo"],
    }


@router.get("/ah/import-outcome")
def get_ah_import_outcome(authorization: Optional[str] = Header(None)):
    """Read only the caller's latest persisted AH result, not raw receipt data."""
    household_id, scope = _ah_account_scope(authorization)
    with engine.connect() as conn:
        return {"result": read_ah_outcome(conn, household_id, scope.get("user_id"))}


@router.post("/ah/sync")
def sync_ah_account_receipts(
    payload: AHSyncRequest,
    authorization: Optional[str] = Header(None),
):
    household_id, scope = _ah_account_scope(authorization)
    with ah_household_sync_lock(engine, household_id) as acquired:
        if not acquired:
            return {"provider": "ah", "sync_in_progress": True}
        try:
            result = sync_ah_receipts(
                engine,
                RECEIPT_STORAGE_ROOT,
                household_id=household_id,
                limit=payload.limit,
                **({"full_history": True} if payload.full_history else {}),
                **scope,
            )
        except httpx.HTTPError as exc:
            try_save_ah_outcome(engine, household_id, scope.get("user_id"), failure="sync_unavailable")
            raise HTTPException(status_code=502, detail="Albert Heijn-bonnen konden niet worden opgehaald") from exc
        except ValueError as exc:
            try_save_ah_outcome(engine, household_id, scope.get("user_id"), failure="sync_failed")
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        else:
            saved = try_save_ah_outcome(engine, household_id, scope.get("user_id"), result=result)
            return {**result, "import_outcome_saved": saved}

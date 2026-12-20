"""Superuser-only administration of the central receipt exclusion register."""
from fastapi import APIRouter, HTTPException
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.services.receipt_exclusion_register import (
    ExclusionConflict, ExclusionDecision, current_exclusion_rows, exclusion_history, save_exclusion,
)
from app.services.session_request_context import require_platform_permission_from_session

router = APIRouter(prefix="/receipt-exclusions", tags=["receipt-exclusions"])


def _require_superuser():
    context = require_platform_permission_from_session("platform.external_products.link_existing")
    if (not context.is_platform_superuser or context.context_type != "system"
            or str(context.active_household_id) != "0"):
        raise HTTPException(403, "Alleen een actieve Superuser in systeemcontext mag Uitsluitingen beheren.")
    return context


@router.get("")
def list_rules():
    _require_superuser()
    with engine.begin() as conn:
        return {"items": current_exclusion_rows(conn)}


@router.get("/{rule_id}/history")
def history(rule_id: str):
    _require_superuser()
    with engine.begin() as conn:
        rows = exclusion_history(conn, rule_id)
        if not rows:
            raise HTTPException(404, "Uitsluitingsregel niet gevonden.")
        return {"items": rows}


def _save(payload, rule_id=None):
    actor = _require_superuser()
    try:
        with engine.begin() as conn:
            return save_exclusion(conn, payload, actor_id=str(actor.user_id), rule_id=rule_id)
    except (ExclusionConflict, IntegrityError) as exc:
        raise HTTPException(409, "Uitsluitingsregel conflicteert of is gewijzigd; laad opnieuw.") from exc


@router.post("")
def create_rule(payload: ExclusionDecision):
    return _save(payload)


@router.put("/{rule_id}")
def update_rule(rule_id: str, payload: ExclusionDecision):
    return _save(payload, rule_id)

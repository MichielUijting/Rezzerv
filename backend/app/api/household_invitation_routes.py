from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.services.authorization_membership_service import (
    AuthorizationDeniedError,
    require_household_permission,
)
from app.services.household_invitation_delivery_service import (
    DELIVERY_STATUS_CONFIG_INVALID,
    DELIVERY_STATUS_DISABLED,
    DELIVERY_STATUS_SENT,
    InvitationEmailConfiguration,
    InvitationEmailTransport,
    deliver_created_household_invitation,
    get_household_invitation_with_delivery,
    list_household_invitations_with_delivery,
    resend_household_invitation,
)
from app.services.household_invitation_service import (
    InvitationConflictError,
    InvitationNotFoundError,
    create_household_invitation,
    revoke_household_invitation,
    rotate_household_invitation_link,
)
from app.services.household_invitation_target_policy import (
    InvitationTargetNotAllowedError,
    assert_household_invitation_target_allowed,
)
from app.services.server_session_service import (
    SESSION_COOKIE_NAME,
    membership_active_condition,
    membership_id_expression,
    resolve_server_session,
)


def configured_invitation_base_url() -> str:
    """Return only a configured shareable origin, never a request-derived host."""
    explicit = os.environ.get("REZZERV_INVITATION_BASE_URL", "").strip()
    raw = explicit or os.environ.get("REZZERV_INVITATION_AUTO_BASE_URL", "").strip()
    if not raw or any(char.isspace() or ord(char) < 32 for char in raw) or "\\" in raw:
        return ""
    try:
        url = urlsplit(raw)
        host = (url.hostname or "").rstrip(".").lower()
        port = url.port
        if (
            url.scheme != "https" or not host
            or url.username is not None or url.password is not None
            or url.path not in {"", "/"} or url.query or url.fragment
            or "?" in raw or "#" in raw
            or host == "localhost" or host.startswith("localhost.")
            or host.endswith(".localhost")
            or port == 0
        ):
            return ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if (
                not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)
                or re.fullmatch(r"[0-9.]+", host)
                or host.split(".")[-1].isdigit()
                or host.split(".")[-1].startswith("0x")
            ):
                return ""
        else:
            address = getattr(address, "ipv4_mapped", None) or address
            if address.is_loopback or address.is_unspecified or address.is_link_local or address.is_multicast:
                return ""
        authority = f"[{host}]" if ":" in host else host
        return f"{url.scheme}://{authority}" + (f":{port}" if port is not None else "")
    except ValueError:
        return ""


class HouseholdInvitationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str | None = None
    link_only: bool = False

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = str(value or "").strip().lower()
        if not normalized or "@" not in normalized:
            raise ValueError("Geldig e-mailadres is verplicht")
        local, _, domain = normalized.partition("@")
        if not local or not domain or "." not in domain:
            raise ValueError("Geldig e-mailadres is verplicht")
        return normalized


def _actor_context(conn, request: Request) -> dict[str, str]:
    raw_session_id = request.cookies.get(SESSION_COOKIE_NAME)
    session = resolve_server_session(conn, raw_session_id)
    if session.context_type != "regular" or not session.active_household_id:
        raise HTTPException(
            status_code=403,
            detail="Uitnodigingen zijn alleen beschikbaar vanuit een regulier huishouden",
        )

    membership_columns = {
        str(column.get("name") or "").strip().lower()
        for column in inspect(conn).get_columns("household_memberships")
    }
    if "household_id" not in membership_columns:
        raise HTTPException(status_code=403, detail="Geen geldig huishoudlidmaatschap")
    membership_id_sql = membership_id_expression(conn, membership_alias="hm")
    active_condition = membership_active_condition(conn, membership_alias="hm")

    if "user_email" in membership_columns:
        membership = conn.execute(
            text(
                f"""
                SELECT {membership_id_sql} AS membership_id
                FROM household_memberships hm
                WHERE hm.household_id = :household_id
                  AND lower(trim(hm.user_email)) = :email
                  AND {active_condition}
                LIMIT 1
                """
            ),
            {
                "household_id": str(session.active_household_id),
                "email": str(session.email).strip().lower(),
            },
        ).mappings().first()
    elif "user_id" in membership_columns:
        membership = conn.execute(
            text(
                f"""
                SELECT {membership_id_sql} AS membership_id
                FROM household_memberships hm
                WHERE hm.household_id = :household_id
                  AND hm.user_id = :user_id
                  AND {active_condition}
                LIMIT 1
                """
            ),
            {
                "household_id": str(session.active_household_id),
                "user_id": str(session.user_id),
            },
        ).mappings().first()
    else:
        membership = None

    if not membership or not str(membership.get("membership_id") or "").strip():
        raise HTTPException(status_code=403, detail="Geen geldig huishoudlidmaatschap")

    return {
        "user_id": str(session.user_id),
        "email": str(session.email).strip().lower(),
        "household_id": str(session.active_household_id),
        "membership_id": str(membership["membership_id"]),
    }


def _require_invitation_management(conn, context: dict[str, str]) -> None:
    try:
        require_household_permission(
            conn,
            household_id=context["household_id"],
            membership_id=context["membership_id"],
            permission_key="members.manage",
        )
    except AuthorizationDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "authorization_denied",
                "permission_key": exc.decision.permission_key,
                "reason": exc.decision.reason,
            },
        ) from exc


def create_household_invitation_router(
    engine: Engine,
    *,
    email_configuration: InvitationEmailConfiguration | None = None,
    email_transport: InvitationEmailTransport | None = None,
) -> APIRouter:
    router = APIRouter(tags=["household-invitations"])

    @router.post("/api/household/invitations", status_code=status.HTTP_201_CREATED)
    def create_invitation(payload: HouseholdInvitationCreateRequest, request: Request, response: Response):
        try:
            with engine.begin() as conn:
                context = _actor_context(conn, request)
                _require_invitation_management(conn, context)
                # Authorize the actor first, then validate origin before any
                # write. A missing HTTPS origin must never mask a 403 denial.
                if payload.link_only and not configured_invitation_base_url():
                    raise HTTPException(
                        status_code=409,
                        detail="Uitnodigingslink niet aangemaakt: configureer eerst een bereikbaar HTTPS-uitnodigingsadres via Tailscale Serve.",
                    )
                if payload.email is None and not payload.link_only:
                    raise ValueError("E-mailadres vereist voor e-mailuitnodiging")
                if payload.email is not None:
                    assert_household_invitation_target_allowed(conn, payload.email)
                result = create_household_invitation(
                    conn,
                    household_id=context["household_id"],
                    invitee_email=payload.email,
                    created_by_user_id=context["user_id"],
                )
                if payload.link_only:
                    response.headers["Cache-Control"] = "no-store"
                    return {
                        "ok": True,
                        "invitation": result.invitation,
                        "invitation_token": result.raw_token,
                    }
                delivery = deliver_created_household_invitation(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=str(result.invitation["id"]),
                    raw_token=result.raw_token,
                    actor_user_id=context["user_id"],
                    configuration=email_configuration,
                    transport=email_transport,
                )
                invitation = get_household_invitation_with_delivery(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=str(result.invitation["id"]),
                )
                response.headers["Cache-Control"] = "no-store"
                return {
                    "ok": True,
                    "invitation": invitation,
                    "delivery": delivery.public_payload(),
                }
        except InvitationTargetNotAllowedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvitationConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/household/invitations")
    def list_invitations(request: Request):
        with engine.begin() as conn:
            context = _actor_context(conn, request)
            _require_invitation_management(conn, context)
            items = list_household_invitations_with_delivery(
                conn,
                household_id=context["household_id"],
            )
            return {
                "household_id": context["household_id"],
                "items": items,
                "total": len(items),
                "invitation_base_url": configured_invitation_base_url(),
            }

    @router.post("/api/household/invitations/{invitation_id}/new-link")
    def create_new_invitation_link(invitation_id: str, request: Request, response: Response):
        try:
            with engine.begin() as conn:
                context = _actor_context(conn, request)
                _require_invitation_management(conn, context)
                current = get_household_invitation_with_delivery(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=invitation_id,
                )
                if current["invitee_email"]:
                    assert_household_invitation_target_allowed(conn, str(current["invitee_email"]))
                # Do not mask an unknown or foreign invitation as origin error.
                # Only a valid, authorized invitation can reach origin checks.
                if not configured_invitation_base_url():
                    raise HTTPException(
                        status_code=409,
                        detail="Nieuwe uitnodigingslink niet aangemaakt: configureer eerst een bereikbaar HTTPS-uitnodigingsadres via Tailscale Serve.",
                    )
                renewed = rotate_household_invitation_link(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=invitation_id,
                    actor_user_id=context["user_id"],
                )
                response.headers["Cache-Control"] = "no-store"
                return {
                    "ok": True,
                    "invitation": renewed.invitation,
                    "invitation_token": renewed.raw_token,
                }
        except InvitationTargetNotAllowedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvitationNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvitationConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/household/invitations/{invitation_id}/resend")
    def resend_invitation(invitation_id: str, request: Request):
        try:
            with engine.begin() as conn:
                context = _actor_context(conn, request)
                _require_invitation_management(conn, context)
                current = get_household_invitation_with_delivery(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=invitation_id,
                )
                if not current["invitee_email"]:
                    raise ValueError("Deze uitnodiging is uitsluitend een deelbare link")
                assert_household_invitation_target_allowed(
                    conn,
                    str(current["invitee_email"]),
                )
                invitation, delivery = resend_household_invitation(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=invitation_id,
                    actor_user_id=context["user_id"],
                    configuration=email_configuration,
                    transport=email_transport,
                )
        except InvitationTargetNotAllowedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvitationNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvitationConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if delivery.status != DELIVERY_STATUS_SENT:
            failure_status = (
                503
                if delivery.status in {DELIVERY_STATUS_DISABLED, DELIVERY_STATUS_CONFIG_INVALID}
                else 502
            )
            raise HTTPException(
                status_code=failure_status,
                detail={
                    "code": "invitation_delivery_failed",
                    "delivery": delivery.public_payload(),
                },
            )
        return {
            "ok": True,
            "invitation": invitation,
            "delivery": delivery.public_payload(),
        }

    @router.post("/api/household/invitations/{invitation_id}/revoke")
    def revoke_invitation(invitation_id: str, request: Request):
        try:
            with engine.begin() as conn:
                context = _actor_context(conn, request)
                _require_invitation_management(conn, context)
                revoke_household_invitation(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=invitation_id,
                    actor_user_id=context["user_id"],
                )
                invitation = get_household_invitation_with_delivery(
                    conn,
                    household_id=context["household_id"],
                    invitation_id=invitation_id,
                )
                return {"ok": True, "invitation": invitation}
        except InvitationNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvitationConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router

"""Shareable invitations must fail before persistence without a valid HTTPS origin."""
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Request, Response

from app.api import household_invitation_routes as routes
from app.services.household_invitation_service import InvitationCreationResult


def _endpoint(engine):
    router = routes.create_household_invitation_router(engine)
    return next(
        route.endpoint for route in router.routes
        if route.path == "/api/household/invitations" and "POST" in route.methods
    )


def _request():
    return Request({"type": "http", "method": "POST", "scheme": "https",
                    "path": "/api/household/invitations", "headers": [], "query_string": b""})


def test_missing_https_origin_does_not_create_invalid_share_link(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(routes, "configured_invitation_base_url", lambda: "")
    with pytest.raises(HTTPException) as exc:
        _endpoint(engine)(
            routes.HouseholdInvitationCreateRequest(link_only=True),
            _request(), Response(),
        )
    assert exc.value.status_code == 409
    assert "HTTPS" in str(exc.value.detail)
    engine.begin.assert_not_called()


def test_explicit_configured_https_origin_allows_link_creation(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(routes, "configured_invitation_base_url",
                        lambda: "https://inhuis.example.ts.net")
    monkeypatch.setattr(routes, "_actor_context", lambda *_args: {
        "household_id": "home-1", "user_id": "admin-1",
    })
    monkeypatch.setattr(routes, "_require_invitation_management", lambda *_args: None)
    monkeypatch.setattr(routes, "create_household_invitation",
                        lambda *_args, **_kwargs: InvitationCreationResult(
                            invitation={"id": "inv-1"}, raw_token="secret-token",
                        ))
    response = Response()
    result = _endpoint(engine)(
        routes.HouseholdInvitationCreateRequest(link_only=True),
        _request(), response,
    )
    assert result["invitation_token"] == "secret-token"
    assert response.headers["Cache-Control"] == "no-store"
    engine.begin.assert_called_once()


def test_renewal_without_https_origin_preserves_existing_invitation(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(routes, "configured_invitation_base_url", lambda: "")
    router = routes.create_household_invitation_router(engine)
    endpoint = next(
        route.endpoint for route in router.routes
        if route.path == "/api/household/invitations/{invitation_id}/new-link"
        and "POST" in route.methods
    )
    with pytest.raises(HTTPException) as exc:
        endpoint("inv-previous", _request(), Response())
    assert exc.value.status_code == 409
    engine.begin.assert_not_called()

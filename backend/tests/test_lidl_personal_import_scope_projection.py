"""Lidl import ownership must not be inferred from mutable settings permission."""
from unittest.mock import MagicMock
from types import SimpleNamespace
from app.api import retailer_receipt_routes as routes


def test_lidl_import_window_returns_personal_scope_for_promoted_member(monkeypatch):
    eng = MagicMock()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {"user_id": "member-1"}))
    monkeypatch.setattr(routes, "_context_and_membership",
                        lambda _: (SimpleNamespace(active_household_id="home-1"), "membership-1"))
    monkeypatch.setattr(routes, "evaluate_household_permission",
                        lambda *_args, **_kwargs: SimpleNamespace(allowed=True))
    monkeypatch.setattr(routes, "get_window", lambda *_args, **_kwargs: {"from_date": None})
    result = routes.get_lidl_import_window(authorization="owner")
    assert result["can_manage"] is True
    assert result["personal_import"] is True


def test_legacy_admin_import_window_has_no_personal_scope(monkeypatch):
    eng = MagicMock()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {}))
    monkeypatch.setattr(routes, "_context_and_membership",
                        lambda _: (SimpleNamespace(active_household_id="home-1"), "membership-1"))
    monkeypatch.setattr(routes, "evaluate_household_permission",
                        lambda *_args, **_kwargs: SimpleNamespace(allowed=True))
    monkeypatch.setattr(routes, "get_window", lambda *_args, **_kwargs: {})
    result = routes.get_lidl_import_window(authorization="admin")
    assert result["can_manage"] is True
    assert result["personal_import"] is False

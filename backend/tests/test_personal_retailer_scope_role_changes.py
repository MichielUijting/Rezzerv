"""Personal retailer credentials remain isolated across canonical membership changes."""
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api import retailer_receipt_routes as routes
from app.services import store_onboarding_progress_service


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Conn:
    def __init__(self, has_personal=False):
        self.has_personal = has_personal

    def execute(self, query, params):
        sql = " ".join(str(query).split()).upper()
        assert "PERSONAL_RETAILER_ACCOUNT_CREDENTIALS" in sql
        assert "PERSONAL_RETAILER_HISTORY_RUNS" in sql
        assert params == {"household_id": "home", "user_id": "user-1"}
        return _Result(1 if self.has_personal else None)


class _Context:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *_args):
        return False


def _configure(monkeypatch, *, role_key, manage=False, onboarded=False,
               existing=False, display_role="admin", session_household="home",
               context_type="regular"):
    conn = _Conn(has_personal=existing)
    mock_engine = MagicMock()
    mock_engine.connect.return_value = _Context(conn)
    monkeypatch.setattr(routes, "engine", mock_engine)
    # This unit contract already substitutes the resolved runtime session.
    # Do not import/bootstrap the full OCR application just to replace that
    # dependency: the normal full-stack authorities test the real main module.
    import app
    main = ModuleType("app.main")
    main.require_household_context = lambda _: {
        "display_role": display_role, "active_household_id": "home", "user_id": "user-1",
    }
    monkeypatch.setitem(sys.modules, "app.main", main)
    monkeypatch.setattr(app, "main", main, raising=False)
    monkeypatch.setattr(
        routes, "household_context_from_runtime_context",
        lambda _: SimpleNamespace(active_household_id="home"),
    )
    monkeypatch.setattr(
        routes, "_context_and_membership",
        lambda _: (SimpleNamespace(active_household_id=session_household,
                                   user_id="user-1", context_type=context_type),
                   "membership-1"),
    )
    def canonical_role(_conn, *, household_id, membership_id):
        assert household_id == "home"
        assert membership_id == "membership-1"
        return role_key
    monkeypatch.setattr(routes, "resolve_effective_household_role", canonical_role)
    monkeypatch.setattr(
        routes, "evaluate_household_permission",
        lambda *_args, **_kwargs: SimpleNamespace(allowed=manage),
    )
    monkeypatch.setattr(
        store_onboarding_progress_service, "read_store_onboarding",
        lambda *_args, **_kwargs: {"available": onboarded},
    )


@pytest.mark.parametrize("role_key,manage,onboarded,existing,expected", [
    ("household.member", False, False, False, {"user_id": "user-1"}),
    ("household.member", True, False, False, {"user_id": "user-1"}),
    ("household.advanced_member", True, False, False, {"user_id": "user-1"}),
    ("household.admin", True, True, False, {"user_id": "user-1"}),
    ("household.admin", True, False, True, {"user_id": "user-1"}),
    ("household.admin", True, False, False, {"user_id": "user-1"}),
])
def test_role_change_does_not_transfer_another_members_ah_account(
    monkeypatch, role_key, manage, onboarded, existing, expected,
):
    # The display role is deliberately forged: it must never provide authority.
    _configure(monkeypatch, role_key=role_key, manage=manage,
               onboarded=onboarded, existing=existing, display_role="owner")
    assert routes._ah_account_scope("session") == ("home", expected)


@pytest.mark.parametrize("role_key", [None, "household.viewer", "platform.superuser", "household.owner"])
def test_non_regular_or_missing_membership_role_cannot_connect_stores(monkeypatch, role_key):
    _configure(monkeypatch, role_key=role_key, manage=True)
    with pytest.raises(HTTPException) as exc:
        routes._ah_account_scope("session")
    assert exc.value.status_code == 403


def test_admin_without_manage_permission_cannot_use_legacy_scope(monkeypatch):
    _configure(monkeypatch, role_key="household.admin", manage=False)
    with pytest.raises(HTTPException) as exc:
        routes._ah_account_scope("session")
    assert exc.value.status_code == 403


def test_wrong_household_session_cannot_access_credentials(monkeypatch):
    _configure(monkeypatch, role_key="household.member", session_household="another-household")
    with pytest.raises(HTTPException) as exc:
        routes._ah_account_scope("session")
    assert exc.value.status_code == 403


def test_bound_scope_resolves_runtime_once_and_preserves_canonical_role(monkeypatch):
    _configure(monkeypatch, role_key="household.member")
    from app import main
    actual = main.require_household_context
    counted = MagicMock(side_effect=actual)
    monkeypatch.setattr(main, "require_household_context", counted)
    assert routes._bound_retailer_scope("session", "user-1", "home") == (
        "home", {"user_id": "user-1"})
    counted.assert_called_once_with("session")
    for user, home in (("other", "home"), ("user-1", "other"), (None, "home")):
        with pytest.raises(HTTPException) as exc:
            routes._bound_retailer_scope("session", user, home)
        assert exc.value.status_code == 409
    _configure(monkeypatch, role_key="household.viewer")
    with pytest.raises(HTTPException) as exc:
        routes._bound_retailer_scope("session", "user-1", "home")
    assert exc.value.status_code == 403

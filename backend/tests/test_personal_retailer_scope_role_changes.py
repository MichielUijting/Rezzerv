"""Personal retailer credentials remain personal across privilege changes."""
from types import SimpleNamespace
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


@pytest.mark.parametrize("role,manage,onboarded,existing,expected", [
    ("member", False, False, False, {"user_id": "user-1"}),
    ("member", True, False, False, {"user_id": "user-1"}),
    ("admin", True, True, False, {"user_id": "user-1"}),
    ("admin", True, False, True, {"user_id": "user-1"}),
    ("admin", True, False, False, {}),
])
def test_role_change_does_not_transfer_another_members_ah_account(
    monkeypatch, role, manage, onboarded, existing, expected,
):
    conn = _Conn(has_personal=existing)
    mock_engine = MagicMock()
    mock_engine.connect.return_value = _Context(conn)
    monkeypatch.setattr(routes, "engine", mock_engine)
    from app import main
    monkeypatch.setattr(main, "require_household_context",
                        lambda _: {"display_role": role, "active_household_id": "home"})
    monkeypatch.setattr(routes, "household_context_from_runtime_context",
                        lambda _: SimpleNamespace(active_household_id="home"))
    monkeypatch.setattr(routes, "_context_and_membership",
                        lambda _: (SimpleNamespace(active_household_id="home",
                                                   user_id="user-1", context_type="regular"), "membership-1"))
    monkeypatch.setattr(routes, "evaluate_household_permission",
                        lambda *_args, **_kwargs: SimpleNamespace(allowed=manage))
    monkeypatch.setattr(store_onboarding_progress_service, "read_store_onboarding",
                        lambda *_args, **_kwargs: {"available": onboarded})
    assert routes._ah_account_scope("session") == ("home", expected)


def test_admin_without_manage_permission_cannot_use_legacy_scope(monkeypatch):
    conn = _Conn()
    mock_engine = MagicMock()
    mock_engine.connect.return_value = _Context(conn)
    monkeypatch.setattr(routes, "engine", mock_engine)
    from app import main
    monkeypatch.setattr(main, "require_household_context",
                        lambda _: {"display_role": "admin", "active_household_id": "home"})
    monkeypatch.setattr(routes, "household_context_from_runtime_context",
                        lambda _: SimpleNamespace(active_household_id="home"))
    monkeypatch.setattr(routes, "_context_and_membership",
                        lambda _: (SimpleNamespace(active_household_id="home",
                                                   user_id="user-1", context_type="regular"), "membership-1"))
    monkeypatch.setattr(routes, "evaluate_household_permission",
                        lambda *_args, **_kwargs: SimpleNamespace(allowed=False))
    with pytest.raises(HTTPException) as exc:
        routes._ah_account_scope("session")
    assert exc.value.status_code == 403

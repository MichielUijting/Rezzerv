"""Household settings remain readable; detailed role-change audit is admin-only."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app import main


def test_member_read_does_not_query_role_audit():
    class Connection:
        pass

    with patch.object(main, "get_household_name_by_id", return_value="Samen"), \
         patch.object(main, "list_household_members", return_value=[]), \
         patch.object(main, "count_household_admins", return_value=1), \
         patch.object(main, "list_household_role_change_audit",
                      side_effect=AssertionError("Audit must not be queried for a member")):
        result = main.build_household_members_payload(
            Connection(), "household-a", "member@example.org", include_audit=False,
        )
        assert result["household_name"] == "Samen"
        assert result["role_change_audit"] == []


def test_admin_still_has_role_audit():
    with patch.object(main, "get_household_name_by_id", return_value="Samen"),          patch.object(main, "list_household_members", return_value=[]),          patch.object(main, "count_household_admins", return_value=1),          patch.object(main, "list_household_role_change_audit",
                      return_value=[{"action_type": "role_changed"}]):
        result = main.build_household_members_payload(
            object(), "household-a", "admin@example.org",
        )
    assert result["role_change_audit"] == [{"action_type": "role_changed"}]


def test_member_cannot_fetch_admin_role_audit_route(monkeypatch):
    def deny(*_args, **_kwargs):
        raise HTTPException(status_code=403, detail="Beheerder vereist")
    monkeypatch.setattr(main, "require_household_admin_context", deny)
    with pytest.raises(HTTPException) as exc:
        main.get_household_role_audit(authorization="member")
    assert exc.value.status_code == 403

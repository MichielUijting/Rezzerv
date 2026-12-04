"""Household settings: members may view but may not modify capabilities."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api import household_capability_expansion_routes as routes


def _fixture(stack, permissions, membership="membership-1", context_type="regular"):
    conn = MagicMock()
    conn.execute.return_value.scalar.return_value = membership
    fake_engine = MagicMock()
    fake_engine.begin.return_value.__enter__.return_value = conn
    session = SimpleNamespace(
        context_type=context_type, active_household_id="household-1", user_id="user-1"
    )
    decisions = []

    def authorize(_conn, *, household_id, membership_id, permission_key):
        decisions.append((household_id, membership_id, permission_key))
        return SimpleNamespace(allowed=permissions.get(permission_key, False))

    stack.enter_context(patch.object(routes, "engine", fake_engine))
    stack.enter_context(patch.object(routes, "resolve_current_server_session", return_value=session))
    stack.enter_context(patch.object(routes, "membership_id_expression", return_value="hm.id"))
    stack.enter_context(patch.object(routes, "membership_user_join_condition", return_value="TRUE"))
    stack.enter_context(patch.object(routes, "membership_active_condition", return_value="TRUE"))
    stack.enter_context(patch.object(routes, "evaluate_household_permission", side_effect=authorize))
    return decisions


def test_regular_member_can_read_without_write_privileges():
    with ExitStack() as stack:
        decisions = _fixture(stack, {
            "household_settings.view": True, "household_settings.manage": False,
        })
        stack.enter_context(patch.object(routes, "_require_completed"))
        projection = stack.enter_context(patch.object(routes, "_projection", return_value={"can_manage": False}))
        assert routes.get_household_capabilities() == {"can_manage": False}
        assert projection.call_args.kwargs == {"can_manage": False}
        with pytest.raises(HTTPException) as denied:
            routes.update_household_workflow_preferences(
                routes.HouseholdWorkflowPreferencesRequest(
                    location_tracking_level="none", unpacking_enabled=False,
                )
            )
        assert denied.value.status_code == 403
        assert ("household-1", "membership-1", "household_settings.view") in decisions
        assert ("household-1", "membership-1", "household_settings.manage") in decisions


def test_admin_keeps_manage_flag():
    with ExitStack() as stack:
        _fixture(stack, {"household_settings.view": True, "household_settings.manage": True})
        stack.enter_context(patch.object(routes, "_require_completed"))
        projection = stack.enter_context(patch.object(routes, "_projection", return_value={"can_manage": True}))
        assert routes.get_household_capabilities() == {"can_manage": True}
        assert projection.call_args.kwargs == {"can_manage": True}


@pytest.mark.parametrize("membership,permissions", [
    ("membership-1", {"household_settings.view": False}),
    (None, {"household_settings.view": True}),
])
def test_unprivileged_or_non_member_cannot_read(membership, permissions):
    with ExitStack() as stack:
        _fixture(stack, permissions, membership=membership)
        with pytest.raises(HTTPException) as denied:
            routes.get_household_capabilities()
        assert denied.value.status_code == 403


def test_non_regular_household_context_cannot_read():
    with ExitStack() as stack:
        _fixture(stack, {"household_settings.view": True}, context_type="system")
        with pytest.raises(HTTPException) as denied:
            routes.get_household_capabilities()
        assert denied.value.status_code == 403

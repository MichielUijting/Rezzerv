"""Personal Lidl dates are independent of household role and legacy settings."""
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from app.api import retailer_receipt_routes as routes


@pytest.mark.parametrize("user_id", ["admin", "member"])
def test_lidl_window_uses_only_exact_owner(monkeypatch, user_id):
    eng = MagicMock()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {"user_id": user_id}))
    read = MagicMock(return_value={"from_date": None})
    monkeypatch.setattr(routes, "get_personal_window", read)
    result = routes.get_lidl_import_window(automatic=False, authorization="session")
    read.assert_called_once_with(eng, "home-1", user_id, force_automatic=False)
    assert result["can_manage"] is True
    assert result["personal_import"] is True


def test_lidl_window_rejects_missing_personal_owner(monkeypatch):
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {}))
    with pytest.raises(HTTPException) as exc:
        routes.get_lidl_import_window(authorization="admin")
    assert exc.value.status_code == 403

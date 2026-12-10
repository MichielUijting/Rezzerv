"""Only the bound personal Lidl owner may change their dates."""
from datetime import date
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from app.api import retailer_receipt_routes as routes


def test_lidl_window_write_uses_bound_owner(monkeypatch):
    eng = MagicMock()
    monkeypatch.setattr(routes, "engine", eng)
    bound = MagicMock(return_value=("home-a", {"user_id": "member-a"}))
    save = MagicMock(return_value={})
    monkeypatch.setattr(routes, "_bound_retailer_scope", bound)
    monkeypatch.setattr(routes, "save_personal_window", save)
    payload = routes.LidlImportWindowRequest(from_date="2026-01-01", to_date="2026-01-31")
    result = routes.update_lidl_import_window(payload, "session", "member-a", "home-a")
    bound.assert_called_once_with("session", "member-a", "home-a")
    save.assert_called_once_with(eng, "home-a", "member-a", date(2026, 1, 1), date(2026, 1, 31))
    assert result["personal_import"]


def test_lidl_window_write_rejects_context_change(monkeypatch):
    monkeypatch.setattr(routes, "_import_bound_household_id", lambda *_: "home-a")
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-a", {"user_id": "member-b"}))
    save = MagicMock()
    monkeypatch.setattr(routes, "save_personal_window", save)
    with pytest.raises(HTTPException) as exc:
        routes.update_lidl_import_window(routes.LidlImportWindowRequest(), "session", "member-a", "home-a")
    assert exc.value.status_code == 409
    save.assert_not_called()

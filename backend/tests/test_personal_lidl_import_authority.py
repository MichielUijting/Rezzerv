"""A member must never write the household Lidl checkpoint via its legacy API."""
from datetime import date

import pytest
from fastapi import HTTPException

from app.api import retailer_receipt_routes as routes


def _payload():
    return routes.LidlImportCompleteRequest(
        from_date=date(2026, 1, 1),
        to_date=date(2026, 12, 4),
        last_imported_date=date(2026, 11, 30),
    )


def test_member_cannot_complete_shared_lidl_import(monkeypatch):
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _auth: ("hh-1", {"user_id": "member-a"}))
    def unexpected_write(*_args, **_kwargs):
        raise AssertionError("A regular member must not advance a household import checkpoint")
    monkeypatch.setattr(routes, "complete_import", unexpected_write)
    with pytest.raises(HTTPException) as exc:
        routes.complete_lidl_import(_payload(), authorization="own-session")
    assert exc.value.status_code == 403
    assert "persoonlijke" in str(exc.value.detail).lower()


def test_household_manager_keeps_legacy_lidl_checkpoint(monkeypatch):
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _auth: ("hh-1", {}))
    operations = []
    def complete(engine, household_id, last_day, from_date, to_date):
        operations.append((engine, household_id, last_day, from_date, to_date))
        return {"household_id": household_id}
    monkeypatch.setattr(routes, "complete_import", complete)
    assert routes.complete_lidl_import(_payload(), authorization="admin-session") == {"household_id": "hh-1"}
    assert len(operations) == 1
    assert operations[0][1:] == ("hh-1", date(2026, 11, 30), date(2026, 1, 1), date(2026, 12, 4))

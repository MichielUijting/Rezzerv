"""No role may advance the obsolete shared Lidl checkpoint."""
from datetime import date
import pytest
from fastapi import HTTPException
from app.api import retailer_receipt_routes as routes


@pytest.mark.parametrize("scope", [{"user_id": "member-a"}, {"user_id": "admin-a"}, {}])
def test_shared_lidl_checkpoint_is_closed(monkeypatch, scope):
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("hh-1", scope))
    payload = routes.LidlImportCompleteRequest(
        from_date=date(2026, 1, 1), to_date=date(2026, 12, 4),
        last_imported_date=date(2026, 11, 30))
    with pytest.raises(HTTPException) as exc:
        routes.complete_lidl_import(payload, authorization="session")
    assert exc.value.status_code == 403
    assert "persoonlijke" in str(exc.value.detail).lower()

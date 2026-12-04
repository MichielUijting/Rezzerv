"""Unscoped admin maintenance and batch diagnostics reject regular users early."""
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from app import main


def _deny(_authorization):
    raise HTTPException(status_code=403, detail="Beheerder vereist")


@pytest.mark.parametrize("route,args", [
    ("run_purchase_import_live_alias_backfill", {}),
    ("run_receipt_status_backfill", {}),
    ("run_receipt_status_baseline_validation", {}),
    ("run_receipt_status_baseline_diagnosis", {}),
    ("get_purchase_import_batch_diagnostics", {"batch_id": "foreign-batch"}),
])
def test_unprivileged_legacy_admin_endpoint_has_no_db_side_effects(
    monkeypatch, route, args,
):
    engine = MagicMock()
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "require_platform_admin_user", _deny)
    with pytest.raises(HTTPException) as exc:
        getattr(main, route)(authorization="regular-member", **args)
    assert exc.value.status_code == 403
    engine.begin.assert_not_called()


def test_platform_admin_still_can_run_legacy_receipt_diagnosis(monkeypatch):
    eng = MagicMock()
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "require_platform_admin_user", lambda _auth: {"role": "admin"})
    monkeypatch.setattr(main, "diagnose_receipt_status_baseline",
                        lambda *_args, **_kw: {"ok": True})
    assert main.run_receipt_status_baseline_diagnosis(authorization="admin") == {"ok": True}
    eng.begin.assert_called_once()

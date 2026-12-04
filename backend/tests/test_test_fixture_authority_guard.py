"""Legacy test fixture operations must not bypass personal household isolation.

Direct route function calls verify the authorization guard precedes destructive
fixture setup, global reads and receipt history diagnostics.
"""
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from app import main


def _deny(_authorization):
    raise HTTPException(status_code=403, detail="Beheerder vereist")


@pytest.mark.parametrize("function,kwargs", [
    ("get_dev_status", {}),
    ("reset_browser_regression_fixture", {}),
    ("generate_layer1_receipt_fixture", {}),
    ("generate_receipt_export_fixture", {}),
    ("export_receipt_export_fixture", {"batchId": "batch-id", "lineId": "line-id"}),
    ("seed_regression_kassa_receipts", {}),
    ("cleanup_regression_fixture_state_endpoint", {}),
    ("run_almost_out_prediction_regression_endpoint", {}),
    ("run_almost_out_backend_self_test_endpoint", {}),
    ("ensure_regression_inventory_fixture_endpoint", {}),
])
def test_global_fixture_endpoint_rejects_regular_member_before_side_effect(
    monkeypatch, function, kwargs,
):
    engine = MagicMock()
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "require_platform_admin_user", _deny)
    with pytest.raises(HTTPException) as exc:
        getattr(main, function)(authorization="regular-user", **kwargs)
    assert exc.value.status_code == 403
    engine.begin.assert_not_called()


@pytest.mark.parametrize("function,kwargs", [
    ("run_store_location_diagnostic", {"payload": None}),
    ("run_store_process_validation_diagnostic", {"householdId": "foreign-household"}),
])
def test_household_diagnostics_reject_foreign_membership_before_db(
    monkeypatch, function, kwargs,
):
    engine = MagicMock()
    monkeypatch.setattr(main, "engine", engine)
    def deny(token, household_id):
        assert token == "another-member"
        if function == "run_store_process_validation_diagnostic":
            assert household_id == "foreign-household"
        raise HTTPException(status_code=403, detail="Ander huishouden")
    monkeypatch.setattr(main, "require_household_admin_context", deny)
    if function == "run_store_location_diagnostic":
        kwargs["payload"] = main.DiagnosticRequest(household_id="foreign-household")
    with pytest.raises(HTTPException) as exc:
        getattr(main, function)(authorization="another-member", **kwargs)
    assert exc.value.status_code == 403
    engine.begin.assert_not_called()

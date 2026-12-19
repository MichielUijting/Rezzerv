from pathlib import Path


SOURCE = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(encoding="utf-8")


def test_receipt_auto_approval_is_household_setting_and_admin_guarded():
    assert 'RECEIPT_AUTO_APPROVE_KEY = "receipt_auto_approve"' in SOURCE
    assert 'receipt_auto_approve: bool = RECEIPT_AUTO_APPROVE_DEFAULT' in SOURCE
    assert 'context = require_household_admin_context(authorization)' in SOURCE
    assert '"can_edit_receipt_auto_approve": can_edit' in SOURCE


def test_receipt_auto_approval_reuses_manual_authority_and_fails_closed():
    assert "def _approve_receipt_table_in_transaction(" in SOURCE
    assert "allow_totals_override=False" in SOURCE
    assert "Totaalbedrag wijkt af; automatische goedkeuring is gestopt" in SOURCE
    approval = (Path(__file__).resolve().parents[1] / "app" / "services" /
                "receipt_direct_inventory_approval_patch.py").read_text(encoding="utf-8")
    assert "purchase_date_requires_review" in approval
    assert "store_requires_review" in approval
    assert "_approve_receipt_with_direct_inventory(" in SOURCE
    assert "allow_totals_override=allow_totals_override" in approval
    assert "_auto_approve_pending_receipts_for_household(effective_household_id)" in SOURCE


def test_automatic_approval_rejects_review_and_manual_override():
    from app.services.receipt_direct_inventory_approval_patch import automatic_receipt_eligibility
    base = dict(parse_status="parsed", approved_at=None, store_name_source="parser",
                purchase_at_source="parser")
    assert automatic_receipt_eligibility(base) is None
    assert automatic_receipt_eligibility({**base, "parse_status": "review_needed"}) == "parser_requires_review"
    assert automatic_receipt_eligibility({**base, "purchase_at_source": "import_default"}) == "purchase_date_requires_review"
    assert automatic_receipt_eligibility({**base, "store_name_source": "user_required"}) == "store_requires_review"
    approved = {**base, "parse_status": "approved", "approved_at": "date",
                "approved_by_user_email": "inhuis-auto-approval", "totals_overridden": False}
    assert automatic_receipt_eligibility(approved) is None
    assert automatic_receipt_eligibility({**approved, "totals_overridden": True}) == "totals_require_review"
    assert automatic_receipt_eligibility({**approved, "approved_by_user_email": "member"}) == "already_approved_manually"


def test_automatic_batch_capability_cannot_authorize_other_household_or_batch():
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException
    from app.services.receipt_direct_inventory_approval_patch import (
        _auto_receipt_batch, require_receipt_batch_processing_context,
    )
    module = SimpleNamespace(require_household_context=lambda auth, owner: {"owner": owner})
    assert require_receipt_batch_processing_context(module, None, "user-token", "b", "h") == {"owner": "h"}
    token = _auto_receipt_batch.set(("h", "r", "b"))
    try:
        for auth, batch, owner in ((None, "other", "h"), (None, "b", "other"), ("user", "b", "h")):
            with pytest.raises(HTTPException) as exc:
                require_receipt_batch_processing_context(module, None, auth, batch, owner)
            assert exc.value.status_code == 403
    finally:
        _auto_receipt_batch.reset(token)

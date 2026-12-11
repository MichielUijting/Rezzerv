"""Native Lidl requires the same authoritative user+household on every write."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api import retailer_receipt_routes as routes


def test_native_lidl_begin_requires_exact_backend_context(monkeypatch):
    seen = {}
    def check(auth, user, household):
        seen["args"] = (auth, user, household)
        if user != "correct-user" or household != "correct-household":
            raise HTTPException(status_code=409, detail="session changed")
        return household
    monkeypatch.setattr(routes, "_import_bound_household_id", check)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("correct-household", {"user_id": "correct-user"}))
    monkeypatch.setattr(routes, "begin_personal_history", lambda engine, household, user, provider: {"household": household, "user": user, "provider": provider})
    result = routes.begin_lidl_browser_history(
        authorization="session",
        x_inhuis_expected_user="correct-user",
        x_inhuis_expected_household="correct-household",
    )
    assert result == {"household": "correct-household", "user": "correct-user", "provider": "lidl"}
    assert seen["args"] == ("session", "correct-user", "correct-household")
    with pytest.raises(HTTPException) as exc:
        routes.begin_lidl_browser_history(
            authorization="session",
            x_inhuis_expected_user="other-user",
            x_inhuis_expected_household="correct-household",
        )
    assert exc.value.status_code == 409


def test_native_lidl_complete_cannot_cross_context(monkeypatch):
    def check(auth, user, household):
        if user != "correct-user" or household != "correct-household":
            raise HTTPException(status_code=409, detail="session changed")
        return household
    seen = {}
    def complete(engine, household, user, provider, **kw):
        assert (user, provider) == ("correct-user", "lidl")
        seen["household"] = household
        seen["params"] = kw
        return {"scan_complete": True, "staged_receipts": 0}
    monkeypatch.setattr(routes, "_import_bound_household_id", check)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("correct-household", {"user_id": "correct-user"}))
    monkeypatch.setattr(routes, "complete_personal_history", complete)
    payload = routes.LidlBrowserCompleteRequest(
        run_id="00000000-0000-4000-8000-000000000000",
        queue_ids=[], from_date="2025-01-01", to_date="2026-11-27",
    )
    with pytest.raises(HTTPException) as exc:
        routes.complete_lidl_browser_history(
            payload, authorization="session",
            x_inhuis_expected_user="old-user",
            x_inhuis_expected_household="correct-household",
        )
    assert exc.value.status_code == 409
    assert not seen
    result = routes.complete_lidl_browser_history(
        payload, authorization="session",
        x_inhuis_expected_user="correct-user",
        x_inhuis_expected_household="correct-household",
    )
    assert result["scan_complete"] is True
    assert seen["household"] == "correct-household"


def test_known_lidl_receipt_route_reuses_authoritative_context(monkeypatch):
    seen = []
    def check(auth, user, household):
        if (user, household) != ("correct-user", "correct-household"):
            raise HTTPException(status_code=409, detail="session changed")
        return household
    monkeypatch.setattr(routes, "_import_bound_household_id", check)
    monkeypatch.setattr(routes, "_ah_account_scope",
                        lambda _: ("correct-household", {"user_id": "correct-user"}))
    def acknowledge(engine, home, user, **kwargs):
        seen.append((home, user, kwargs))
        return {"known": True, "queue_id": kwargs["queue_id"]}
    monkeypatch.setattr(routes, "acknowledge_known_lidl_receipt", acknowledge)
    payload = routes.LidlKnownReceiptRequest(
        run_id="00000000-0000-4000-8000-000000000001",
        receipt_id="123456789012",
        queue_id="00000000-0000-4000-8000-000000000002",
    )
    for user, home in (("other-user", "correct-household"), ("correct-user", "other-household")):
        with pytest.raises(HTTPException) as exc:
            routes.confirm_known_lidl_browser_receipt(
                payload, authorization="session",
                x_inhuis_expected_user=user, x_inhuis_expected_household=home,
                x_inhuis_retailer_run=payload.run_id,
            )
        assert exc.value.status_code == 409
    assert seen == []
    for supplied_run in (None, "", "00000000-0000-4000-8000-000000000003"):
        with pytest.raises(HTTPException) as exc:
            routes.confirm_known_lidl_browser_receipt(
                payload, authorization="session",
                x_inhuis_expected_user="correct-user",
                x_inhuis_expected_household="correct-household",
                x_inhuis_retailer_run=supplied_run,
            )
        assert exc.value.status_code == 409
    assert seen == []
    result = routes.confirm_known_lidl_browser_receipt(
        payload, authorization="session",
        x_inhuis_expected_user="correct-user",
        x_inhuis_expected_household="correct-household",
        x_inhuis_retailer_run=payload.run_id,
    )
    assert result == {"known": True, "queue_id": payload.queue_id}
    assert seen == [("correct-household", "correct-user", payload.model_dump())]


def test_lidl_receipt_ack_read_reuses_authoritative_context(monkeypatch):
    seen = []

    def check(auth, user, household):
        if (user, household) != ("correct-user", "correct-household"):
            raise HTTPException(status_code=409, detail="session changed")
        return household

    monkeypatch.setattr(routes, "_import_bound_household_id", check)
    monkeypatch.setattr(routes, "_ah_account_scope",
                        lambda _: ("correct-household", {"user_id": "correct-user"}))

    def read(engine, home, user, **kwargs):
        seen.append((home, user, kwargs))
        return {"item": None}

    monkeypatch.setattr(routes, "read_lidl_receipt_ack", read)
    payload = routes.LidlReceiptAckRequest(
        run_id="00000000-0000-4000-8000-000000000001",
        receipt_id="123456789012",
        queue_id="00000000-0000-4000-8000-000000000002",
    )
    for user, home, run in (
        ("other-user", "correct-household", payload.run_id),
        ("correct-user", "other-household", payload.run_id),
        ("correct-user", "correct-household", None),
        ("correct-user", "correct-household", "00000000-0000-4000-8000-000000000003"),
    ):
        with pytest.raises(HTTPException) as exc:
            routes.check_lidl_receipt_ack(
                payload, authorization="session", x_inhuis_expected_user=user,
                x_inhuis_expected_household=home, x_inhuis_retailer_run=run,
            )
        assert exc.value.status_code == 409
    assert seen == []
    result = routes.check_lidl_receipt_ack(
        payload, authorization="session",
        x_inhuis_expected_user="correct-user",
        x_inhuis_expected_household="correct-household",
        x_inhuis_retailer_run=payload.run_id,
    )
    assert result == {"item": None}
    assert seen == [("correct-household", "correct-user", payload.model_dump())]

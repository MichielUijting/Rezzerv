"""Authenticate shared legacy import batch reads and writes before side effects."""
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app import main


def _engine_with_result(row):
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.first.return_value = row
    engine = MagicMock()
    engine.begin.return_value.__enter__.return_value = conn
    return engine, conn


def _reject(*_args, **_kwargs):
    raise HTTPException(status_code=403, detail="Ander huishouden")


@pytest.mark.parametrize("route", ["read", "prefill", "review"])
def test_foreign_household_cannot_read_or_modify_import_batch(monkeypatch, route):
    batch_id = "batch-1"
    if route == "read":
        row = {"batch_id": batch_id, "household_id": "home-2", "source_type": "mock"}
    elif route == "prefill":
        row = {"id": batch_id, "household_id": "home-2", "store_provider_code": "jumbo"}
    else:
        row = {"id": "line-1", "batch_id": batch_id, "household_id": "home-2"}
    engine, conn = _engine_with_result(row)
    monkeypatch.setattr(main, "engine", engine)
    checked = []
    def deny(token, household_id):
        checked.append((token, household_id))
        return _reject()
    monkeypatch.setattr(main, "require_household_context", deny)
    with pytest.raises(HTTPException) as exc:
        if route == "read":
            main.get_purchase_import_batch(batch_id, authorization="foreign-user")
        elif route == "prefill":
            main.prefill_purchase_import_batch(batch_id, authorization="foreign-user")
        else:
            main.review_purchase_import_line(
                "line-1", main.ReviewLineRequest(review_decision="selected"), authorization="foreign-user",
            )
    assert exc.value.status_code == 403
    assert checked == [("foreign-user", "home-2")]
    assert conn.execute.call_count == 1, "No mutation may precede authorization"


@pytest.mark.parametrize("route", ["prefill", "review"])
def test_viewer_cannot_mutate_import_batch(monkeypatch, route):
    row = {"id": "batch-1", "household_id": "home-1", "store_provider_code": "jumbo"} if route == "prefill" else {
        "id": "line-1", "batch_id": "batch-1", "household_id": "home-1",
    }
    engine, conn = _engine_with_result(row)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "require_household_context", lambda *_args: {"display_role": "viewer"})
    with pytest.raises(HTTPException) as exc:
        if route == "prefill":
            main.prefill_purchase_import_batch("batch-1", authorization="viewer")
        else:
            main.review_purchase_import_line(
                "line-1", main.ReviewLineRequest(review_decision="selected"), authorization="viewer",
            )
    assert exc.value.status_code == 403
    assert conn.execute.call_count == 1


def test_member_can_still_prefill_own_household(monkeypatch):
    engine, conn = _engine_with_result({
        "id": "batch-1", "household_id": "home-1", "store_provider_code": "jumbo",
    })
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "require_household_context", lambda *_args: {"display_role": "member"})
    seen = []
    monkeypatch.setattr(main, "apply_prefill_to_batch",
                        lambda *_args: seen.append("prefill") or {"prefilled": 1})
    monkeypatch.setattr(main, "update_batch_status",
                        lambda *_args: seen.append("status") or "new")
    response = main.prefill_purchase_import_batch("batch-1", authorization="member")
    assert response["batch_id"] == "batch-1"
    assert seen == ["prefill", "status"]

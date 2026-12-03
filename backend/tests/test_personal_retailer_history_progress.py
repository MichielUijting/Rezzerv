"""Read-only, user-scoped evidence for personal Jumbo/Lidl receipt queue completion."""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from app.services.personal_retailer_history_service import read_personal_history_progress


class _Result:
    def __init__(self, *, first=None, rows=None):
        self.row = first
        self.rows = rows or []

    def mappings(self):
        return self

    def first(self):
        return self.row

    def all(self):
        return self.rows


class _Connection:
    def __init__(self):
        self.runs = {}
        self.queues = {}

    def execute(self, statement, identity):
        sql = " ".join(str(statement).split()).upper()
        assert "HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql
        assert "USER_ID=:USER_ID" in sql
        assert "PROVIDER=:PROVIDER" in sql
        key = (identity["household_id"], identity["user_id"], identity["provider"])
        if "FROM PERSONAL_RETAILER_HISTORY_RUNS" in sql:
            return _Result(first=self.runs.get(key))
        if "FROM PERSONAL_RETAILER_HISTORY_QUEUE" in sql:
            assert "A.RUN_ID=:RUN_ID" in sql
            return _Result(rows=self.queues.get((*key, identity["run_id"]), []))
        raise AssertionError("Unexpected personal queue query")


def _identity(_conn, household_id, user_id, provider):
    assert provider in {"jumbo", "lidl"}
    assert household_id and user_id
    return {"household_id": household_id, "user_id": user_id, "provider": provider}


def _status(connection, owner, user, provider):
    with patch("app.services.personal_retailer_history_service._identity", side_effect=_identity):
        return read_personal_history_progress(connection, owner, user, provider)


@pytest.mark.parametrize("provider", ["jumbo", "lidl"])
def test_scanned_receipts_are_not_done_until_all_canonical_rows_complete(provider):
    conn = _Connection()
    key = ("hh-a", "user-1", provider)
    conn.runs[key] = {"run_id": "run-1", "scan_complete": True,
                      "queue_ids": json.dumps(["receipt-1", "receipt-2"])}
    conn.queues[(*key, "run-1")] = [
        {"id": "receipt-1", "status": "completed"},
        {"id": "receipt-2", "status": "processing"},
    ]
    pending = _status(conn, *key)
    assert pending["available"] is True
    assert pending["total"] == 2 and pending["processed"] == 1
    assert pending["queue_completed"] is False
    assert pending["queue_id"] is None
    conn.queues[(*key, "run-1")][1]["status"] = "completed"
    done = _status(conn, *key)
    assert done["queue_completed"] is True and done["processed"] == 2
    assert done["queue_id"] == "receipt-1"
    conn.queues[(*key, "run-1")][1]["status"] = "review_required"
    review = _status(conn, *key)
    assert review["queue_completed"] is False and review["review_required"] == 1


def test_personal_progress_is_isolated_by_user_household_and_current_run():
    conn = _Connection()
    own = ("home-a", "member-a", "jumbo")
    conn.runs[own] = {"run_id": "run-a", "scan_complete": True,
                      "queue_ids": '["queue-a"]'}
    conn.queues[(*own, "run-a")] = [{"id": "queue-a", "status": "completed"}]
    assert _status(conn, *own)["queue_completed"] is True
    for other in (("home-a", "member-b", "jumbo"),
                  ("home-b", "member-a", "jumbo"),
                  ("home-a", "member-a", "lidl")):
        result = _status(conn, *other)
        assert result["available"] is False
        assert result["total"] == 0 and result["queue_id"] is None
    conn.queues[(*own, "run-a")] = [{"id": "queue-from-another-run", "status": "completed"}]
    assert _status(conn, *own)["queue_completed"] is False


def test_empty_history_requires_finished_scan_and_no_confirmed_queue_rows():
    conn = _Connection()
    key = ("home", "member", "lidl")
    conn.runs[key] = {"run_id": "empty", "scan_complete": False, "queue_ids": "[]"}
    assert _status(conn, *key)["queue_completed"] is False
    conn.runs[key]["scan_complete"] = True
    assert _status(conn, *key)["queue_completed"] is True
    assert _status(conn, *key)["queue_id"] is None
    conn.runs[key]["queue_ids"] = '["receipt-missing"]'
    assert _status(conn, *key)["queue_completed"] is False


def test_corrupt_queue_ids_fail_closed():
    conn = _Connection()
    key = ("home", "member", "jumbo")
    conn.runs[key] = {"run_id": "bad", "scan_complete": True, "queue_ids": "{bad"}
    with pytest.raises(ValueError, match="Ongeldige"):
        _status(conn, *key)

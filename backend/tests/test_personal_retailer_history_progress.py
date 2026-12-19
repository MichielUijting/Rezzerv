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


# The exact same durable queue identity is reused, never restaged.
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from app.services import personal_retailer_history_service as history
from app.services import retailer_import_queue as staging

_RECEIPT = "123456789012"
_QUEUE = "00000000-0000-4000-8000-000000000001"
_RUN = "00000000-0000-4000-8000-000000000002"


class _ResumeConnection:
    def __init__(self):
        self.previous = {"scan_complete": False, "run_id": _RUN, "queue_ids": "[]"}
        self.run = {"run_id": _RUN, "scan_complete": False}
        self.rows = {("home-a", "user-a", _RECEIPT): _QUEUE}
        self.attached = []
        self.queries = []
        self.commits = 0

    def execute(self, statement, params):
        sql = " ".join(str(statement).split()).upper()
        self.queries.append(sql)
        if sql.startswith("SELECT SCAN_COMPLETE"):
            assert "FOR UPDATE" in sql and params["provider"] in {"lidl", "jumbo"}
            return _Result(first=self.previous)
        if sql.startswith("INSERT INTO PERSONAL_RETAILER_HISTORY_RUNS"):
            return SimpleNamespace(scalar_one=lambda: date(2025, 1, 1))
        if sql.startswith("SELECT SETTING_VALUE FROM HOUSEHOLD_SETTINGS"):
            assert "HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql
            return SimpleNamespace(scalar_one_or_none=lambda: None)
        if sql.startswith("SELECT Q.ID, Q.STATUS, Q.FINISHED_AT FROM PERSONAL_RETAILER_HISTORY_QUEUE"):
            assert "A.RUN_ID=:RUN_ID" in sql
            return _Result(rows=getattr(self, "progress_rows", []))
        if sql.startswith("SELECT RUN_ID,FROM_DATE"):
            assert "FOR UPDATE" in sql
            return _Result(first=self.run)
        if "SELECT DISTINCT ON" in sql:
            assert "Q.HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql and "Q.PROVIDER='LIDL'" in sql
            assert "A.USER_ID=:USER_ID" in sql and "A.QUEUE_ID=Q.ID" in sql
            assert "OTHER.ID<>Q.ID" in sql
            assert "Q.STATUS IN ('PENDING','PROCESSING','COMPLETED','REVIEW_REQUIRED')" in sql
            return _Result(rows=[
                {"external_receipt_id": rid, "id": qid}
                for (home, user, rid), qid in self.rows.items()
                if home == params["household_id"] and user == params["user_id"]
                and (params["receipt_id"] is None or rid == params["receipt_id"])
            ])
        if sql.startswith("INSERT INTO PERSONAL_RETAILER_HISTORY_QUEUE"):
            assert "ON CONFLICT DO NOTHING" in sql
            value = (params["household_id"], params["user_id"], params["provider"], params["run_id"], params["queue_id"])
            if value not in self.attached:
                self.attached.append(value)
            return _Result()
        raise AssertionError(sql)


class _ResumeEngine:
    def __init__(self, conn):
        self.conn = conn

    @contextmanager
    def begin(self):
        yield self.conn
        self.conn.commits += 1


def test_lidl_resume_hint_only_for_own_interrupted_scan(monkeypatch):
    conn = _ResumeConnection()
    db = _ResumeEngine(conn)
    monkeypatch.setattr(history, "_identity", _identity)
    assert history.begin_personal_history(db, "home-a", "user-a", "lidl")["known_receipts"] == {_RECEIPT: _QUEUE}
    for household, user in (("home-a", "user-b"), ("home-b", "user-a")):
        assert history.begin_personal_history(db, household, user, "lidl")["known_receipts"] == {}
    conn.previous = {"scan_complete": True, "run_id": _RUN, "queue_ids": "[]"}
    assert history.begin_personal_history(db, "home-a", "user-a", "lidl")["known_receipts"] == {}
    conn.previous = None
    assert history.begin_personal_history(db, "home-a", "user-a", "lidl")["known_receipts"] == {}
    conn.previous = {"scan_complete": False}
    assert history.begin_personal_history(db, "home-a", "user-a", "jumbo")["known_receipts"] == {}
    assert conn.attached == []


def test_known_lidl_ack_revalidates_current_run_and_own_queue_before_attach(monkeypatch):
    conn = _ResumeConnection()
    db = _ResumeEngine(conn)
    monkeypatch.setattr(history, "_identity", _identity)
    def acknowledge(household="home-a", user="user-a", run=_RUN, receipt=_RECEIPT, queue=_QUEUE):
        return history.acknowledge_known_lidl_receipt(
            db, household, user, run_id=run, receipt_id=receipt, queue_id=queue,
        )
    for kwargs in ({"user": "user-b"}, {"household": "home-b"}, {"receipt": "987654321012"},
                   {"queue": "00000000-0000-4000-8000-000000000003"}):
        assert acknowledge(**kwargs) == {"known": False, "queue_id": None}
    assert not conn.attached
    with pytest.raises(ValueError, match="verlopen"):
        acknowledge(run="00000000-0000-4000-8000-000000000004")
    assert not conn.attached
    assert acknowledge() == {"known": True, "queue_id": _QUEUE}
    assert acknowledge() == {"known": True, "queue_id": _QUEUE}
    assert conn.attached == [("home-a", "user-a", "lidl", _RUN, _QUEUE)]
    assert conn.commits == 6
    conn.run["scan_complete"] = True
    with pytest.raises(ValueError, match="verlopen"):
        acknowledge()
    assert len(conn.attached) == 1


def test_known_lidl_selector_is_bounded_and_does_not_accept_empty_personal_scope():
    conn = _ResumeConnection()
    for user in (None, "", " ", " user-a", "user-a ", 123):
        with pytest.raises(ValueError, match="scope"):
            staging.known_lidl_receipts(conn, "home-a", user_id=user)
    for home in (None, "", "0", " home-a", "home-a "):
        with pytest.raises(ValueError, match="scope"):
            staging.known_lidl_receipts(conn, home, user_id="user-a")
    with pytest.raises(ValueError, match="scope"):
        staging.known_lidl_receipts(conn, "home-a", user_id="user-a", legacy_household=True)
    assert conn.queries == []
    assert staging.known_lidl_receipts(conn, "home-a", user_id="user-a", limit=0) == {}


def test_interrupted_lidl_scan_reports_durable_acks_without_claiming_completion():
    conn = _Connection()
    key = ("home", "member", "lidl")
    conn.runs[key] = {"run_id": "interrupted", "scan_complete": False, "queue_ids": "[]"}
    conn.queues[(*key, "interrupted")] = [
        {"id": "received-a", "status": "completed"},
        {"id": "received-b", "status": "pending"},
        {"id": "received-c", "status": "review_required"},
    ]
    result = _status(conn, *key)
    assert result["total"] == 3 and result["processed"] == 1
    assert result["review_required"] == 1
    assert result["scan_complete"] is False and result["queue_completed"] is False
    assert result["queue_id"] is None
    # ACKs from another run or member are not part of this progress.
    conn.queues[(*key, "another-run")] = [{"id": "unrelated", "status": "completed"}]
    assert _status(conn, *key) == result


@pytest.mark.parametrize("status", ["pending", "processing", "review_required"])
def test_new_lidl_scan_cannot_replace_completed_scan_with_unfinished_queue(monkeypatch, status):
    conn = _ResumeConnection()
    db = _ResumeEngine(conn)
    monkeypatch.setattr(history, "_identity", _identity)
    conn.previous = {"scan_complete": True, "run_id": _RUN, "queue_ids": json.dumps([_QUEUE])}
    conn.progress_rows = [{"id": _QUEUE, "status": status}]
    with pytest.raises(ValueError, match="nog niet volledig"):
        history.begin_personal_history(db, "home-a", "user-a", "lidl")
    assert not any(sql.startswith("INSERT INTO PERSONAL_RETAILER_HISTORY_RUNS") for sql in conn.queries)
    assert conn.commits == 0
    conn.progress_rows[0]["status"] = "completed"
    assert history.begin_personal_history(db, "home-a", "user-a", "lidl")["known_receipts"] == {}


@pytest.mark.parametrize("provider", ["jumbo", "lidl"])
def test_successful_sync_timestamp_uses_only_exact_complete_manifest(provider):
    from datetime import datetime, timezone
    conn = _Connection()
    identity = _identity(conn, "home", "member", provider)
    key = ("home", "member", provider)
    run = {"run_id": "new-run", "scan_complete": True, "queue_ids": '["q"]'}
    state = {"run_id": "new-run", "scan_completed_at": "2026-12-12T12:00:00+00:00",
             "last_success_at": "2026-12-10T10:00:00+00:00"}
    previous = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
    finished = datetime(2026, 12, 13, 9, tzinfo=timezone.utc)
    row = {"id": "q", "status": "pending", "finished_at": None}
    conn.queues[(*key, "new-run")] = [row]
    check = lambda: history._last_successful_sync(conn, identity, state, run)
    assert check() == previous
    row.update(status="completed", finished_at=finished)
    assert check() == finished
    row["finished_at"] = None
    assert check() == previous
    row.update(finished_at=finished, status="review_required")
    assert check() == previous
    row["status"] = "completed"
    run["scan_complete"] = False
    assert check() == previous
    run["scan_complete"] = True
    run["run_id"] = "unrelated"
    assert check() == previous
    assert history._last_successful_sync(conn, identity, {}, run) is None


def test_empty_and_already_known_scans_use_real_scan_time_not_old_receipt_time():
    from datetime import datetime, timezone
    conn = _Connection()
    identity = _identity(conn, "home", "member", "lidl")
    state = {"run_id": "current", "scan_completed_at": "2026-12-12T12:00:00+00:00"}
    run = {"run_id": "current", "scan_complete": True, "queue_ids": "[]"}
    expected = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
    assert history._last_successful_sync(conn, identity, state, run) == expected
    run["queue_ids"] = '["old-q"]'
    conn.queues[("home", "member", "lidl", "current")] = [
        {"id": "old-q", "status": "completed", "finished_at": datetime(2026, 10, 19, tzinfo=timezone.utc)},
    ]
    assert history._last_successful_sync(conn, identity, state, run) == expected
    keys = [history._sync_setting_params(_identity(conn, home, user, shop))
            for home, user, shop in (("home", "member", "lidl"), ("home", "other", "lidl"),
                                     ("other", "member", "lidl"), ("home", "member", "jumbo"))]
    assert len({(key["household_id"], key["setting_key"]) for key in keys}) == 4

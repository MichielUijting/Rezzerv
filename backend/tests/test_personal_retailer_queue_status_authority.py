"""Import-queue status must use the current personal owner, not only the household."""
from uuid import uuid4
import pytest
from fastapi import HTTPException

from app.api import retailer_receipt_routes as routes


class _Result:
    def __init__(self, rows):
        self.rows = rows
    def mappings(self):
        return self
    def all(self):
        return self.rows
    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None


class _Conn:
    def __init__(self):
        self.captured = []
        self.maintenance_state = "normal"
    def execute(self, query, params=None):
        sql = " ".join(str(query).split()).upper()
        self.captured.append((sql, params))
        if sql == "SELECT STATE FROM MAINTENANCE_CONTROL WHERE ID=1":
            return _Result([self.maintenance_state])
        assert "HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql
        if "OWNER.USER_ID = :USER_ID" in sql:
            assert "FROM PERSONAL_RETAILER_HISTORY_QUEUE OWNER" in sql
            return _Result([{"id": params["q0"], "provider": "lidl", "status": "completed"}])
        return _Result([{"id": params["q0"], "provider": "lidl", "status": "completed"}])


class _ConnectionManager:
    def __init__(self, conn):
        self.conn = conn
    def __enter__(self):
        return self.conn
    def __exit__(self, *_):
        return False


class _Engine:
    def __init__(self):
        self.conn = _Conn()
    def connect(self):
        return _ConnectionManager(self.conn)


def test_personal_receipt_status_is_user_scoped(monkeypatch):
    eng = _Engine()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {"user_id": "member-1"}))
    queue = str(uuid4())
    data = routes.get_structured_retailer_receipt_queue_status(ids=queue, authorization="current")
    assert data["items"][0]["id"] == queue
    sql, params = eng.conn.captured[-1]
    assert "OWNER.USER_ID = :USER_ID" in sql
    assert params["user_id"] == "member-1"
    assert params["household_id"] == "home-1"


def test_missing_personal_scope_cannot_read_household_receipt_status(monkeypatch):
    eng = _Engine()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {}))
    with pytest.raises(HTTPException) as exc:
        routes.get_structured_retailer_receipt_queue_status(ids=str(uuid4()), authorization="current")
    assert exc.value.status_code == 403
    assert not eng.conn.captured


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("maintenance_state,paused", [("normal", False), ("announced", False), ("draining", True)])
def test_personal_progress_exposes_current_worker_availability_after_scope(monkeypatch, enabled, maintenance_state, paused):
    eng = _Engine()
    eng.conn.maintenance_state = maintenance_state
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {"user_id": "member-1"}))
    calls = []

    def progress(conn, home, user, provider):
        assert conn is eng.conn
        assert (home, user, provider) == ("home-1", "member-1", "lidl")
        calls.append("scoped-progress")
        return {"run_id": "run-1", "scan_complete": True, "queue_completed": False,
                "total": 32, "processed": 31}

    def flag(conn, key):
        assert conn is eng.conn
        assert key == routes.FEATURE_FLAG_RETAILER_AUTO_IMPORT
        calls.append("flag")
        return enabled

    monkeypatch.setattr(routes, "read_personal_history_progress", progress)
    monkeypatch.setattr(routes, "is_platform_feature_enabled", flag)
    result = routes.get_personal_history_progress(provider="lidl", authorization="current")
    assert result["auto_import_enabled"] is enabled
    assert result["queue_completed"] is False
    assert result["processed"] == 31 and result["run_id"] == "run-1"
    assert calls == ["scoped-progress", "flag"]
    assert result["maintenance_paused"] is paused
    assert eng.conn.captured == [("SELECT STATE FROM MAINTENANCE_CONTROL WHERE ID=1", None)]


def test_personal_progress_does_not_expose_flag_without_personal_scope(monkeypatch):
    eng = _Engine()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {}))
    monkeypatch.setattr(routes, "is_platform_feature_enabled",
                        lambda *_: pytest.fail("Unauthorized flag read"))
    with pytest.raises(HTTPException) as exc:
        routes.get_personal_history_progress(provider="jumbo", authorization="current")
    assert exc.value.status_code == 403
    assert eng.conn.captured == []

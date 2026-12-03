"""Import-queue status must use the current personal owner, not only the household."""
from uuid import uuid4

from app.api import retailer_receipt_routes as routes


class _Result:
    def __init__(self, rows):
        self.rows = rows
    def mappings(self):
        return self
    def all(self):
        return self.rows


class _Conn:
    def __init__(self):
        self.captured = []
    def execute(self, query, params):
        sql = " ".join(str(query).split()).upper()
        self.captured.append((sql, params))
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


def test_admin_still_has_household_receipt_status(monkeypatch):
    eng = _Engine()
    monkeypatch.setattr(routes, "engine", eng)
    monkeypatch.setattr(routes, "_ah_account_scope", lambda _: ("home-1", {}))
    queue = str(uuid4())
    data = routes.get_structured_retailer_receipt_queue_status(ids=queue, authorization="current")
    assert len(data["items"]) == 1
    sql, params = eng.conn.captured[-1]
    assert "PERSONAL_RETAILER_HISTORY_QUEUE" not in sql
    assert "user_id" not in params

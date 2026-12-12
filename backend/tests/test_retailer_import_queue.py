"""Contract tests for encrypted staging; no receipt or production DB writes."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.integrations.retailer_receipts import RetailerReceiptEnvelope
from app.services import retailer_import_queue as queue


def _lidl(receipt_id: str) -> RetailerReceiptEnvelope:
    return RetailerReceiptEnvelope(
        provider="lidl", external_receipt_id=receipt_id,
        receipt={"id": receipt_id, "products": [{"name": "Test", "quantity": 1}]},
    )


class _Rows:
    def __init__(self, result):
        self.result = result

    def mappings(self):
        return self

    def first(self):
        return self.result

    def one(self):
        assert self.result is not None
        return self.result


class _Connection:
    def __init__(self):
        self.rows = {}
        self.statements = []

    def execute(self, statement, parameters):
        sql = str(statement)
        self.statements.append((sql, parameters))
        identity = (parameters["household_id"], parameters["provider"],
                    parameters["external_receipt_id"], parameters["payload_sha256"])
        if "INSERT INTO retailer_import_queue" in sql:
            if identity in self.rows:
                return _Rows(None)
            self.rows[identity] = {"id": parameters["id"], "status": "pending"}
        elif "SELECT id,status FROM retailer_import_queue" not in sql:
            raise AssertionError("Unexpected database write or read")
        return _Rows(self.rows[identity])


class _Database:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self):
        self.connection = _Connection()
        self.transactions = 0

    def begin(self):
        database = self

        class Transaction:
            def __enter__(self):
                database.transactions += 1
                return database.connection

            def __exit__(self, *_args):
                return None

        return Transaction()


def test_lidl_staging_is_encrypted_household_scoped_and_idempotent(monkeypatch):
    crypto = Fernet(Fernet.generate_key())
    monkeypatch.setattr(queue, "_fernet", lambda: crypto)
    db = _Database()
    first = queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[_lidl("87654321")])
    again = queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[_lidl("87654321")])
    other = queue.stage_confirmed_receipts(db, household_id="home-B", envelopes=[_lidl("87654321")])
    assert first == again
    assert first[0]["status"] == "pending"
    assert other[0]["queue_id"] != first[0]["queue_id"]
    assert db.transactions == 3
    assert len(db.connection.rows) == 2
    params = next(parameters for sql, parameters in db.connection.statements
                  if "INSERT INTO retailer_import_queue" in sql)
    assert "87654321" not in params["payload_ciphertext"]
    decrypted = json.loads(crypto.decrypt(params["payload_ciphertext"].encode()))
    assert decrypted["external_receipt_id"] == "87654321"
    assert params["household_id"] == "home-A"


def test_batch_rejects_invalid_input_before_db_write(monkeypatch):
    db = _Database()
    monkeypatch.setattr(queue, "_fernet", lambda: (_ for _ in ()).throw(AssertionError("no crypto expected")))
    with pytest.raises(ValueError, match="afzonderlijk"):
        queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[_lidl("12345678"), _lidl("87654321")])
    with pytest.raises(ValueError, match="Dubbel"):
        queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[_lidl("12345678"), _lidl("12345678")])
    with pytest.raises(ValueError, match="te grote"):
        queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[_lidl(str(n + 10000000)) for n in range(11)])
    assert db.transactions == 0


def test_queue_does_not_accept_non_postgres_or_ah():
    db = _Database()
    db.dialect = SimpleNamespace(name="sqlite")
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[_lidl("12345678")])
    db.dialect = SimpleNamespace(name="postgresql")
    with pytest.raises(ValueError, match="Alleen bevestigde"):
        queue.stage_confirmed_receipts(db, household_id="home-A", envelopes=[
            RetailerReceiptEnvelope(provider="ah", external_receipt_id="AH42", receipt={}),
        ])
    assert db.transactions == 0


def test_personal_receipts_require_exact_run_before_staging(monkeypatch):
    from app.services import personal_retailer_history_service as history
    db = _Database()
    crypto = Fernet(Fernet.generate_key())
    monkeypatch.setattr(queue, "_fernet", lambda: crypto)
    with pytest.raises(ValueError, match="exacte importregistratie"):
        queue.stage_confirmed_receipts(db, household_id="home-A", user_id="user-A",
                                       envelopes=[_lidl("87654321")])
    assert db.transactions == 0

    def stale(*_args):
        raise ValueError("Persoonlijke winkelimport is verlopen")

    monkeypatch.setattr(history, "require_open_personal_history_run", stale)
    with pytest.raises(ValueError, match="verlopen"):
        queue.stage_confirmed_receipts(db, household_id="home-A", user_id="user-A",
            run_id="00000000-0000-4000-8000-000000000001", envelopes=[_lidl("87654321")])
    assert not db.connection.rows and not db.connection.statements


def test_personal_ack_uses_exact_owner_and_shared_household_dedup(monkeypatch):
    from app.services import personal_retailer_history_service as history
    db = _Database()
    crypto = Fernet(Fernet.generate_key())
    monkeypatch.setattr(queue, "_fernet", lambda: crypto)
    owners = []
    def lock(_conn, household_id, user_id, provider, run_id):
        owner = dict(household_id=household_id, user_id=user_id, provider=provider, run_id=run_id)
        return owner, {}
    monkeypatch.setattr(history, "require_open_personal_history_run", lock)
    monkeypatch.setattr(history, "record_personal_queue",
                        lambda _conn, owner, qid: owners.append((owner, qid)))
    run_a = "00000000-0000-4000-8000-000000000001"
    run_b = "00000000-0000-4000-8000-000000000002"
    first = queue.stage_confirmed_receipts(db, household_id="home-A", user_id="user-A",
        run_id=run_a, envelopes=[_lidl("87654321")])
    second = queue.stage_confirmed_receipts(db, household_id="home-A", user_id="user-B",
        run_id=run_b, envelopes=[_lidl("87654321")])
    assert first == second and len(db.connection.rows) == 1
    assert [(owner["user_id"], owner["run_id"], qid) for owner, qid in owners] == [
        ("user-A", run_a, first[0]["queue_id"]), ("user-B", run_b, first[0]["queue_id"]),
    ]


def test_staging_wakes_existing_worker_only_after_success(monkeypatch):
    from app.api import retailer_receipt_routes as routes
    from unittest.mock import Mock
    events = []
    notify = Mock(side_effect=lambda: events.append("wake"))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(retailer_import_notify=notify)))
    monkeypatch.setattr(routes, "_bound_retailer_scope", lambda *_: ("home", {"user_id": "user"}))
    def committed(*args, **kwargs):
        events.append("commit")
        return [{"queue_id": "synthetic-queue", "status": "pending"}]
    monkeypatch.setattr(routes, "stage_confirmed_receipts", committed)
    kwargs = dict(authorization="session", x_inhuis_expected_user="user",
                  x_inhuis_expected_household="home", x_inhuis_retailer_run="run", request=request)
    result = routes.stage_structured_retailer_receipts([_lidl("12345678")], **kwargs)
    assert events == ["commit", "wake"]
    assert result["import_completed"] is False
    def failed(*args, **kwargs):
        raise ValueError("not committed")
    monkeypatch.setattr(routes, "stage_confirmed_receipts", failed)
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        routes.stage_structured_retailer_receipts([_lidl("12345678")], **kwargs)
    notify.assert_called_once()


def test_idle_worker_wakes_without_waiting_for_poll(monkeypatch, tmp_path):
    import asyncio
    from app.services import retailer_import_queue_worker as worker
    async def exercise():
        stop, wake, first_idle, next_claim = (asyncio.Event() for _ in range(4))
        loop = asyncio.get_running_loop()
        calls = []
        def process(*args):
            calls.append(1)
            if len(calls) == 1:
                loop.call_soon_threadsafe(first_idle.set)
            else:
                loop.call_soon_threadsafe(next_claim.set)
            return False
        monkeypatch.setattr(worker, "QUEUE_STARTUP_DELAY_SECONDS", 0.001)
        monkeypatch.setattr(worker, "QUEUE_POLL_SECONDS", 30)
        monkeypatch.setattr(worker, "process_one_staged_receipt", process)
        task = asyncio.create_task(worker.run_retailer_import_queue(None, tmp_path, stop, wake))
        try:
            await asyncio.wait_for(first_idle.wait(), 2)
            wake.set()
            await asyncio.wait_for(next_claim.wait(), 2)
            assert len(calls) == 2
        finally:
            stop.set()
            wake.set()
            await asyncio.wait_for(task, 2)
    asyncio.run(exercise())

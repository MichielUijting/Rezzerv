"""Pure AH background sync authority checks: no PostgreSQL or retailer connection."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest

from app.services import ah_receipt_background_sync as worker
from app.services import ah_receipt_sync_service as sync_service


def test_due_calculation_rejects_unknown_and_recent_states():
    now = datetime.now(timezone.utc)
    assert worker._due(None, now)
    assert worker._due(now - timedelta(hours=2), now)
    assert not worker._due(now - timedelta(minutes=2), now)
    assert not worker._due("unrecognized value", now)
    assert worker._lock_key("household-a") == worker._lock_key("household-a")
    assert worker._lock_key("household-a") != worker._lock_key("household-b")


class FakeResult:
    def __init__(self, rows=None, value=None):
        self.rows = rows or []
        self.value = value

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def scalar(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value

    def first(self):
        return {'enabled': self.value}


class FakeConnection:
    def __init__(self, engine):
        self.engine = engine

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def commit(self):
        pass

    def execute(self, stmt, values=None):
        sql = str(stmt)
        if "SELECT state FROM maintenance_control" in sql:
            return FakeResult(value=self.engine.maintenance_state)
        if "FROM platform_feature_flags" in sql:
            return FakeResult(value=self.engine.imports_enabled)
        if "SELECT household_id, last_sync_at" in sql:
            assert "FROM personal_retailer_account_credentials" in sql
            assert "FROM retailer_account_credentials" not in sql
            return FakeResult(rows=self.engine.rows)
        if "pg_try_advisory_lock" in sql:
            return FakeResult(value=self.engine.lock_enabled)
        if "pg_advisory_unlock" in sql:
            return FakeResult(value=True)
        if "SELECT s.setting_value FROM personal_retailer_account_credentials" in sql:
            return FakeResult(value=self.engine.ah_proofs.get((values["household_id"], values["user_id"])))
        if "SELECT setting_value FROM household_settings" in sql:
            assert "household_id = :household_id" in sql
            assert "setting_key = :setting_key" in sql
            return FakeResult(value=self.engine.onboarding.get((values["household_id"], values["setting_key"])))
        if "SELECT last_sync_at" in sql:
            assert "FROM personal_retailer_account_credentials" in sql
            assert "AND user_id = :user_id" in sql
            assert values["user_id"]
            return FakeResult(value=self.engine.refreshed_at)
        raise AssertionError("Unexpected SQL")


class FakeEngine:
    def __init__(self, rows, lock_enabled=True, refreshed_at=None, dialect="postgresql", maintenance_state="normal", imports_enabled=True):
        self.dialect = SimpleNamespace(name=dialect)
        self.rows = rows
        self.lock_enabled = lock_enabled
        self.refreshed_at = refreshed_at
        self.maintenance_state = maintenance_state
        self.imports_enabled = imports_enabled
        self.onboarding = {}
        self.ah_proofs = {}

    def connect(self):
        return FakeConnection(self)


def test_platform_import_pause_skips_new_ah_sync_and_resumes(monkeypatch, tmp_path):
    engine = FakeEngine([{"household_id": "household-a", "last_sync_at": None, "user_id": "member-1"}], imports_enabled=False)
    calls = []
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_args, **_kwargs: calls.append("import"))
    assert worker.sync_due_ah_households(engine, tmp_path)["due"] == 0
    assert calls == []
    engine.imports_enabled = True
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 1
    assert calls == ["import"]


def test_background_worker_processes_only_due_households(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    engine = FakeEngine([
        {"household_id": "household-a", "last_sync_at": now - timedelta(hours=2), "user_id": "member-1"},
        {"household_id": "household-b", "last_sync_at": now - timedelta(minutes=2), "user_id": "member-1"},
    ])
    processed = []
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda _e, _root, household_id, **_kwargs: processed.append(household_id))
    result = worker.sync_due_ah_households(engine, tmp_path)
    assert processed == ["household-a"]
    assert result == {"due": 1, "completed": 1, "failed": 0, "locked": 0}


def test_pending_onboarding_owns_first_import_and_other_member_is_not_blocked(monkeypatch, tmp_path):
    from app.services.store_onboarding_progress_service import _personal_key
    engine = FakeEngine([
        {"household_id": "home", "last_sync_at": None, "user_id": "invitee"},
        {"household_id": "home", "last_sync_at": None, "user_id": "admin"},
    ])
    calls = []
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_a, **kw: calls.append(kw["user_id"]))
    key = ("home", _personal_key("invitee"))
    engine.onboarding[key] = json.dumps({"selected": ["ah"], "results": {"ah": "failed"}, "pending": True})
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 1
    assert calls == ["admin"]
    engine.onboarding[key] = json.dumps({"selected": ["ah"], "results": {"ah": "success"}, "pending": False})
    calls.clear()
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 2
    assert calls == ["invitee", "admin"]


def test_background_worker_skips_locked_and_refreshed_households(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    rows = [{"household_id": "household-a", "last_sync_at": now - timedelta(hours=2), "user_id": "member-1"}]
    processed = []
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda _e, _root, household_id, **_kwargs: processed.append(household_id))
    locked = worker.sync_due_ah_households(FakeEngine(rows, lock_enabled=False), tmp_path)
    refreshed = worker.sync_due_ah_households(FakeEngine(rows, refreshed_at=now), tmp_path)
    assert locked["locked"] == 1
    assert refreshed["completed"] == 0
    assert processed == []


def test_background_worker_never_runs_without_postgresql(monkeypatch, tmp_path):
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("unexpected write")))
    result = worker.sync_due_ah_households(FakeEngine([], dialect="sqlite"), tmp_path)
    assert result["completed"] == 0


def test_registered_writer_requires_maintenance_admission():
    # The inner function is covered by the existing writer_operation contract.
    assert hasattr(worker._admitted_ah_sync, "__wrapped__")
    assert worker.AH_AUTO_SYNC_LIMIT == 100


def test_background_scheduler_pauses_during_maintenance(monkeypatch, tmp_path):
    engine = FakeEngine([{"household_id": "household-a", "last_sync_at": None, "user_id": "member-1"}], maintenance_state="draining")
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("no import expected")))
    assert worker.sync_due_ah_households(engine, tmp_path) == {
        "due": 0, "completed": 0, "failed": 0, "locked": 0,
    }
    engine.maintenance_state = "normal"
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_args, **_kwargs: None)
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 1


def test_drain_between_households_does_not_start_next_import(monkeypatch, tmp_path):
    engine = FakeEngine([
        {"household_id": "household-a", "last_sync_at": None, "user_id": "member-1"},
        {"household_id": "household-b", "last_sync_at": None, "user_id": "member-1"},
    ])
    completed = []

    def first_only(_engine, _root, household_id, **_kwargs):
        completed.append(household_id)
        engine.maintenance_state = "draining"

    monkeypatch.setattr(worker, "_admitted_ah_sync", first_only)
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 1
    assert completed == ["household-a"]


def test_app_shutdown_finishes_current_household_but_skips_next(monkeypatch, tmp_path):
    engine = FakeEngine([
        {"household_id": "household-a", "last_sync_at": None, "user_id": "member-1"},
        {"household_id": "household-b", "last_sync_at": None, "user_id": "member-1"},
    ])
    stopped = False
    completed = []

    def finish_first(_engine, _root, household_id, **_kwargs):
        nonlocal stopped
        completed.append(household_id)
        stopped = True

    monkeypatch.setattr(worker, "_admitted_ah_sync", finish_first)
    result = worker.sync_due_ah_households(engine, tmp_path, lambda: stopped)
    assert result["completed"] == 1
    assert completed == ["household-a"]


def test_known_preimport_failure_is_completed_without_claiming_sync_success(monkeypatch, tmp_path):
    def unavailable(*_args, **_kwargs):
        raise sync_service.AHPreImportFailure("No import started")

    monkeypatch.setattr(sync_service, "sync_ah_receipts", unavailable)
    outcomes = []
    monkeypatch.setattr(worker, "try_save_ah_outcome",
                        lambda _e, h, u, **kw: outcomes.append((h, u, kw)))
    assert worker._admitted_ah_sync.__wrapped__(None, tmp_path, "household-a", user_id="member-a") is False
    assert outcomes == [("household-a", "member-a", {"failure": "sync_unavailable"})]


def test_unclassified_import_failure_must_remain_unresolved(monkeypatch, tmp_path):
    def interrupted(*_args, **_kwargs):
        raise RuntimeError("unknown state after import started")

    monkeypatch.setattr(sync_service, "sync_ah_receipts", interrupted)
    monkeypatch.setattr(worker, "try_save_ah_outcome",
                        lambda *_args, **_kw: pytest.fail("unresolved import must not become a completed outcome"))
    with pytest.raises(RuntimeError, match="unknown state"):
        worker._admitted_ah_sync.__wrapped__(None, tmp_path, "household-a")


def test_preimport_failure_counts_as_failed_scheduler_attempt(monkeypatch, tmp_path):
    engine = FakeEngine([{"household_id": "household-a", "last_sync_at": None, "user_id": "member-1"}])
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_args, **_kwargs: False)
    assert worker.sync_due_ah_households(engine, tmp_path) == {
        "due": 1, "completed": 0, "failed": 1, "locked": 0
    }


def test_receipt_list_error_is_explicitly_preimport(monkeypatch, tmp_path):
    monkeypatch.setattr(sync_service, "get_ah_session", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(sync_service, "save_ah_session", lambda *_args, **_kwargs: pytest.fail("unexpected mutation"))

    class UnavailableClient:
        def list_receipts(self, *_args, **_kwargs):
            raise OSError("retailer unavailable")

    with pytest.raises(sync_service.AHPreImportFailure) as failure:
        sync_service.sync_ah_receipts(
            None, tmp_path, household_id="household-a", client=UnavailableClient(),
            classify_preimport_failures=True,
        )
    assert failure.value.diagnostic_code == "sync_list_transport_failed"
    with pytest.raises(OSError, match="retailer unavailable"):
        sync_service.sync_ah_receipts(None, tmp_path, household_id="household-a", client=UnavailableClient())


def test_missing_or_unreadable_ah_session_is_preimport(monkeypatch, tmp_path):
    monkeypatch.setattr(sync_service, "get_ah_session", lambda *_args, **_kwargs: None)
    with pytest.raises(ValueError, match="niet gekoppeld"):
        sync_service.sync_ah_receipts(None, tmp_path, household_id="household-a", client=object())
    with pytest.raises(sync_service.AHPreImportFailure) as failure:
        sync_service.sync_ah_receipts(
            None, tmp_path, household_id="household-a", client=object(),
            classify_preimport_failures=True,
        )
    assert failure.value.diagnostic_code == "sync_session_missing"

    def unreadable(*_args):
        raise ValueError("invalid session material")

    monkeypatch.setattr(sync_service, "get_ah_session", unreadable)
    with pytest.raises(sync_service.AHPreImportFailure) as failure:
        sync_service.sync_ah_receipts(
            None, tmp_path, household_id="household-a", client=object(),
            classify_preimport_failures=True,
        )
    assert failure.value.diagnostic_code == "sync_session_read_failed"


def test_immediate_onboarding_sync_is_household_scoped(monkeypatch, tmp_path):
    engine = FakeEngine([{"household_id": "household-a", "last_sync_at": None, "user_id": "member-1"},
                         {"household_id": "household-b", "last_sync_at": None, "user_id": "member-1"}])
    calls = []
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda _e, _r, owner, **_kwargs: calls.append(owner))
    assert worker.sync_due_ah_households(engine, tmp_path, only_household_id="household-b")["completed"] == 1
    assert calls == ["household-b"]


def test_background_worker_keeps_personal_accounts_separate(monkeypatch, tmp_path):
    engine = FakeEngine([
        {"household_id": "household-a", "last_sync_at": None, "user_id": None},
        {"household_id": "household-a", "last_sync_at": None, "user_id": "member-a"},
        {"household_id": "household-a", "last_sync_at": None, "user_id": "member-b"},
    ])
    calls = []
    def capture(_engine, _root, household_id, *, user_id=None):
        calls.append((household_id, user_id))
        return True
    monkeypatch.setattr(worker, "_admitted_ah_sync", capture)
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 2
    assert calls == [("household-a", "member-a"), ("household-a", "member-b")]


def test_background_invitation_expiry_uses_canonical_lifecycle(monkeypatch):
    from app.services import household_invitation_service
    from contextlib import contextmanager
    engine = FakeEngine([], imports_enabled=False)
    calls = []

    @contextmanager
    def begin():
        connection = object()
        calls.append(("begin", connection))
        yield connection

    engine.begin = begin
    monkeypatch.setattr(household_invitation_service, "expire_pending_invitations",
                        lambda connection: calls.append(("expire", connection)) or 2)
    assert worker._expire_due_invitations.__wrapped__(engine) == 2
    assert calls[0][0] == "begin"
    assert calls[1] == ("expire", calls[0][1])


def test_background_invitation_expiry_needs_postgresql():
    engine = FakeEngine([], dialect="sqlite", imports_enabled=False)
    assert worker._expire_due_invitations.__wrapped__(engine) == 0


def test_background_expiry_independent_of_ah_feature_flag(monkeypatch, tmp_path):
    import asyncio
    engine = FakeEngine([], imports_enabled=False)
    calls = []

    async def once():
        stop = asyncio.Event()
        async def fake_to_thread(callback, *args):
            if callback is worker._expire_due_invitations:
                calls.append("expiry")
                stop.set()
                return 0
            if callback is worker._imports_allowed:
                return False
            raise AssertionError("Unexpected background callback")

        monkeypatch.setattr(worker.asyncio, "to_thread", fake_to_thread)
        monkeypatch.setattr(worker, "AH_AUTO_SYNC_STARTUP_DELAY_SECONDS", 0)
        await worker.run_ah_background_sync(engine, tmp_path, stop)

    asyncio.run(once())
    assert calls == ["expiry"]


def test_background_import_outcome_uses_exact_owner_and_never_retries_on_diagnostic_failure(monkeypatch, tmp_path):
    result = {"receipts_processed": 1, "receipts_failed": 0}
    calls = []
    def sync(_engine, _root, **kwargs):
        calls.append(("sync", kwargs["household_id"], kwargs.get("user_id")))
        return result
    def save(_engine, household_id, user_id, **kwargs):
        calls.append(("outcome", household_id, user_id, kwargs))
        return False
    monkeypatch.setattr(sync_service, "sync_ah_receipts", sync)
    monkeypatch.setattr(worker, "try_save_ah_outcome", save)
    assert worker._admitted_ah_sync.__wrapped__(None, tmp_path, "household-a", user_id="member-a") is True
    assert calls == [
        ("sync", "household-a", "member-a"),
        ("outcome", "household-a", "member-a", {"result": result}),
    ]


def test_shared_manual_lock_is_nonblocking_and_released(tmp_path):
    engine = FakeEngine([], lock_enabled=False)
    with worker.ah_household_sync_lock(engine, "household-a") as acquired:
        assert acquired is False
    engine.lock_enabled = True
    with worker.ah_household_sync_lock(engine, "household-a") as acquired:
        assert acquired is True


def test_partial_onboarding_retries_full_history_only_after_completion(monkeypatch, tmp_path):
    from app.services.store_onboarding_progress_service import _personal_key
    engine = FakeEngine([{"household_id": "home", "last_sync_at": None, "user_id": "invitee"}])
    engine.onboarding[("home", _personal_key("invitee"))] = json.dumps(
        {"selected": ["ah"], "results": {"ah": "partial"}, "pending": False})
    engine.ah_proofs[("home", "invitee")] = json.dumps({"status": "partial", "found": 431, "failed": 8})
    calls = []
    monkeypatch.setattr(worker, "_admitted_ah_sync", lambda *_a, **kw: calls.append(kw))
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 1
    assert calls[-1] == {"user_id": "invitee", "full_history": True}
    engine.ah_proofs[("home", "invitee")] = "true"
    assert worker.sync_due_ah_households(engine, tmp_path)["completed"] == 1
    assert calls[-1] == {"user_id": "invitee"}


def test_safe_preimport_category_is_saved_for_exact_owner(monkeypatch, tmp_path):
    import httpx
    def unavailable(*_args, **_kwargs):
        raise sync_service.AHPreImportFailure("private source detail", diagnostic_code="sync_list_timeout")
    monkeypatch.setattr(sync_service, "sync_ah_receipts", unavailable)
    outcomes = []
    monkeypatch.setattr(worker, "try_save_ah_outcome",
                        lambda _e, h, u, **kw: outcomes.append((h, u, kw)))
    assert worker._admitted_ah_sync.__wrapped__(None, tmp_path, "household-a", user_id="member-a") is False
    assert outcomes == [("household-a", "member-a", {"failure": "sync_unavailable",
                                                    "sync_diagnostic": "sync_list_timeout"})]
    request = httpx.Request("GET", "https://example.test/never-requested")
    for status, code in [(401, "sync_list_auth_rejected"), (403, "sync_list_auth_rejected"),
                         (429, "sync_list_rate_limited"), (503, "sync_list_server_error"),
                         (400, "sync_list_http_rejected")]:
        exc = httpx.HTTPStatusError("private message", request=request,
                                    response=httpx.Response(status, request=request))
        assert sync_service._safe_ah_list_failure_code(exc) == code
    assert sync_service._safe_ah_list_failure_code(httpx.ReadTimeout("private")) == "sync_list_timeout"
    assert sync_service._safe_ah_list_failure_code(ValueError("private")) == "sync_list_response_unverified"

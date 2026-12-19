"""Private article recognition: security, maintenance, evidence and job bounds.

No test connects to an existing household database.
"""
from types import SimpleNamespace

import pytest

from app.services.article_recognition_service_actor import (
    SERVICE_ACTOR_ID, validate_recognition_actor,
)
from app.services import article_recognition_background_worker as worker


class Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalar_one(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.value


class Conn:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self, state="normal", locked=True, households=()):
        self.state, self.locked = state, locked
        self.households = sorted(households)
        self.statements = []
        self.commits = 0
        self.rollbacks = 0
        self.phase_commits = 0
        self.session_locked = False
        self.invalidated = False

    def commit(self):
        self.phase_commits += 1

    def rollback(self):
        pass

    def invalidate(self):
        self.invalidated = True

    def begin_nested(self):
        def commit():
            self.commits += 1
        def rollback():
            self.rollbacks += 1
        return SimpleNamespace(commit=commit, rollback=rollback)

    def execute(self, sql, params=None):
        query = str(sql)
        self.statements.append((query, params))
        if "maintenance_control" in query:
            return Result(self.state)
        if "pg_try_advisory_lock" in query:
            self.session_locked = self.locked
            return Result(self.locked)
        if "pg_advisory_unlock" in query:
            result = self.session_locked
            self.session_locked = False
            return Result(result)
        if "FROM household_receipt_history_cutovers" in query:
            assert "WHERE EXISTS" in query and "inventory_events" in query
            return Result([])
        if "JOIN global_product_consumable_decisions" in query:
            assert "ha.household_id > :after" in query
            return Result([h for h in self.households if h > params["after"]][:params["limit"]])
        raise AssertionError("Unexpected database query")


def test_system_actor_cannot_be_injected_as_a_superuser():
    validate_recognition_actor("real-user-id", "platform_user")
    validate_recognition_actor(SERVICE_ACTOR_ID, "system_service")
    with pytest.raises(ValueError):
        validate_recognition_actor("member", "system_service")
    with pytest.raises(ValueError):
        validate_recognition_actor(SERVICE_ACTOR_ID, "platform_user")
    with pytest.raises(ValueError):
        validate_recognition_actor("", "system_service")
    with pytest.raises(ValueError):
        validate_recognition_actor(None, "platform_user")
    with pytest.raises(ValueError):
        validate_recognition_actor("real-user-id", "unknown")


@pytest.mark.parametrize("state", ["locked", "draining", "blocked", None])
def test_maintenance_gate_denies_background_writes(monkeypatch, state):
    from app.services import automatic_curated_identity_matching_service as curated
    from app.services import proven_exact_receipt_name_service as exact
    monkeypatch.setattr(curated, "automatically_match_curated_receipts",
                        lambda *a, **kw: pytest.fail("No writes during maintenance"))
    monkeypatch.setattr(exact, "automatically_match_proven_exact_names",
                        lambda *a, **kw: pytest.fail("No writes during maintenance"))
    conn = Conn(state=state)
    assert worker.perform_recognition_pass(conn)["status"] == "paused"
    assert len(conn.statements) == 1


def test_busy_global_lock_does_not_start_parallel_matching(monkeypatch):
    from app.services import automatic_curated_identity_matching_service as curated
    monkeypatch.setattr(curated, "automatically_match_curated_receipts",
                        lambda *a, **kw: pytest.fail("Global lock not acquired"))
    assert worker.perform_recognition_pass(Conn(locked=False))["status"] == "busy"


def test_matching_uses_only_private_service_actor_and_existing_authorities(monkeypatch):
    from app.services import automatic_curated_identity_matching_service as curated
    from app.services import proven_exact_receipt_name_service as exact
    calls = []

    def family(conn, *, actor_id, actor_type):
        calls.append(("curated", actor_id, actor_type))
        return {"ok": True, "linked": 1, "barcode_written": False,
                "synonyms_created": 0, "limit_reached": False}

    def names(conn, *, actor_id, actor_type):
        calls.append(("exact", actor_id, actor_type))
        return {"ok": True, "linked": 2, "barcode_written": False,
                "limit_reached": False}

    monkeypatch.setattr(curated, "automatically_match_curated_receipts", family)
    monkeypatch.setattr(exact, "automatically_match_proven_exact_names", names)
    outcome = worker.perform_recognition_pass(Conn())
    assert outcome == {
        "status": "applied", "linked": 3, "limit_reached": False,
        "historical_auto_stock": {
            "processed": 0, "created": 0, "revised": 0,
            "skipped": 0, "failed": 0, "status": "checked",
        },
        "catalog_consumable_sync": {
            "processed": 0, "updated": 0, "failed": 0, "status": "checked",
        },
    }
    assert calls == [
        ("curated", SERVICE_ACTOR_ID, "system_service"),
        ("exact", SERVICE_ACTOR_ID, "system_service"),
    ]


@pytest.mark.parametrize("response", [
    {"ok": False, "linked": 0, "barcode_written": False},
    {"ok": True, "linked": 0, "barcode_written": True},
    {"ok": True, "linked": 1, "barcode_written": False, "synonyms_created": 1},
])
def test_internal_match_result_must_not_claim_unsafe_success(monkeypatch, response):
    from app.services import automatic_curated_identity_matching_service as curated
    from app.services import proven_exact_receipt_name_service as exact
    monkeypatch.setattr(curated, "automatically_match_curated_receipts",
                        lambda *a, **kw: response)
    monkeypatch.setattr(exact, "automatically_match_proven_exact_names",
                        lambda *a, **kw: {"ok": True, "linked": 0, "barcode_written": False})
    with pytest.raises(RuntimeError, match="veilig"):
        worker.perform_recognition_pass(Conn())


def test_sqlite_cannot_execute_private_postgresql_matching():
    conn = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
    assert worker.perform_recognition_pass(conn)["status"] == "unavailable"


def test_postcommit_wake_uses_no_user_or_product_arguments():
    worker._RECEIPT_COMMITTED.clear()
    worker.signal_receipt_committed()
    assert worker._RECEIPT_COMMITTED.is_set()
    worker.signal_receipt_committed()
    assert worker._RECEIPT_COMMITTED.is_set()
    worker._RECEIPT_COMMITTED.clear()



def test_ingest_and_reparse_signal_only_after_transaction_scope():
    """Regressions must not make automatic matching part of a bon DB commit."""
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "services"
              / "receipt_service.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    for function_name in ("ingest_receipt", "reparse_receipt"):
        function = next(node for node in module.body
                        if isinstance(node, ast.FunctionDef)
                        and node.name == function_name)
        transaction_blocks = [node for node in function.body
                              if isinstance(node, ast.With)
                              and any(isinstance(context.context_expr, ast.Call)
                                      and isinstance(context.context_expr.func, ast.Attribute)
                                      and context.context_expr.func.attr == "begin"
                                      for context in node.items)]
        assert transaction_blocks, function_name
        trigger_blocks = [node for node in function.body
                          if isinstance(node, ast.If)
                          and any(isinstance(child, ast.Call)
                                  and isinstance(child.func, ast.Name)
                                  and child.func.id == "signal_receipt_committed"
                                  for child in ast.walk(node))]
        assert len(trigger_blocks) == 1, function_name
        assert trigger_blocks[0].lineno > max(node.end_lineno for node in transaction_blocks)
        assert any(isinstance(node, ast.Return) for node in function.body
                   if node.lineno > trigger_blocks[0].end_lineno)



def test_catalog_identity_confirmation_only_wakes_after_successful_write():
    """A failed HTTP confirmation never schedules a supposedly confirmed proof."""
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "api"
              / "catalog_routes.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    expected = {
        "confirm_ed2_manual_receipt_match": 1,
        "materialize_existing_ed2_manual_barcodes": 1,
        "save_ed2_manual_barcode": 3,
    }
    for name, expected_signals in expected.items():
        function = next(n for n in module.body
                        if isinstance(n, ast.FunctionDef) and n.name == name)
        signals = [n for n in ast.walk(function)
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id == "signal_receipt_committed"]
        assert len(signals) == expected_signals, name
        transactions = [n for n in ast.walk(function)
                        if isinstance(n, ast.With)
                        and any(isinstance(item.context_expr, ast.Call)
                                and isinstance(item.context_expr.func, ast.Attribute)
                                and item.context_expr.func.attr == "begin"
                                for item in n.items)]
        assert transactions, name
        for signal in signals:
            assert not any(t.lineno < signal.lineno < t.end_lineno for t in transactions), name


def test_catalog_classification_keyset_sweep_reaches_later_households_after_failure(monkeypatch):
    from app.services import automatic_curated_identity_matching_service as curated
    from app.services import proven_exact_receipt_name_service as exact
    from app.services import household_consumable_review as classification
    for module, name in ((curated, "automatically_match_curated_receipts"),
                         (exact, "automatically_match_proven_exact_names")):
        monkeypatch.setattr(module, name, lambda *a, **kw: {
            "ok": True, "linked": 0, "barcode_written": False,
            "synonyms_created": 0, "limit_reached": False,
        })
    owners = [f"h{i:04d}" for i in range(405)]
    attempted = []
    def sync(conn, *, household_id):
        attempted.append(household_id)
        if household_id == owners[0]:
            raise ValueError("Unsafe existing history")
        return 1
    monkeypatch.setattr(classification, "sync_confirmed_catalog_consumables", sync)
    conn = Conn(households=owners)
    cursor = ""
    reports = []
    for _ in range(3):
        report = worker.perform_recognition_pass(conn, classification_after=cursor)["catalog_consumable_sync"]
        reports.append(report)
        cursor = report.get("next_after", "")
    assert attempted == owners
    assert [r["processed"] for r in reports] == [199, 200, 5]
    assert [r["failed"] for r in reports] == [1, 0, 0]
    assert [r["status"] for r in reports] == ["page_remaining", "page_remaining", "checked"]
    assert conn.commits == 404 and conn.rollbacks == 1
    assert not cursor
    # A fresh sweep rechecks previously failed households and any new evidence.
    worker.perform_recognition_pass(conn)
    assert attempted[405] == owners[0]


def test_catalog_classification_continues_worker_without_new_matches(monkeypatch):
    import asyncio
    after = []
    def run(engine, *, classification_after=""):
        after.append(classification_after)
        return {"status": "applied", "linked": 0, "catalog_consumable_sync":
                {"next_after": "h0199"} if len(after) == 1 else {}}

    async def scenario():
        stop = asyncio.Event()
        async def thread_call(fn, *args, **kwargs):
            if fn == worker._RECEIPT_COMMITTED.wait:
                if len(after) >= 2:
                    stop.set()
                return True
            return fn(*args, **kwargs)
        monkeypatch.setattr(worker, "_STARTUP_DELAY_SECONDS", 0)
        monkeypatch.setattr(worker.asyncio, "to_thread", thread_call)
        monkeypatch.setattr(worker, "run_one_recognition_pass", run)
        await worker._recognition_worker(object(), stop)
        worker._RECEIPT_COMMITTED.clear()
    asyncio.run(scenario())
    assert after == ["", "h0199"]


def test_household_results_commit_before_next_household_and_session_lock_released(monkeypatch):
    from app.services import automatic_curated_identity_matching_service as curated
    from app.services import proven_exact_receipt_name_service as exact
    from app.services import historical_household_stock_writer as stock
    for module, name in ((curated, "automatically_match_curated_receipts"),
                         (exact, "automatically_match_proven_exact_names")):
        monkeypatch.setattr(module, name, lambda *a, **kw: {
            "ok": True, "linked": 0, "barcode_written": False,
            "synonyms_created": 0, "limit_reached": False,
        })
    class HistoryConn(Conn):
        def execute(self, sql, params=None):
            if "FROM household_receipt_history_cutovers" in str(sql):
                return Result(["first", "second"])
            return super().execute(sql, params)
    conn = HistoryConn()
    commits_at_start = []
    def refresh(c, *, household_id, attempt_evidence, progress_callback):
        assert c.session_locked
        from app.services.import_activity_service import read_import_activity
        progress_callback("receipt_lines", 7, 10)
        assert read_import_activity(("stock", household_id))["checked"] == 7
        commits_at_start.append((household_id, c.phase_commits))
        return {"created": 1}
    monkeypatch.setattr(stock, "refresh_automatic_historical_stock", refresh)
    report = worker.perform_recognition_pass(conn)
    assert commits_at_start == [("first", 2), ("second", 3)]
    assert report["historical_auto_stock"]["created"] == 2
    assert not conn.session_locked
    assert not conn.invalidated


def test_worker_lock_is_released_even_when_recognition_fails(monkeypatch):
    from app.services import automatic_curated_identity_matching_service as curated
    def fail(*a, **kw):
        raise ValueError("synthetic failure")
    monkeypatch.setattr(curated, "automatically_match_curated_receipts", fail)
    conn = Conn()
    with pytest.raises(ValueError):
        worker.perform_recognition_pass(conn)
    assert not conn.session_locked
    assert not conn.invalidated


def test_worker_retries_contention_without_quarter_hour_delay(monkeypatch):
    import asyncio
    waits = []
    calls = []
    def run(engine, *, classification_after=""):
        calls.append(True)
        return {"status": "busy"} if len(calls) == 1 else {"status": "applied", "linked": 0}
    async def scenario():
        stop = asyncio.Event()
        async def thread_call(fn, *args, **kwargs):
            if fn == worker._RECEIPT_COMMITTED.wait:
                waits.append(args[0])
                if len(waits) == 3:
                    stop.set()
                return True
            return fn(*args, **kwargs)
        monkeypatch.setattr(worker, "_STARTUP_DELAY_SECONDS", 0)
        monkeypatch.setattr(worker.asyncio, "to_thread", thread_call)
        monkeypatch.setattr(worker, "run_one_recognition_pass", run)
        await worker._recognition_worker(object(), stop)
        worker._RECEIPT_COMMITTED.clear()
    asyncio.run(scenario())
    assert waits == [worker._RETRY_INTERVAL_SECONDS, worker._CONTENTION_RETRY_SECONDS,
                     worker._RETRY_INTERVAL_SECONDS]



def test_changed_historical_input_retries_at_bounded_interval_without_new_matches(monkeypatch):
    import asyncio
    waits = []
    calls = []

    def run(engine, *, classification_after=""):
        calls.append(classification_after)
        return {"status": "applied", "linked": 0, "catalog_consumable_sync": {},
                "historical_auto_stock": {"retry_pending": len(calls) == 1}}

    async def scenario():
        stop = asyncio.Event()
        async def thread_call(fn, *args, **kwargs):
            if fn == worker._RECEIPT_COMMITTED.wait:
                waits.append(args[0])
                if len(waits) == 3:
                    stop.set()
                return True
            return fn(*args, **kwargs)

        monkeypatch.setattr(worker, "_STARTUP_DELAY_SECONDS", 0)
        monkeypatch.setattr(worker.asyncio, "to_thread", thread_call)
        monkeypatch.setattr(worker, "run_one_recognition_pass", run)
        try:
            await worker._recognition_worker(object(), stop)
        finally:
            worker._RECEIPT_COMMITTED.clear()

    asyncio.run(scenario())
    assert len(calls) == 2
    assert waits == [worker._RETRY_INTERVAL_SECONDS,
                     worker._CONTENTION_RETRY_SECONDS, worker._RETRY_INTERVAL_SECONDS]


def test_recent_ah_transfer_defers_only_its_historical_household_and_resumes(monkeypatch):
    from app.services import automatic_curated_identity_matching_service as curated
    from app.services import proven_exact_receipt_name_service as exact
    from app.services import historical_household_stock_writer as stock
    from app.services.import_activity_service import observe_import_activity
    for module, name in ((curated, "automatically_match_curated_receipts"),
                         (exact, "automatically_match_proven_exact_names")):
        monkeypatch.setattr(module, name, lambda *a, **kw: {
            "ok": True, "linked": 0, "barcode_written": False,
            "synonyms_created": 0, "limit_reached": False,
        })

    class HistoryConn(Conn):
        def execute(self, sql, params=None):
            if "FROM household_receipt_history_cutovers" in str(sql):
                return Result(["active", "other"])
            return super().execute(sql, params)

    attempted = []
    def refresh(conn, *, household_id, attempt_evidence, progress_callback):
        attempted.append(household_id)
        return {"created": 1}

    monkeypatch.setattr(stock, "refresh_automatic_historical_stock", refresh)
    conn = HistoryConn()
    with observe_import_activity(("ah", "active", "member")) as report:
        report("receipts", 20, 100)
        deferred = worker.perform_recognition_pass(conn)["historical_auto_stock"]
        assert attempted == ["other"]
        assert deferred["deferred_active_import"] == 1
        assert deferred["retry_pending"] is True
        report("receipts", 100, 100)
        resumed = worker.perform_recognition_pass(conn)["historical_auto_stock"]
    assert attempted == ["other", "active", "other"]
    assert resumed["processed"] == 2
    assert not resumed.get("retry_pending")

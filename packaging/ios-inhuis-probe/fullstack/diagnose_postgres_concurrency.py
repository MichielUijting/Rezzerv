"""PR763 isolated Intel-only diagnostic; never native proof or production telemetry."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import threading
import time
from urllib.parse import unquote, urlsplit

# Fixed categories and validated SQLSTATE only. Never emit exception strings,
# query text, database URL, credentials, response bodies, headers or fixture data.
ERROR_PATTERNS = (
    ("connection refused", "connection_refused"),
    ("timeout expired", "connect_timeout"),
    ("connection timed out", "connect_timeout"),
    ("too many clients", "connection_limit"),
    ("remaining connection slots", "connection_limit"),
    ("password authentication failed", "authentication_failed"),
    ("server closed the connection unexpectedly", "server_disconnected"),
    ("could not receive data from server", "receive_failed"),
    ("cannot assign requested address", "local_address_unavailable"),
    ("no buffer space available", "network_buffer_exhausted"),
    ("no such file or directory", "socket_missing"),
    ("too many open files", "file_limit"),
    ("out of memory", "memory_exhausted"),
    ("deadlock detected", "deadlock"),
    ("lock timeout", "lock_timeout"),
    ("statement timeout", "statement_timeout"),
    ("queuepool limit", "pool_timeout"),
)
LOCK = threading.Lock()
CANDIDATE = "b5dd432a9da6d6d0ed40e41168571c37fd4a90b2"
BRANCH = "codex/pr763-intel-postgres-diagnostic-b5dd432a"


def error_metadata(error):
    # psycopg SQLSTATE can be absent during libpq connection failures.
    state = getattr(error, "sqlstate", None)
    if not isinstance(state, str) or not re.fullmatch(r"[0-9A-Z]{5}", state):
        state = None
    raw = str(error).lower()
    category = next((name for pattern, name in ERROR_PATTERNS if pattern in raw), None)
    if category is None:
        category = "timeout" if isinstance(error, TimeoutError) else "unclassified"
    return {"sqlstate": state, "category": category}


def assert_diagnostic_runtime():
    if not (
        os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("RUNNER_OS") == "macOS"
        and platform.machine() == "x86_64"
        and os.environ.get("GITHUB_REF") == "refs/heads/" + BRANCH
        and os.environ.get("IOS_CI_POSTGRES_DIAGNOSTIC") == "true"
        and os.environ.get("REZZERV_ENV") == "test"
        and os.environ.get("REZZERV_DATASTORE_POLICY") == "postgresql-only"
        and not os.environ.get("MIGRATION_DATABASE_URL")
    ):
        raise RuntimeError("Refusing non-diagnostic runtime")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    group = Path(os.environ["IOS_CI_TMP"]).resolve(strict=True)
    socket = Path(os.environ["IOS_CI_PG_ADMIN_HOST"]).resolve(strict=True)
    native = os.environ.get("IOS_CI_NATIVE_DIAGNOSTIC") == "true"
    expected_group = "group-native" if native else "group-startup"
    if not (socket.parent == root and socket.name.startswith("inhuis-ios-runtime.")
            and group.parent == socket and group.name == expected_group
            and (not native or (os.environ.get("IOS_CI_GROUP") == "native"
                                and os.environ.get("IOS_CI_GROUPS_JSON") == '["native"]'))
            and (socket / "pgdata/postmaster.pid").is_file()):
        raise RuntimeError("Refusing non-disposable database")
    db = urlsplit(os.environ["DATABASE_URL"])
    if (db.scheme, db.hostname, db.port, db.path, db.username) != (
        "postgresql", "127.0.0.1", 15432, "/inhuis_ios_ci", "rezzerv_app"
    ) or not db.password or db.query or db.fragment:
        raise RuntimeError("Refusing unexpected database")
    out = root / "inhuis-ios-postgres-diagnostic"
    out.mkdir(exist_ok=True)
    if out.resolve() != out:
        raise RuntimeError("Refusing unexpected evidence directory")
    return socket, db, out


def emit(path, event, **values):
    row = {"event": event, "unix_ms": round(time.time() * 1000), **values}
    with LOCK, path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, sort_keys=True) + "\n")


def install_engine_observer():
    """Observe the original SQLAlchemy engine without changing its decisions."""
    _, _, out = assert_diagnostic_runtime()
    from sqlalchemy import event
    from app.db import engine
    path = out / "engine-events.jsonl"
    count = 0
    error_count = 0
    truncated = False

    def snapshot(kind, **values):
        nonlocal count, error_count, truncated
        # Bounded normal events must never silently discard the later error.
        # Errors have a separate budget, and loss is explicitly recorded.
        with LOCK:
            if kind == "engine_error":
                limit = error_count >= 1000
                error_count += 1
            else:
                limit = count >= 5000
                count += 1
            if limit:
                if not truncated:
                    truncated = True
                    print("INHUIS_PR763_ENGINE_TELEMETRY_WRITE_FAILED", flush=True)
                return
        pool = engine.pool
        try:
            emit(path, kind, checked_out=pool.checkedout(), pool_size=pool.size(),
                 overflow=pool.overflow(), **values)
        except OSError:
            # Telemetry loss must not alter connection semantics. The observer
            # ready marker and separate measurement file determine availability.
            print("INHUIS_PR763_ENGINE_TELEMETRY_WRITE_FAILED", flush=True)

    @event.listens_for(engine, "checkout")
    def checkout(*_):
        snapshot("checkout")

    @event.listens_for(engine, "checkin")
    def checkin(*_):
        snapshot("checkin")

    @event.listens_for(engine, "handle_error")
    def handle_error(context):
        snapshot("engine_error", **error_metadata(context.original_exception),
                 during_connect=context.connection is None)
        # No retry, changed timeout, replacement exception or return value.

    snapshot("observer_ready")


def endpoint_paths(article_id):
    if not isinstance(article_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", article_id):
        raise ValueError("Invalid fixture identity")
    return {
        "article": "/api/household-articles/" + article_id + "?include_analysis=false",
        "inventory": "/api/dev/inventory-preview?household_article_id=" + article_id
                     + "&include_gpc=false&_ts=" + str(round(time.time() * 1000)),
        "onboarding": "/api/onboarding",
    }


def api_call(path, label, route, cookie="", payload=None):
    from policy import allowed_api
    method = "POST" if payload is not None else "GET"
    body = json.dumps(payload).encode() if payload is not None else b""
    if not allowed_api(method, route, body):
        raise ValueError("Unexpected diagnostic route")
    headers = {"Host": "127.0.0.1:18443", "X-Forwarded-Proto": "https",
               "Accept": "application/json", "Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    started = time.monotonic()
    emit(path, "api_start", label=label)
    conn = http.client.HTTPConnection("127.0.0.1", 18000, timeout=45)
    status = 0
    try:
        conn.request(method, route, body=body or None, headers=headers)
        response = conn.getresponse()
        status = response.status
        raw = response.read(8 * 1024 * 1024 + 1)
        if status != 200 or len(raw) > 8 * 1024 * 1024:
            emit(path, "api", label=label, status=status,
                 elapsed_ms=round((time.monotonic() - started) * 1000))
            return False, None, ""
        data = json.loads(raw)
        jar = SimpleCookie()
        for header, value in response.getheaders():
            if header.lower() == "set-cookie":
                jar.load(value)
        new_cookie = "; ".join(name + "=" + item.coded_value for name, item in jar.items())
        emit(path, "api", label=label, status=status,
             elapsed_ms=round((time.monotonic() - started) * 1000))
        return True, data, new_cookie
    except Exception as exc:
        emit(path, "api_error", label=label, status=status,
             elapsed_ms=round((time.monotonic() - started) * 1000), **error_metadata(exc))
        return False, None, ""
    finally:
        conn.close()


def db_connect(db, socket, transport, name):
    import psycopg
    host = "127.0.0.1" if transport == "tcp" else str(socket)
    return psycopg.connect(host=host, port=15432, dbname="inhuis_ios_ci",
                           user="rezzerv_app", password=unquote(db.password),
                           sslmode="disable", connect_timeout=10,
                           options="-c statement_timeout=5000", application_name=name,
                           autocommit=True)


def direct_probe(path, db, socket, transport, label):
    started = time.monotonic()
    connect_ms = None
    emit(path, "direct_start", label=label, transport=transport)
    try:
        with db_connect(db, socket, transport, "inhuis_diag_" + transport) as conn:
            connect_ms = round((time.monotonic() - started) * 1000)
            assert conn.execute("SELECT 1").fetchone() == (1,)
        emit(path, "direct", label=label, transport=transport, ok=True,
             connect_ms=connect_ms, elapsed_ms=round((time.monotonic() - started) * 1000))
        return True
    except Exception as exc:
        emit(path, "direct", label=label, transport=transport, ok=False,
             connect_ms=connect_ms, elapsed_ms=round((time.monotonic() - started) * 1000),
             **error_metadata(exc))
        return False


ACTIVITY_SQL = """
SELECT current_setting('max_connections')::int,
       count(*) FILTER (WHERE backend_type = 'client backend'),
       count(*) FILTER (WHERE usename = current_user AND application_name NOT LIKE 'inhuis_diag_%'),
       count(*) FILTER (WHERE usename = current_user AND state = 'active' AND application_name NOT LIKE 'inhuis_diag_%'),
       count(*) FILTER (WHERE usename = current_user AND state = 'idle in transaction'),
       count(*) FILTER (WHERE usename = current_user AND wait_event_type = 'Lock'),
       (SELECT count(*) FROM pg_locks WHERE NOT granted)
FROM pg_stat_activity
"""
ACTIVITY_KEYS = ("max_connections", "client_connections", "app_connections",
                 "app_active", "app_idle_in_transaction", "app_lock_waits", "ungranted_locks")


def host_sample(socket):
    # Only numeric host/process counters; never process arguments/environment.
    one, five, fifteen = os.getloadavg()
    result = {"load_1": round(one, 2), "load_5": round(five, 2),
              "load_15": round(fifteen, 2), "logical_cpus": os.cpu_count()}
    try:
        raw = subprocess.check_output(["vm_stat"], text=True, timeout=3, stderr=subprocess.DEVNULL)
        for key in ("Pages free", "Pages active", "Pages wired down", "Pages occupied by compressor",
                    "Pageouts", "Swapouts"):
            match = re.search(r"^" + re.escape(key) + r":\s*(\d+)\.", raw, re.M)
            if match:
                result[key.lower().replace(" ", "_")] = int(match.group(1))
    except (OSError, subprocess.SubprocessError):
        result["memory_sample_unavailable"] = True
    try:
        postgres_pid = (socket / "pgdata/postmaster.pid").read_text().splitlines()[0]
        for label, pid in (("postgres", postgres_pid),
                           ("backend", os.environ.get("IOS_CI_DIAGNOSTIC_BACKEND_PID", ""))):
            if re.fullmatch(r"[1-9][0-9]{0,8}", pid):
                raw = subprocess.check_output(
                    ["ps", "-p", pid, "-o", "%cpu=,rss="], text=True,
                    timeout=2, stderr=subprocess.DEVNULL).strip()
                if re.fullmatch(r"[0-9]+(?:[.][0-9]+)?\s+[0-9]+", raw):
                    cpu, rss = raw.split()
                    result[label + "_cpu_percent"] = float(cpu)
                    result[label + "_rss_kib"] = int(rss)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        result["process_sample_unavailable"] = True
    return result


@contextmanager
def observe(path, db, socket):
    stop = threading.Event()
    ready = threading.Event()
    def monitor():
        try:
            with db_connect(db, socket, "socket", "inhuis_diag_monitor") as conn:
                while not stop.is_set():
                    started = time.monotonic()
                    row = conn.execute(ACTIVITY_SQL).fetchone()
                    emit(path, "sample", **dict(zip(ACTIVITY_KEYS, row)),
                         query_ms=round((time.monotonic() - started) * 1000), **host_sample(socket))
                    ready.set()
                    stop.wait(1)
        except Exception as exc:
            emit(path, "monitor_error", **error_metadata(exc))
        finally:
            ready.set()
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        if not ready.wait(16):
            emit(path, "monitor_start_timeout")
        yield
    finally:
        stop.set()
        thread.join(timeout=8)
        if thread.is_alive():
            emit(path, "monitor_stop_timeout")


def simultaneously(functions):
    # Real synchronized start, independent result from every bounded operation.
    barrier = threading.Barrier(len(functions), timeout=10)
    def run(function):
        barrier.wait()
        return function()
    with ThreadPoolExecutor(max_workers=len(functions)) as executor:
        futures = [executor.submit(run, function) for function in functions]
        return [future.result() for future in futures]


def main():
    socket, db, out = assert_diagnostic_runtime()
    from policy import install_python_egress_guard
    install_python_egress_guard()
    path = out / "measurements.jsonl"
    emit(path, "diagnostic_start", candidate=CANDIDATE,
         diagnostic_commit=os.environ["GITHUB_SHA"], run=os.environ["GITHUB_RUN_ID"],
         attempt=os.environ["GITHUB_RUN_ATTEMPT"], architecture=platform.machine())
    fixture = json.loads((Path(os.environ["IOS_CI_TMP"]) / "fixture.json").read_text())["almost_out"]
    ok, _, cookie = api_call(path, "login", "/api/auth/login",
                             payload={"email": fixture["email"], "password": fixture["password"]})
    if not ok or not cookie:
        raise RuntimeError("Synthetic login failed")
    ok, session, _ = api_call(path, "session", "/api/session", cookie)
    if not (ok and isinstance(session, dict) and session.get("email") == fixture["email"]
            and session.get("active_household_id") == fixture["household_id"]
            and session.get("role") == "admin" and session.get("context_type") == "regular"):
        raise RuntimeError("Synthetic session identity mismatch")
    paths = endpoint_paths(fixture["article_id"])
    def read(label, route, phase):
        ok, data, _ = api_call(path, phase + "_" + label, route, cookie)
        expected = isinstance(data, dict)
        if label == "inventory":
            expected = expected and any(
                row.get("household_article_id") == fixture["article_id"]
                for row in data.get("rows", []) if isinstance(row, dict))
        if not ok or not expected:
            emit(path, "api_validation_failed", phase=phase, label=label)
        return bool(ok and expected)

    results = []
    with observe(path, db, socket):
        # Compare new TCP and Unix socket connections individually and under
        # 3-way concurrency, before combining them with real HTTP traffic.
        for transport in ("tcp", "socket"):
            results.append(direct_probe(path, db, socket, transport, "sequential"))
            results.extend(simultaneously([
                lambda t=transport: direct_probe(path, db, socket, t, "three_way")
                for _ in range(3)
            ]))
        for label, route in paths.items():
            results.append(read(label, route, "sequential"))
        # Exactly the three actual reads; independent HTTP connections share
        # the same authenticated session. Twice with no extra direct probes,
        # once with one new TCP and one Unix socket probe in parallel.
        for phase in ("concurrent_1", "concurrent_2", "concurrent_with_db_probes"):
            tasks = [lambda label=label, route=route: read(label, route, phase)
                     for label, route in endpoint_paths(fixture["article_id"]).items()]
            if phase == "concurrent_with_db_probes":
                tasks.extend(lambda t=t: direct_probe(path, db, socket, t, phase)
                             for t in ("tcp", "socket"))
            results.extend(simultaneously(tasks))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    samples = sum(row["event"] == "sample" for row in rows)
    monitoring_ok = samples > 0 and not any(
        row["event"].startswith("monitor_") for row in rows)
    engine_path = out / "engine-events.jsonl"
    engine_rows = [json.loads(line) for line in engine_path.read_text().splitlines()]
    engine_ok = any(row["event"] == "observer_ready" for row in engine_rows)
    # Read only our fixed telemetry-loss marker, never publish backend logs.
    with (Path(os.environ["IOS_CI_TMP"]) / "backend.log").open(errors="replace") as log:
        telemetry_lost = any(line.strip() == "INHUIS_PR763_ENGINE_TELEMETRY_WRITE_FAILED" for line in log)
    engine_ok = engine_ok and not telemetry_lost
    # PostgreSQL may have logged a libpq connection failure without giving
    # psycopg a SQLSTATE; expose only counts of fixed, allowlisted categories.
    server_categories = {}
    with (socket / "postgres.log").open(errors="replace") as log:
        for line in log:
            if re.search(r"\b(?:FATAL|PANIC):", line):
                kind = error_metadata(RuntimeError(line))["category"]
                server_categories[kind] = server_categories.get(kind, 0) + 1
    emit(path, "postgres_fatal_categories", counts=server_categories)
    errors = sum(row["event"] == "engine_error" for row in engine_rows)
    emit(path, "diagnostic_end", operations=len(results), passed=sum(results),
         samples=samples, monitoring_ok=monitoring_ok, engine_observed=engine_ok,
         engine_telemetry_lost=telemetry_lost, engine_errors=errors)
    print(f"INHUIS_PR763_DIAGNOSTIC operations={len(results)} passed={sum(results)} "
          f"samples={samples} engine_errors={errors}", flush=True)
    # Diagnostic verdict only: even success does not prove a functioning iPhone.
    return 0 if all(results) and monitoring_ok and engine_ok and errors == 0 else 1


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as error:
        # Never print a traceback with exception text that might include a secret.
        print("INHUIS_PR763_DIAGNOSTIC_ABORT " + json.dumps(error_metadata(error)), flush=True)
        rc = 1
    raise SystemExit(rc)

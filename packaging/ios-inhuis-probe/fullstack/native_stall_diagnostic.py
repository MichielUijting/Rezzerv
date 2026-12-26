"""Disposable PR761 diagnostic only; not shipped or used for proof."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from startup_diagnostics import summarize

DELAYS = (8, 20, 35)
SCOPES = {"article", "inventory", "onboarding"}
QUERY = """SELECT coalesce(wait_event_type,'CPU'),coalesce(state,'unknown'),count(*)
FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
GROUP BY 1,2 ORDER BY 1,2"""
SAFE_ROW = re.compile(r"^[A-Za-z0-9 _-]{1,48}\|[A-Za-z0-9 _-]{1,48}\|[0-9]{1,6}$")


def pending_at(events, native_start):
    pending = {}
    for event in events:
        if (event.get("side") != "proxy" or event.get("scope") not in SCOPES
                or type(event.get("request")) is not int
                or type(event.get("time_ms")) is not int
                or event["time_ms"] < native_start):
            continue
        key = event["request"]
        if event.get("phase") == "start":
            pending[key] = (event["scope"], event["time_ms"])
        elif event.get("phase") in ("backend_headers", "end"):
            pending.pop(key, None)
    return pending


def parent(pid):
    return int(subprocess.check_output(
        ["ps", "-o", "ppid=", "-p", str(pid)], text=True,
        timeout=2, stderr=subprocess.DEVNULL).strip())


def safe_pg_state(socket_dir):
    env = dict(os.environ, PGCONNECT_TIMEOUT="2",
               PGOPTIONS="-c statement_timeout=1500 -c default_transaction_read_only=on")
    try:
        p = subprocess.run(
            ["psql", "-X", "-h", str(socket_dir), "-p", "15432",
             "-U", "ios_ci_bootstrap", "-d", "inhuis_ios_ci", "-At",
             "-v", "ON_ERROR_STOP=1", "-c", QUERY],
            env=env, text=True, capture_output=True, timeout=4, check=True)
        return [row for row in p.stdout.splitlines() if SAFE_ROW.fullmatch(row)][:30]
    except (OSError, subprocess.SubprocessError):
        return ["unavailable"]


def run(pid):
    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_OS") != "macOS"
            or os.environ.get("IOS_CI_GROUP") != "native"):
        raise SystemExit("Native diagnosis is available only in disposable CI")
    tmp = Path(os.environ["IOS_CI_TMP"]).resolve()
    root = Path(os.environ["RUNNER_TEMP"]).resolve()
    evidence = Path(os.environ["IOS_CI_EVIDENCE"]).resolve()
    if not (tmp.parent.parent == root and tmp.parent.name.startswith("inhuis-ios-runtime.")
            and tmp.name == "group-native" and evidence.is_relative_to(root)
            and Path(os.environ["IOS_CI_PG_ADMIN_HOST"]).resolve() == tmp.parent
            and pid > 1 and parent(pid) == os.getppid()):
        raise SystemExit("Unexpected diagnostic process or CI runtime")
    marker = tmp / "native-monitor-mode"
    ui_marker = tmp / "native-ui-mode"
    backend = tmp / "backend.log"
    trace = evidence / "article-api-trace.jsonl"
    monitor_start = marker.stat().st_mtime_ns // 1_000_000
    output = evidence / "native-backend-stall.jsonl"
    (evidence / "native-stall-monitor-started.txt").write_text("Native CI stall sampler active\n")
    # Coalesce simultaneous API calls: max three snapshots, not one per request.
    sampled = set()
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline and len(sampled) < 2 * len(DELAYS):
        if not trace.exists():
            time.sleep(1)
            continue
        events = []
        for line in trace.read_text().splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # possible concurrent append
        now = time.time_ns() // 1_000_000
        phase = "xcuitest" if ui_marker.exists() else "native_ready"
        phase_start = ui_marker.stat().st_mtime_ns // 1_000_000 if phase == "xcuitest" else monitor_start
        pending = pending_at(events, phase_start)
        ages = {}
        for scope, start in pending.values():
            ages[scope] = max(ages.get(scope, 0), now - start)
        eligible = [delay for delay in DELAYS if (phase, delay) not in sampled
                    and any(age >= delay * 1000 for age in ages.values())]
        if eligible:
            delay = eligible[-1]
            sampled.update((phase, item) for item in DELAYS if item <= delay)
            if parent(pid) != os.getppid():
                break
            # The real backend registers SIGUSR1 before announcing readiness.
            if "INHUIS_IOS_BACKEND_STARTUP_STAGE=ready" not in backend.read_text(errors="replace"):
                break
            offset = backend.stat().st_size
            os.kill(pid, signal.SIGUSR1)
            pg_state = safe_pg_state(tmp.parent)
            time.sleep(1)
            with backend.open("rb") as stream:
                stream.seek(offset)
                stack = summarize(stream.read(256 * 1024).decode(errors="replace"))
            with output.open("a") as out:
                out.write(json.dumps({"threshold_seconds": delay,
                    "time_ms": now, "phase": phase, "pending_ms": ages, "postgres_wait_classes": pg_state,
                    "host_load": list(os.getloadavg()), "host_cpu_count": os.cpu_count(),
                    "backend_frames": stack}) + "\n")
        time.sleep(1)


if __name__ == "__main__":
    run(int(sys.argv[1]))

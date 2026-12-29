"""One-off diagnostic host admission for PR763, not official native proof.

Load average is context, never a rejection threshold. Actual scheduling,
small scratch/loopback operations and existing loopback/runtime contracts
determine whether this runner is suitable for the targeted test.
"""
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import platform
import plistlib
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from simulator_install_probe import host_snapshot, run_stage, ProbeError
from screenshot_capture import CAPTURE_TIMEOUT

BRANCH = "refs/heads/codex/pr763-intel-postgres-diagnostic-b5dd432a"
PHASES = {"runner_entry", "before_driver", "before_xcode"}
COUNT = 3
# Scheduling interval is the existing functional runner's 2-second poll.
# Two missed intervals (or a single 10s overrun) are a diagnostic admission
# failure, not a change to any application or functional assertion deadline.
SOFT_HARD = {"scheduler_overrun": (2, 10), "scratch": (2, 10),
             "cpu": (1, 5), "loopback": (1, 5)}
RUNTIME = ("postgres", "backend_http", "proxy_https", "simulator")
PAYLOAD = b"inhuis-readiness" * 32768


def guard(phase):
    if (phase not in PHASES or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_REPOSITORY") != "MichielUijting/Rezzerv"
            or os.environ.get("RUNNER_OS") != "macOS"
            or os.environ.get("IOS_CI_DIAGNOSTIC_POOL") != "arm64" or platform.machine() != "arm64"
            or os.environ.get("GITHUB_REF") != BRANCH
            or os.environ.get("IOS_CI_NATIVE_DIAGNOSTIC") != "true"):
        raise ValueError("outside isolated diagnostic")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if phase != "runner_entry":
        group = os.environ.get("IOS_CI_GROUP")
        tmp = Path(os.environ["IOS_CI_TMP"]).resolve(strict=True)
        if (group not in {"account", "native"} or tmp.name != "group-" + group
                or tmp.parent.parent != root
                or not tmp.parent.name.startswith("inhuis-ios-runtime.")):
            raise ValueError("unexpected runtime boundary")
    return root


def scheduler():
    start = time.monotonic()
    time.sleep(2)
    return max(0.0, time.monotonic() - start - 2)


def cpu():
    assert len(hashlib.pbkdf2_hmac("sha256", b"probe", b"readiness", 50000)) == 32


def scratch(directory):
    p = Path(directory) / "scratch-probe"
    try:
        with p.open("xb") as f:
            f.write(PAYLOAD)
            f.flush()
            os.fsync(f.fileno())
        assert p.read_bytes() == PAYLOAD
    finally:
        p.unlink(missing_ok=True)


def loopback():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(2)
        with socket.create_connection(listener.getsockname(), timeout=2) as client:
            with listener.accept()[0] as peer:
                peer.settimeout(2)
                client.sendall(b"x")
                assert peer.recv(1) == b"x"
                peer.sendall(b"y")
                assert client.recv(1) == b"y"


def postgres():
    import psycopg
    dsn = os.environ["DATABASE_URL"]
    u = urlsplit(dsn)
    if (u.scheme, u.hostname, u.port, u.path, u.username) != (
            "postgresql", "127.0.0.1", 15432, "/inhuis_ios_ci", "rezzerv_app"):
        raise ValueError("unexpected database boundary")
    if u.query or u.fragment or not u.password:
        raise ValueError("unexpected database parameters")
    # Read-only query as the original test runtime role; no migrations or writes.
    with psycopg.connect(dsn, connect_timeout=3,
                         options="-c statement_timeout=2000 -c default_transaction_read_only=on",
                         application_name="inhuis_diag_readiness") as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


def health(https):
    if https:
        ca = Path(os.environ["IOS_CI_TMP"]) / "ca.crt"
        conn = http.client.HTTPSConnection("127.0.0.1", 18443, timeout=5,
            context=ssl.create_default_context(cafile=str(ca)))
        path, key, value = "/__ios_probe/health", "ready", True
    else:
        conn = http.client.HTTPConnection("127.0.0.1", 18000, timeout=5)
        path, key, value = "/api/health", "datastore", "postgresql"
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        data = resp.read(16385)
        assert resp.status == 200 and len(data) <= 16384
        result = json.loads(data)
        assert type(result[key]) is type(value) and result[key] == value
    finally:
        conn.close()


def simulator():
    device = os.environ["IOS_CI_DEVICE"]
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", device):
        raise ValueError("unexpected simulator identity")
    # Real service and real previously installed bundle; reuse existing
    # screenshot capture budget rather than define a new simulator SLA.
    proc = subprocess.run(["xcrun", "simctl", "get_app_container", device,
                           "nl.inhuis.iosprobe", "app"], capture_output=True,
                          text=True, timeout=CAPTURE_TIMEOUT, check=True)
    with (Path(proc.stdout.strip()) / "Info.plist").open("rb") as file:
        assert plistlib.load(file)["CFBundleIdentifier"] == "nl.inhuis.iosprobe"


def emit_child(**event):
    print(json.dumps(event, sort_keys=True), flush=True)


def collect_sample(phase, directory):
    guard(phase)
    probes = {"scheduler_overrun": scheduler, "cpu": cpu,
              "scratch": lambda: scratch(directory), "loopback": loopback}
    if phase != "runner_entry":
        probes.update(postgres=postgres, backend_http=lambda: health(False),
                      proxy_https=lambda: health(True), simulator=simulator)
    # Start marker survives a hung child; no raw output or exception text.
    for name, operation in probes.items():
        emit_child(event="probe_start", metric=name)
        start = time.monotonic()
        try:
            value = operation()
            elapsed = value if name == "scheduler_overrun" else time.monotonic() - start
        except Exception:
            emit_child(event="probe_end", metric=name, ok=False)
            return
        emit_child(event="probe_end", metric=name, ok=True, seconds=round(elapsed, 4))
    emit_child(event="sample_complete")


def assess(samples, phase):
    required = set(SOFT_HARD) | (set(RUNTIME) if phase != "runner_entry" else set())
    if len(samples) != COUNT:
        return ["incomplete_samples"]
    for row in samples:
        if set(row) != required or any(type(v) not in (int,float) or
                not math.isfinite(v) or v < 0 for v in row.values()):
            return ["invalid_measurements"]
    return [name for name, (soft, hard) in SOFT_HARD.items()
            if max(row[name] for row in samples) >= hard or
            sum(row[name] > soft for row in samples) >= 2]


def consume(raw, phase, sample, emit):
    """Retain only known metrics and an exact start/end marker."""
    allowed = set(SOFT_HARD) | (set(RUNTIME) if phase != "runner_entry" else set())
    result, active, finished = {}, None, False
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            return result, "invalid_sample"
        if not isinstance(event, dict) or finished:
            return result, "invalid_sample"
        name = event.get("metric")
        kind = event.get("event")
        if kind == "probe_start" and name in allowed and active is None and name not in result:
            active = name
            emit(event=kind, sample=sample, metric=name)
        elif kind == "probe_end" and name in allowed and name == active and type(event.get("ok")) is bool:
            if not event["ok"]:
                emit(event=kind, sample=sample, metric=name, ok=False)
                return result, name
            seconds = event.get("seconds")
            if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds < 0:
                return result, "invalid_sample"
            result[name] = seconds
            emit(event=kind, sample=sample, metric=name, ok=True, seconds=seconds)
            active = None
        elif kind == "sample_complete" and active is None and set(result) == allowed:
            finished = True
        else:
            return result, "invalid_sample"
    return result, None if finished else active or "incomplete_sample"


def main(phase):
    root = guard(phase)
    dest = root / "pr763-host-admission.jsonl"
    def emit(**event):
        record = {"phase":phase, **event}
        with dest.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, sort_keys=True) + "\n")
        print("PR763_HOST_ADMISSION " + json.dumps(record, sort_keys=True), flush=True)
    emit(event="gate_start")
    rows, blockers = [], []
    with tempfile.TemporaryDirectory(prefix="pr763-admission-", dir=root) as directory:
        for i in range(COUNT):
            # Real measured child operations, bounded diagnostic collection
            # only. No functional-run deadlines or test assertions changed.
            try:
                proc = subprocess.run([sys.executable, __file__, "--sample", phase, directory],
                                      capture_output=True, text=True,
                                      timeout=55 if phase != "runner_entry" else 25,
                                      check=False)
                raw = proc.stdout
                abnormal = proc.returncode != 0
            except subprocess.TimeoutExpired as exc:
                raw = exc.stdout or b""
                if isinstance(raw,bytes):
                    raw = raw.decode(errors="replace")
                abnormal = True
            sample, failure = consume(raw,phase,i+1,emit)
            if failure or abnormal:
                blockers = [failure or "sample_process_failed"]
                break
            rows.append(sample)
        if not blockers:
            blockers = assess(rows,phase)
    # Context, not a load-based gate. It cannot change an admission outcome.
    try:
        snap = host_snapshot()
        emit(event="host_context", logical_cpus=snap["logical_cpus"], load_1=snap["load_1"],
             memory=snap["memory"])
    except Exception:
        emit(event="host_context_unavailable")
    emit(event="gate_result", admitted=not blockers, blockers=blockers,
         complete_samples=len(rows))
    return 1 if blockers else 0


def observe_install(app):
    # Reuse the already validated isolated install observer, on the very
    # installation that the functional group needs. No second install.
    root = guard("before_driver")
    app = Path(app).resolve(strict=True)
    evidence = Path(os.environ["IOS_CI_EVIDENCE"]).resolve(strict=True)
    if (not app.is_relative_to(root) or not evidence.is_relative_to(root)
            or app.name != "App.app"):
        raise ValueError("unexpected disposable install paths")
    device = os.environ["IOS_CI_DEVICE"]
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", device):
        raise ValueError("unexpected simulator identity")
    # Same evidence window as the previously successful isolated diagnostic.
    # This is not a relaxation of any functional assertion or deadline.
    with tempfile.TemporaryDirectory(prefix="pr763-observed-install-", dir=root) as td:
        try:
            run_stage("install_with_live_fixture", ["xcrun", "simctl", "install", device, str(app)],
                      240, td, evidence / "simulator-install-evidence.jsonl")
        except ProbeError:
            return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--sample":
        collect_sample(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "--observe-install":
        raise SystemExit(observe_install(sys.argv[2]))
    elif len(sys.argv) == 2:
        raise SystemExit(main(sys.argv[1]))
    else:
        raise SystemExit(2)

"""One-off Intel diagnostic readiness, not a native proof or a host SLA.

Load average is context only. Admit the actual runner from measured response
of bounded operations on that runner. Never change app/DB/test deadlines.
"""
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import platform
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time

BRANCH = "refs/heads/codex/pr763-intel-postgres-diagnostic-b5dd432a"
PHASES = {"runner_entry", "before_driver", "before_xcode"}
SAMPLE_COUNT = 3
INTERVAL_SECONDS = 5.0
# Provisional generous limits for small representative operations, seconds.
# Two slow samples of the SAME operation or one extreme sample blocks.
# PG values are calibrated against elapsed (connect + SELECT + close) evidence,
# not load or merely successful connections. Other limits are hypotheses.
ENTRY_LIMITS = {
    "scheduler_overrun_seconds": (2.0, 10.0),
    "cpu_seconds": (1.0, 5.0),
    "scratch_seconds": (2.0, 10.0),
    "loopback_seconds": (1.0, 5.0),
}
RUNTIME_LIMITS = {
    "postgres_tcp_seconds": (2.0, 10.0),
    "postgres_socket_seconds": (2.0, 10.0),
    "backend_http_seconds": (2.0, 5.0),
    "proxy_https_seconds": (2.0, 5.0),
    "simulator_seconds": (3.0, 8.0),
}
PAYLOAD = b"inhuis-readiness" * 65536


def limits(phase):
    if phase not in PHASES:
        raise ValueError("Invalid phase")
    return ENTRY_LIMITS if phase == "runner_entry" else ENTRY_LIMITS | RUNTIME_LIMITS


def valid_number(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def assess_metric(values, thresholds):
    """Reusable on real historical time-series, without fabricating other probes."""
    if len(values) != SAMPLE_COUNT or not all(valid_number(v) for v in values):
        raise ValueError("Invalid measurements")
    soft, hard = thresholds
    return max(values) >= hard or sum(v > soft for v in values) >= 2


def assess(samples, phase):
    required = limits(phase)
    if len(samples) != SAMPLE_COUNT:
        return "missing_performance_observations", []
    for row in samples:
        if not isinstance(row, dict):
            return "invalid_performance_observation", []
        cpu = row.get("logical_cpus")
        if (set(row) != {"logical_cpus", "load_1", *required}
                or type(cpu) is not int or cpu < 1
                or not valid_number(row.get("load_1"))
                or any(not valid_number(row.get(metric)) for metric in required)):
            return "invalid_performance_observation", []
    unfit = [metric for metric, threshold in required.items()
             if assess_metric([row[metric] for row in samples], threshold)]
    return ("runner_capacity_unfit", unfit) if unfit else ("runner_capacity_admitted", [])


def scheduler_probe():
    start = time.monotonic()
    time.sleep(INTERVAL_SECONDS)
    return max(0.0, time.monotonic() - start - INTERVAL_SECONDS)


def timed(probe, *args):
    start = time.monotonic()
    probe(*args)
    return time.monotonic() - start


def cpu_probe():
    # Fixed small CPU operation, not a synthetic stress test.
    if len(hashlib.pbkdf2_hmac("sha256", b"probe", b"readiness", 50000)) != 32:
        raise ValueError("CPU probe failed")


def scratch_probe(directory):
    # Own ephemeral file only; durable write plus readback, not disk saturation.
    path = directory / "scratch-probe"
    with path.open("xb") as fp:
        fp.write(PAYLOAD)
        fp.flush()
        os.fsync(fp.fileno())
    try:
        if path.read_bytes() != PAYLOAD:
            raise ValueError("Scratch readback failed")
    finally:
        path.unlink()


def loopback_probe():
    # No external socket or pre-existing port. Both peers owned by the probe.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(2)
        with socket.create_connection(listener.getsockname(), timeout=2) as client:
            with listener.accept()[0] as peer:
                peer.settimeout(2)
                client.sendall(b"x")
                if peer.recv(1) != b"x":
                    raise ValueError("Loopback request failed")
                peer.sendall(b"y")
                if client.recv(1) != b"y":
                    raise ValueError("Loopback reply failed")


def postgres_probe(db, pg_socket, transport):
    from diagnose_postgres_concurrency import db_connect
    # Fixed disposable runtime identity, read-only SELECT; no business writes.
    with db_connect(db, pg_socket, transport, "inhuis_diag_readiness_" + transport) as conn:
        if conn.execute("SELECT 1").fetchone() != (1,):
            raise ValueError("PostgreSQL probe failed")


def health_probe(https, ca_path):
    if https:
        conn = http.client.HTTPSConnection("127.0.0.1", 18443, timeout=5,
                                           context=ssl.create_default_context(cafile=str(ca_path)))
        route, key, expected = "/__ios_probe/health", "ready", True
    else:
        conn = http.client.HTTPConnection("127.0.0.1", 18000, timeout=5)
        route, key, expected = "/api/health", "datastore", "postgresql"
    try:
        # Direct, fixed loopback; no proxy, redirect, cookies or payload logging.
        conn.request("GET", route)
        response = conn.getresponse()
        raw = response.read(16385)
        if response.status != 200 or len(raw) > 16384:
            raise ValueError("Health response failed")
        data = json.loads(raw)
        if not isinstance(data, dict) or type(data.get(key)) is not type(expected) or data[key] != expected:
            raise ValueError("Health contract failed")
    finally:
        conn.close()


def simulator_probe(device):
    # Read-only liveness of the selected already-booted device. Never log HOME.
    if not re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", device):
        raise ValueError("Unexpected simulator identity")
    result = subprocess.run(["xcrun", "simctl", "getenv", device, "HOME"],
                            capture_output=True, timeout=8, check=True)
    if not result.stdout.strip():
        raise ValueError("Simulator response missing")


def guard(phase):
    if (phase not in PHASES or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_OS") != "macOS" or platform.machine() != "x86_64"
            or os.environ.get("GITHUB_REF") != BRANCH
            or os.environ.get("IOS_CI_NATIVE_DIAGNOSTIC") != "true"):
        raise RuntimeError("Only the isolated PR763 Intel diagnostic is admitted")
    return Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)


def runtime_probes():
    from diagnose_postgres_concurrency import assert_diagnostic_runtime
    from policy import install_python_egress_guard
    pg_socket, db, _ = assert_diagnostic_runtime()
    install_python_egress_guard()
    ca = Path(os.environ["IOS_CI_TMP"]) / "ca.crt"
    device = os.environ["IOS_CI_DEVICE"]
    return {
        "postgres_tcp_seconds": lambda: timed(postgres_probe, db, pg_socket, "tcp"),
        "postgres_socket_seconds": lambda: timed(postgres_probe, db, pg_socket, "socket"),
        "backend_http_seconds": lambda: timed(health_probe, False, ca),
        "proxy_https_seconds": lambda: timed(health_probe, True, ca),
        "simulator_seconds": lambda: timed(simulator_probe, device),
    }


def collect_sample(phase, scratch):
    """All measured values or an allowlisted failure with partial measurements."""
    row = {}
    failed = "host_context"
    try:
        row.update(logical_cpus=os.cpu_count(), load_1=round(os.getloadavg()[0], 2))
        probes = {
            "scheduler_overrun_seconds": scheduler_probe,
            "cpu_seconds": lambda: timed(cpu_probe),
            "scratch_seconds": lambda: timed(scratch_probe, scratch),
            "loopback_seconds": lambda: timed(loopback_probe),
        }
        if phase != "runner_entry":
            failed = "runtime_boundary"
            probes.update(runtime_probes())
        for failed, probe in probes.items():
            row[failed] = round(probe(), 4)
    except Exception:
        # Never output exception text, URLs, credentials or command output.
        return {"measurements": row, "failed_probe": failed}
    return {"measurements": row, "failed_probe": None}


def isolated_sample(phase, scratch):
    # Bound even fsync/libpq/OS stalls. No raw child stderr or stdout passed on.
    proc = subprocess.run([sys.executable, __file__, "--sample", phase, str(scratch)],
                          capture_output=True, timeout=45 if phase != "runner_entry" else 25,
                          check=True)
    record = json.loads(proc.stdout)
    allowed = {"logical_cpus", "load_1", *limits(phase)}
    known_failures = {"host_context", "runtime_boundary", *limits(phase)}
    row, failure = record["measurements"], record["failed_probe"]
    if (set(record) != {"measurements", "failed_probe"} or not isinstance(row, dict)
            or not set(row) <= allowed or not all(valid_number(x) for x in row.values())
            or (failure is not None and failure not in known_failures)):
        raise ValueError("Unexpected measurement output")
    return row, failure


def main(phase):
    root = guard(phase)
    out = root / "inhuis-ios-postgres-diagnostic"
    out.mkdir(exist_ok=True)
    if out.resolve() != out:
        raise RuntimeError("Unexpected diagnostic output directory")
    rows, unfit = [], []
    failure = None
    status = "missing_performance_observations"
    try:
        # Owned by parent so cleanup also happens on a killed probe subprocess.
        with tempfile.TemporaryDirectory(prefix="pr763-readiness-", dir=root) as tmp:
            for _ in range(SAMPLE_COUNT):
                sample, failure = isolated_sample(phase, Path(tmp))
                rows.append(sample)
                if failure:
                    status = "performance_measurement_failed"
                    break
            else:
                status, unfit = assess(rows, phase)
    except subprocess.TimeoutExpired:
        failure, status = "sample_deadline", "performance_measurement_failed"
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        failure, status = "measurement_unavailable", "performance_measurement_failed"
    record = {"schema": 2, "phase": phase, "result": status, "samples": rows,
              "failed_probe": failure, "unfit_metrics": unfit,
              "thresholds_seconds": limits(phase), "unix_ms": round(time.time()*1000)}
    with (out / "runner-admission.jsonl").open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(record, sort_keys=True) + "\n")
    print("INHUIS_PR763_RUNNER_ADMISSION " + json.dumps(record, sort_keys=True), flush=True)
    return 0 if status == "runner_capacity_admitted" else 1


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "--sample":
            phase = sys.argv[2]
            root = guard(phase)
            scratch = Path(sys.argv[3]).resolve(strict=True)
            if scratch.parent != root or not scratch.name.startswith("pr763-readiness-") or not scratch.is_dir():
                raise RuntimeError("Unexpected readiness scratch directory")
            print(json.dumps(collect_sample(phase, scratch)), flush=True)
            raise SystemExit(0)
        if len(sys.argv) != 2:
            raise SystemExit(2)
        raise SystemExit(main(sys.argv[1]))
    except Exception:
        # A guard/output failure is not readiness, and may contain private paths.
        print("INHUIS_PR763_RUNNER_ADMISSION_ABORT", flush=True)
        raise SystemExit(1)

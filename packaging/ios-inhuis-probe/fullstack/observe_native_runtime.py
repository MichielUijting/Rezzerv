"""One-off Intel Native observer. No application API calls, no native proof."""
from collections import Counter
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import threading
import time

from diagnose_postgres_concurrency import (
    ACTIVITY_KEYS, ACTIVITY_SQL, BRANCH, CANDIDATE, assert_diagnostic_runtime,
    db_connect, direct_probe, emit, error_metadata, host_sample,
)

PHASES = frozenset({
    "backend_ready", "fixture_ready", "driver_start", "driver_ready",
    "native_toolchain_start", "package_resolution_start",
    "xcode_test_start", "xcode_test_end", "group_cleanup",
})
# Only fixed categories and aggregated counts/CPU/RSS, never process names or args.
COMPILE_NAMES = frozenset({"xcodebuild", "swift-frontend", "swiftc", "clang",
                           "clang++", "XCBBuildService", "ld", "ibtool"})
SIMULATOR_NAMES = frozenset({"Simulator", "launchd_sim", "CoreSimulatorService",
                             "com.apple.CoreSimulator.CoreSimulatorService",
                             "com.apple.WebKit.WebContent", "com.apple.WebKit.Networking"})


def process_totals(raw):
    stats = {label: {"count": 0, "cpu_percent": 0.0, "rss_kib": 0}
             for label in ("compile", "simulator")}
    for line in raw.splitlines():
        cols = line.strip().rsplit(None, 2)
        if len(cols) != 3:
            continue
        command, cpu, rss = cols
        name = Path(command).name
        label = "compile" if name in COMPILE_NAMES else "simulator" if name in SIMULATOR_NAMES else None
        if not label or not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", cpu) or not rss.isdigit():
            continue
        stats[label]["count"] += 1
        stats[label]["cpu_percent"] += float(cpu)
        stats[label]["rss_kib"] += int(rss)
    return {f"{label}_{key}": round(value, 2) if isinstance(value, float) else value
            for label, totals in stats.items() for key, value in totals.items()}


def load_rows(path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def observe_existing_outputs(evidence, seen, phases):
    """Observe the original commands' output file creation, never their contents.

    The timestamp is when the existing file was first observed, not the exact
    invocation time. The protected Swift package/XCTest shell block is untouched.
    """
    for name, filename in (
        ("package_resolution_start", "native-package-resolution.txt"),
        ("xcode_test_start", "native-xcuitest-output.txt"),
    ):
        source = evidence / filename
        if name not in seen and source.is_file() and not source.is_symlink():
            emit(phases, "phase", phase=name, source="existing_output_file_observed")
            seen.add(name)


def max_gap_ms(times, start, end):
    """Report gaps including coverage boundaries, not only between samples."""
    if start is None or end is None or end < start:
        return None
    samples = sorted(t for t in times if start <= t <= end)
    if not samples:
        return end - start
    points = [start, *samples, end]
    return max(b - a for a, b in zip(points, points[1:]))


def summarize(rows, phases, engine_rows, telemetry_lost, pg_fatals, worker_alive):
    counts = Counter(row["event"] for row in rows)
    phase_times = {row["phase"]: row["unix_ms"] for row in phases
                   if row.get("event") == "phase"}
    start, end = phase_times.get("native_toolchain_start"), phase_times.get("group_cleanup")
    xcode_start = phase_times.get("xcode_test_start")
    groups = {
        "host": [r["unix_ms"] for r in rows if r["event"] in {"host_sample", "host_error"}],
        "activity": [r["unix_ms"] for r in rows if r["event"] in {"activity_sample", "activity_error"}],
        "tcp": [r["unix_ms"] for r in rows if r["event"] == "direct" and r["transport"] == "tcp"],
        "socket": [r["unix_ms"] for r in rows if r["event"] == "direct" and r["transport"] == "socket"],
    }
    gaps = {k: max_gap_ms(v, start, end) for k, v in groups.items()}
    # A stalled observer is a finding, not an apparently green test. Explicit
    # failed samples count as observations but are separately recorded as red.
    compile_samples = sum(r["event"] == "host_sample" and r.get("compile_count", 0) > 0
                          for r in rows if xcode_start is not None and r["unix_ms"] >= xcode_start)
    covered = (start is not None and end is not None
               and "package_resolution_start" in phase_times
               and xcode_start is not None and compile_samples > 0
               and all(groups.values())
               and all(gaps[k] is not None and gaps[k] <= (35000 if k in {"tcp", "socket"} else 20000)
                       for k in groups)
               and not worker_alive and not telemetry_lost
               and any(r["event"] == "observer_ready" for r in engine_rows))
    errors = {
        "engine": sum(r["event"] == "engine_error" for r in engine_rows),
        "direct": sum(r["event"] == "direct" and not r["ok"] for r in rows),
        "activity": counts["activity_error"],
        "host": counts["host_error"],
        "worker": counts["worker_error"],
    }
    return {
        "coverage_ok": covered, "xcode_test_started": "xcode_test_start" in phase_times,
        "xcode_test_finished": "xcode_test_end" in phase_times,
        "samples": {k: len(v) for k, v in groups.items()}, "max_gap_ms": gaps,
        "compile_process_samples": compile_samples,
        "errors": errors, "postgres_fatal_categories": pg_fatals,
        "engine_telemetry_lost": telemetry_lost, "observer_worker_alive": worker_alive,
    }


def phase(name, exit_code=None):
    if name not in PHASES or (exit_code is not None and (name != "group_cleanup" or not 0 <= exit_code <= 255)):
        raise ValueError("Invalid diagnostic phase")
    _, _, out = assert_diagnostic_runtime()
    if name == "group_cleanup":
        emit(out / "phase-events.jsonl", "phase", phase=name, test_exit_code=exit_code)
    else:
        emit(out / "phase-events.jsonl", "phase", phase=name)


def observe_native():
    socket, db, out = assert_diagnostic_runtime()
    if os.environ.get("IOS_CI_NATIVE_DIAGNOSTIC") != "true":
        raise RuntimeError("Native monitoring requires dedicated mode")
    from policy import install_python_egress_guard
    install_python_egress_guard()
    group = Path(os.environ["IOS_CI_TMP"])
    evidence = Path(os.environ["IOS_CI_EVIDENCE"]).resolve(strict=True)
    expected_evidence = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) / "inhuis-ios-fullstack-evidence/native"
    if evidence != expected_evidence:
        raise RuntimeError("Refusing unexpected Native evidence directory")
    phases_path = out / "phase-events.jsonl"
    observed_outputs = set()
    path = out / "native-measurements.jsonl"
    stop_file = group / "native-monitor.stop"
    ready_file = group / "native-monitor.ready"
    stop = threading.Event()
    emit(path, "diagnostic_start", candidate=CANDIDATE, diagnostic_commit=os.environ["GITHUB_SHA"],
         run=os.environ["GITHUB_RUN_ID"], attempt=os.environ["GITHUB_RUN_ATTEMPT"],
         architecture=platform.machine(), mode="native_observation")

    def host_loop():
        while not stop.is_set():
            started = time.monotonic()
            try:
                observe_existing_outputs(evidence, observed_outputs, phases_path)
                info = host_sample(socket)
                try:
                    raw = subprocess.check_output(["ps", "-A", "-o", "comm=,%cpu=,rss="],
                                                  text=True, timeout=3, stderr=subprocess.DEVNULL)
                    info.update(process_totals(raw))
                except (OSError, subprocess.SubprocessError):
                    info["compile_process_sample_unavailable"] = True
                emit(path, "host_sample", sample_ms=round((time.monotonic()-started)*1000), **info)
            except Exception as error:
                emit(path, "host_error", **error_metadata(error))
            stop.wait(3)

    def activity_loop():
        # One persistent read-only observer connection, rebuilt only as a
        # diagnostic measurement after connection loss. No app pool changes.
        while not stop.is_set():
            try:
                with db_connect(db, socket, "socket", "inhuis_diag_monitor") as conn:
                    while not stop.is_set():
                        started = time.monotonic()
                        row = conn.execute(ACTIVITY_SQL).fetchone()
                        emit(path, "activity_sample", **dict(zip(ACTIVITY_KEYS, row)),
                             query_ms=round((time.monotonic()-started)*1000))
                        stop.wait(2)
            except Exception as error:
                emit(path, "activity_error", **error_metadata(error))
                stop.wait(2)

    def connection_loop(transport):
        # Independent TCP/socket probes keep sampling during a failed connect.
        # They do not authenticate to Inhuis or issue any business API request.
        while not stop.is_set():
            direct_probe(path, db, socket, transport, "native_periodic")
            stop.wait(10)

    def protected(worker, label):
        try:
            worker()
        except Exception as error:
            emit(path, "worker_error", worker=label, **error_metadata(error))

    targets = [(host_loop, "host"), (activity_loop, "activity"),
               (lambda: connection_loop("tcp"), "tcp"),
               (lambda: connection_loop("socket"), "socket")]
    threads = [threading.Thread(target=protected, args=(fn, label), daemon=True)
               for fn, label in targets]
    for thread in threads:
        thread.start()
    ready_file.touch(exist_ok=False)
    # Hard cap is longer than any group run, but still bounded if shell dies.
    deadline = time.monotonic() + 3900
    try:
        while not stop_file.exists() and time.monotonic() < deadline:
            time.sleep(0.25)
    finally:
        stop.set()
        # Shared maximum wait; never block teardown indefinitely.
        end = time.monotonic() + 20
        for thread in threads:
            thread.join(timeout=max(0, end-time.monotonic()))
    alive = any(t.is_alive() for t in threads)
    if not alive:
        observe_existing_outputs(evidence, observed_outputs, phases_path)
    rows = load_rows(path)
    phases = load_rows(out / "phase-events.jsonl")
    engine = load_rows(out / "engine-events.jsonl")
    # Read only fixed categories from private runtime logs; never upload them.
    with (group / "backend.log").open(errors="replace") as log:
        telemetry_lost = any(line.strip() == "INHUIS_PR763_ENGINE_TELEMETRY_WRITE_FAILED" for line in log)
    pg_fatals = Counter()
    with (socket / "postgres.log").open(errors="replace") as log:
        for line in log:
            if re.search(r"\b(?:FATAL|PANIC):", line):
                pg_fatals[error_metadata(RuntimeError(line))["category"]] += 1
    result = summarize(rows, phases, engine, telemetry_lost, dict(pg_fatals), alive)
    emit(path, "diagnostic_end", **result)
    (out / "native-diagnostic-summary.json").write_text(json.dumps(result, indent=2)+"\n")
    print("INHUIS_PR763_NATIVE_DIAGNOSTIC " + json.dumps(result, sort_keys=True), flush=True)
    return 0 if result["coverage_ok"] and not any(result["errors"].values()) and not pg_fatals else 1


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "observe":
        return observe_native()
    if len(sys.argv) in (3, 4) and sys.argv[1] == "phase":
        phase(sys.argv[2], int(sys.argv[3]) if len(sys.argv) == 4 else None)
        return 0
    raise ValueError("Invalid diagnostic operation")


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as error:
        print("INHUIS_PR763_NATIVE_DIAGNOSTIC_ABORT " + json.dumps(error_metadata(error)), flush=True)
        rc = 1
    raise SystemExit(rc)

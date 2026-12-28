"""Diagnostic-only runner admission. Inadequate capacity is not a functional failure or proof."""
import json
import math
import os
from pathlib import Path
import platform
import sys
import time

BRANCH = "refs/heads/codex/pr763-intel-postgres-diagnostic-b5dd432a"
PHASES = {"runner_entry", "before_driver", "before_xcode"}
# Conservative provisional threshold for *gross* overload, not a general
# capacity SLA. Prior healthy probe: 13.78 / 4; failed runner: >=126.66 / 4.
MAX_LOAD_PER_CPU = 8.0
SAMPLE_COUNT = 3
INTERVAL_SECONDS = 5.0
MAX_SCHEDULER_OVERRUN_SECONDS = 2.0


def assess(samples):
    if len(samples) != SAMPLE_COUNT:
        return "missing_capacity_observations"
    for row in samples:
        cpu, load, overrun = row.get("logical_cpus"), row.get("load_1"), row.get("scheduler_overrun_seconds")
        if type(cpu) is not int or cpu < 1:
            return "invalid_capacity_observation"
        if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in (load, overrun)):
            return "invalid_capacity_observation"
        if load / cpu >= MAX_LOAD_PER_CPU or overrun > MAX_SCHEDULER_OVERRUN_SECONDS:
            return "runner_capacity_unfit"
    return "runner_capacity_admitted"


def sample():
    start = time.monotonic()
    time.sleep(INTERVAL_SECONDS)
    delay = max(0.0, time.monotonic() - start - INTERVAL_SECONDS)
    return {
        "logical_cpus": os.cpu_count(),
        "load_1": round(os.getloadavg()[0], 2),
        "scheduler_overrun_seconds": round(delay, 3),
    }


def main(phase):
    if (phase not in PHASES or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_OS") != "macOS" or platform.machine() != "x86_64"
            or os.environ.get("GITHUB_REF") != BRANCH
            or os.environ.get("IOS_CI_NATIVE_DIAGNOSTIC") != "true"):
        raise RuntimeError("Only the isolated PR763 Intel diagnostic is admitted")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    out = root / "inhuis-ios-postgres-diagnostic"
    out.mkdir(exist_ok=True)
    if out.resolve() != out:
        raise RuntimeError("Unexpected diagnostic output directory")
    rows = []
    try:
        for _ in range(SAMPLE_COUNT):
            rows.append(sample())
        status = assess(rows)
    except (OSError, ValueError):
        status = "missing_capacity_observations"
    record = {"phase": phase, "result": status, "samples": rows, "unix_ms": round(time.time()*1000)}
    with (out / "runner-admission.jsonl").open("a") as fp:
        fp.write(json.dumps(record, sort_keys=True) + "\n")
    print("INHUIS_PR763_RUNNER_ADMISSION " + json.dumps(record, sort_keys=True), flush=True)
    return 0 if status == "runner_capacity_admitted" else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))

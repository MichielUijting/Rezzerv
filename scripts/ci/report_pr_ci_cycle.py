#!/usr/bin/env python3
"""Read-only, non-polling CI usage snapshots; never a source of green proof."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import re

from draft_workflow_router import api_json, runs_for_sha

SHA = re.compile(r"[0-9a-f]{40}")


def seconds(start, end):
    try:
        duration = (datetime.fromisoformat(end.replace("Z", "+00:00"))
                    - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()
        return int(duration) if duration >= 0 else None
    except (AttributeError, TypeError, ValueError):
        return None


def summarize_jobs(jobs):
    """Deduplicate copied jobs from rerun attempts by original execution identity."""
    seen = set()
    total, measured, pending, unknown, unstarted = 0, 0, 0, 0, 0
    for job in jobs:
        if job.get("status") != "completed":
            pending += 1
            continue
        runner = job.get("runner_id") or job.get("runner_name")
        if not runner:
            if not job.get("steps") and job.get("conclusion") in {"skipped", "cancelled", "timed_out", "startup_failure"}:
                unstarted += 1
            else:
                unknown += 1
            continue
        identity = (job.get("name"), runner, job.get("started_at"), job.get("completed_at"))
        if identity in seen:
            continue
        seen.add(identity)
        duration = seconds(job.get("started_at"), job.get("completed_at"))
        if duration is None:
            unknown += 1
            continue
        total += duration
        measured += 1
    return {"completed_runner_seconds": total, "measured_jobs": measured,
            "pending_jobs": pending, "unknown_jobs": unknown, "unstarted_jobs": unstarted}


def run_metrics(repo, token, run):
    result = {key: run.get(key) for key in ("id", "path", "name", "event", "status", "conclusion",
                                         "created_at", "updated_at", "run_attempt")}
    result["wall_seconds"] = seconds(run.get("created_at"), run.get("updated_at")) if run.get("status") == "completed" else None
    jobs = []
    try:
        attempt = int(run["run_attempt"])
        if not 1 <= attempt <= 20:
            raise ValueError("attempt count outside measurement bound")
        for number in range(1, attempt + 1):
            payload = api_json(repo, f"actions/runs/{int(run['id'])}/attempts/{number}/jobs?per_page=100", token)
            batch = payload["jobs"]
            if payload["total_count"] != len(batch) or any(
                j.get("run_id") != run["id"] or j.get("head_sha") != run["head_sha"]
                or j.get("run_attempt") != number for j in batch
            ):
                raise ValueError("incomplete or inconsistent job metadata")
            jobs.extend(batch)
        result.update(summarize_jobs(jobs))
        result["measurement_status"] = ("partial" if result["pending_jobs"] or result["unknown_jobs"]
                                        or run.get("status") != "completed" else "complete_snapshot")
    except Exception as exc:
        # Never print token, URLs, response body or credentials.
        result.update(summarize_jobs(jobs))
        result["measurement_status"] = "partial_" + type(exc).__name__
    return result


def snapshot(repo, token, branch, sha):
    runs = [r for r in runs_for_sha(repo, sha, token)
            if r.get("head_sha") == sha and r.get("head_branch") == branch
            and (r.get("head_repository") or {}).get("full_name") == repo]
    # The query is a point-in-time snapshot. Dispatches may still be forthcoming.
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda run: run_metrics(repo, token, run), runs))
    rows.sort(key=lambda r: (r.get("path") or "", r.get("id") or 0))
    finished = [r for r in rows if r["status"] == "completed"]
    wall = (seconds(min(r["created_at"] for r in rows), max(r["updated_at"] for r in finished))
            if rows and len(finished) == len(rows) and all(r["created_at"] and r["updated_at"] for r in rows) else None)
    return {"sha": sha, "branch": branch, "snapshot_utc": datetime.now().astimezone().isoformat(),
            "run_count": len(rows), "completed_runs": len(finished),
            "all_observed_runs_completed": bool(rows and len(finished) == len(rows)),
            "observed_wall_seconds": wall,
            "observed_runner_seconds": sum(r["completed_runner_seconds"] for r in rows),
            "partial_run_count": sum(r["measurement_status"] != "complete_snapshot" for r in rows),
            "runs": rows}


def markdown(report):
    lines = ["## CI usage — measured snapshot, not test proof",
             "Runner seconds sum completed allocated job durations across observed attempts; not billed minutes. "
             "Active/missing metadata is partial; no invented savings. Later dispatches are not included."]
    for item in report["candidates"]:
        lines += ["", f"### {item['sha'][:12]} ({item['branch']})",
                  f"- Observed runs completed: {item['completed_runs']}/{item['run_count']}",
                  f"- Observed wall seconds: {item['observed_wall_seconds']}",
                  f"- Measured runner seconds: {item['observed_runner_seconds']}",
                  f"- Partial runs: {item['partial_run_count']}",
                  "<details><summary>Per workflow run / latest status</summary>", "",
                  "| Workflow | Run | Status | Wall s | Runner s | Measurement |",
                  "|---|---:|---|---:|---:|---|"]
        for run in item["runs"]:
            path = str(run["path"] or run["name"] or "").replace("|", "/")
            lines.append(f"| {path} | {run['id']} | {run['status']}/{run['conclusion']} | "
                         f"{run['wall_seconds']} | {run['completed_runner_seconds']} | {run['measurement_status']} |")
        lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def self_test():
    started = "2026-12-09T12:00:00Z"
    completed = "2026-12-09T12:01:00Z"
    job = {"name": "build", "runner_id": 1, "started_at": started, "completed_at": completed,
           "status": "completed", "conclusion": "success"}
    actual = summarize_jobs([job, dict(job, id=22, run_attempt=2), dict(job, runner_id=2),
                             {"status": "queued"}, {"status": "completed", "conclusion": "skipped"}])
    assert actual == {"completed_runner_seconds": 120, "measured_jobs": 2, "pending_jobs": 1,
                      "unknown_jobs": 0, "unstarted_jobs": 1}, actual
    assert seconds(completed, started) is None and seconds(None, completed) is None
    print("CI_CYCLE_METRICS_SELF_TEST_GREEN")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo")
    parser.add_argument("--branch")
    parser.add_argument("--head")
    parser.add_argument("--before", default="")
    parser.add_argument("--output", default="ci-cycle-metrics.json")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if not args.repo or not args.branch or not SHA.fullmatch(args.head or ""):
        raise ValueError("missing exact report scope")
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("missing read-only Actions token")
    candidates = []
    for sha in dict.fromkeys((args.before, args.head)):
        if SHA.fullmatch(sha) and sha != "0"*40:
            candidates.append(snapshot(args.repo, token, args.branch, sha))
    report = {"schema_version": 1, "purpose": "measurement_only", "candidates": candidates}
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = markdown(report)
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(summary)
    print("CI_CYCLE_METRICS_SNAPSHOT_RECORDED")


if __name__ == "__main__":
    main()

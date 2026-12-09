#!/usr/bin/env python3
"""Fail-closed incremental planner for PR253 full frontend regression.

GitHub pull_request path filters are evaluated over the whole PR, so a workflow
may be scheduled again after a tiny follow-up commit. This planner uses the
previous-head->new-head delta only after proving a green PR253 run exists on the
previous head for the same PR/base/branch.

Modes:
- full: run the existing full Docker + Playwright regression;
- contracts: rerun only changed top-level *.contract.mjs tests;
- e2e: after a failed Draft run, rerun only the failed Playwright spec file(s);
- reuse: no frontend test changed; reuse the previous green PR253 evidence.

Any unknown or runtime-sensitive delta falls back to full.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import shlex
from pathlib import Path

from draft_incremental_context import verified_event, source_runs, jobs_for_run, full_frontend_source, _job_log, evidence_error

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATTERN = "frontend/tests/*.contract.mjs"
E2E_SPEC_PATTERN = re.compile(r"(?:^|/)(tests/e2e/[A-Za-z0-9_.-]+\.spec\.js)(?::\d+)?")
SAFE_IRRELEVANT_PATTERNS = ("docs/**", "*.md")


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def _emit(name: str, value: str) -> None:
    print(f"FRONTEND_INCREMENTAL_{name.upper()}={value}")
    output = os.getenv("GITHUB_OUTPUT", "").strip()
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


def _matches(path: str, pattern: str) -> bool:
    if fnmatch.fnmatchcase(path, pattern):
        return True
    if pattern.endswith("/**") and path.startswith(pattern[:-3]):
        return True
    return False


def extract_pull_request_paths(workflow_path: Path) -> list[str]:
    lines = workflow_path.read_text(encoding="utf-8").splitlines()
    in_pull_request = False
    pull_indent = -1
    in_paths = False
    paths_indent = -1
    patterns: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if stripped.startswith("pull_request:"):
            in_pull_request = True
            pull_indent = indent
            in_paths = False
            continue
        if in_pull_request and indent <= pull_indent and not stripped.startswith("pull_request:"):
            break
        if in_pull_request and stripped == "paths:":
            in_paths = True
            paths_indent = indent
            continue
        if in_paths:
            if indent <= paths_indent:
                in_paths = False
                continue
            if stripped.startswith("-"):
                value = stripped[1:].strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                    value = value[1:-1]
                if value:
                    patterns.append(value)
    return patterns


def _is_top_level_contract(path: str) -> bool:
    if not _matches(path, CONTRACT_PATTERN):
        return False
    relative = path.removeprefix("frontend/tests/")
    return "/" not in relative and relative.endswith(".contract.mjs")


def pr253_spec_paths():
    """Read the actual explicit Playwright command, not a second file list."""
    try:
        package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
        command = package["scripts"]["test:e2e:frontend-regression"]
        segments = [shlex.split(part) for part in command.split("&&")]
        playwright = [part for part in segments if part[:2] == ["playwright", "test"]]
        if len(playwright) != 1 or not playwright[0][2:]:
            return None
        specs = playwright[0][2:]
        if any(not re.fullmatch(r"tests/e2e/[A-Za-z0-9_.-]+\.spec\.js", spec) for spec in specs):
            return None
        if any(not (ROOT / "frontend" / spec).is_file() for spec in specs):
            return None
        return {"frontend/" + spec for spec in specs}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def isolated_shared_spec(path):
    """Only existing, explicitly owned shared-stack specs outside PR253.
    
    Native probes run their own drivers/contracts, not these Playwright
    fullstack entrypoints. Unknown/deleted files or unreadable maps stay broad.
    """
    if not re.fullmatch(r"frontend/tests/e2e/[A-Za-z0-9_.-]+\.fullstack\.spec\.js", path):
        return False
    if not (ROOT / path).is_file():
        return False
    specs = pr253_spec_paths()
    if specs is None or path in specs:
        return False
    try:
        policy = json.loads((ROOT / "quality/ci/f7_pr_fast_regression_gate.json").read_text(encoding="utf-8"))
        owners = set()
        for cluster in policy["clusters"]:
            manifest = json.loads((ROOT / cluster["manifest"]).read_text(encoding="utf-8"))
            for group in manifest["authorities"].values():
                if path in group["paths"]:
                    owners.add(cluster["id"])
        return len(owners) == 1
    except (OSError, ValueError, TypeError, KeyError):
        return False


def safe_failed_spec_repair(changed, failed_specs):
    """Runtime/shared dependency changes must never be reduced to failed specs."""
    suite = pr253_spec_paths()
    failed = {"frontend/" + spec for spec in failed_specs}
    return bool(suite and failed and failed <= suite and all(
        path in failed or isolated_shared_spec(path)
        or any(_matches(path, pattern) for pattern in SAFE_IRRELEVANT_PATTERNS)
        for path in changed
    ))


def classify_incremental_files(changed: list[str], workflow_patterns: list[str]) -> tuple[str, list[str], str]:
    contracts = sorted(path for path in changed if _is_top_level_contract(path))
    full_matches = [
        path for path in changed
        if not _is_top_level_contract(path) and not isolated_shared_spec(path)
        and any(_matches(path, pattern) for pattern in workflow_patterns)
    ]
    if full_matches:
        return "full", [], f"workflow_dependency_changed:{full_matches[0]}"

    unknown = [
        path for path in changed
        if path not in contracts and not isolated_shared_spec(path)
        and not any(_matches(path, pattern) for pattern in SAFE_IRRELEVANT_PATTERNS)
    ]
    if unknown:
        return "full", [], f"unmapped_incremental_path:{unknown[0]}"
    if contracts:
        return "contracts", contracts, "changed_contract_tests_only"
    return "reuse", [], "incremental_delta_irrelevant_to_pr253"


def failed_spec_summary(log):
    """Only Playwright's final complete failure list, not arbitrary log paths."""
    lines = []
    for line in log.splitlines():
        line = re.sub(r"^\d{4}-\d{2}-\d{2}T\S+Z\s+", "", line)
        # Playwright's line reporter also emits cursor movement and erase-line
        # CSI sequences (e.g. ESC[1A ESC[2K), not just SGR colors.
        lines.append(re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line).strip())
    summaries = [(i, int(m.group(1))) for i, line in enumerate(lines)
                 if (m := re.fullmatch(r"(\d+) failed", line))]
    if len(summaries) != 1 or any(re.fullmatch(r"\d+ did not run", line) for line in lines):
        return []
    i, count = summaries[0]
    if count <= 0:
        return []
    entries = []
    for line in lines[i+1:]:
        match = re.match(r"^\[[^]]+\]\s+›\s+(tests/e2e/[A-Za-z0-9_.-]+\.spec\.js):\d+:\d+\s+›", line)
        if match:
            entries.append(match.group(1))
        elif entries and not line:
            break
        elif entries:
            break
    if len(entries) != count:
        return []
    return sorted(set(entries))


def prior_failed_e2e_specs(repo: str, workflow_file: str, sha: str, pr_number: str, token: str, *, base_sha='', branch='', verified_runs=None) -> tuple[dict | None, list[str]]:
    """Return failed PR253 run plus exact failed Playwright spec paths, or no evidence."""
    runs = verified_runs if verified_runs is not None else source_runs(
        repo, workflow_file, sha, pr_number, base_sha, branch, token)
    for run in (runs or [])[:1]:
        if run.get("head_sha") != sha or run.get("status") != "completed" or run.get("conclusion") != "failure":
            continue
        jobs = jobs_for_run(repo, run, token)
        failed_jobs = [job for job in jobs if job.get("conclusion") == "failure"]
        if len(failed_jobs) != 1:
            continue
        specs: set[str] = set()
        for job in failed_jobs:
            if job.get("conclusion") != "failure" or not job.get("id"):
                continue
            failed_steps = [step.get("name") for step in job.get("steps") or []
                            if step.get("conclusion") == "failure"]
            if not failed_steps or not set(failed_steps) <= {
                "Run complete frontend regression set",
                "Rerun only previously failed Playwright specs",
            }:
                continue
            try:
                log = _job_log(repo, job["id"], token)
            except Exception as exc:
                print(f"FRONTEND_INCREMENTAL_LOG_FALLBACK={job['id']}:{evidence_error(exc)}")
                continue
            specs.update(failed_spec_summary(log))
        if specs:
            return run, sorted(specs)
    return None, []


def _ensure_commit(sha: str) -> bool:
    if not sha:
        return False
    probe = _run(["git", "cat-file", "-e", f"{sha}^{{commit}}"])
    if probe.returncode == 0:
        return True
    fetched = _run(["git", "fetch", "--no-tags", "--depth=1", "origin", sha])
    return fetched.returncode == 0 and _run(["git", "cat-file", "-e", f"{sha}^{{commit}}"]).returncode == 0


def _full(reason: str, evidence_path: str = "") -> int:
    evidence = {"mode": "full", "reason": reason, "contract_files": [], "e2e_files": []}
    if evidence_path:
        Path(evidence_path).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    _emit("mode", "full")
    _emit("contract_files", "")
    _emit("e2e_files", "")
    _emit("source_sha", "")
    _emit("source_run_id", "")
    _emit("reason", reason)
    print("FRONTEND_INCREMENTAL_PLAN_GREEN")
    return 0


def cmd_workflow(args: argparse.Namespace) -> int:
    event_name = os.getenv("GITHUB_EVENT_NAME", "").strip()
    event_path = Path(args.event)
    if event_name not in {"pull_request", "workflow_dispatch"} or not event_path.is_file():
        return _full("non_pull_request_or_missing_event", args.evidence)

    try:
        event = json.loads(event_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _full(f"event_invalid:{type(exc).__name__}", args.evidence)

    token = os.getenv("GITHUB_TOKEN", "").strip()
    routed = event_name == "workflow_dispatch"
    if routed:
        event = verified_event(args.repo, event, token)
        if event is None:
            return _full("unverified_or_manual_dispatch", args.evidence)
    action = str(event.get("action") or "").strip()
    if action != "synchronize" or (event.get("pull_request") or {}).get("draft") is not True:
        return _full(f"action_{action or 'unknown'}_must_run", args.evidence)

    pr = event.get("pull_request") or {}
    before = str(event.get("before") or "").strip()
    after = str(event.get("after") or (pr.get("head") or {}).get("sha") or "").strip()
    base_sha = str((pr.get("base") or {}).get("sha") or "").strip()
    branch = str((pr.get("head") or {}).get("ref") or "").strip()
    pr_number = str(pr.get("number") or event.get("number") or "").strip()
    if not before or not after or before == after:
        return _full("before_after_unavailable", args.evidence)
    if not _ensure_commit(before) or not _ensure_commit(after):
        return _full("incremental_commit_unavailable", args.evidence)
    ancestry = _run(["git", "merge-base", "--is-ancestor", before, after])
    if ancestry.returncode != 0:
        return _full("previous_head_not_ancestor", args.evidence)

    workflow_path = ROOT / args.workflow_file
    if not workflow_path.is_file():
        return _full("workflow_file_missing", args.evidence)
    patterns = extract_pull_request_paths(workflow_path)
    if not patterns or any(pattern.startswith("!") for pattern in patterns):
        return _full("workflow_paths_invalid", args.evidence)

    diff = _run(["git", "diff", "--name-only", "--diff-filter=ACMRD", before, after])
    if diff.returncode != 0:
        return _full("incremental_diff_failed", args.evidence)
    changed = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    for path in changed:
        print(f"FRONTEND_INCREMENTAL_CHANGED={path}")

    runs = source_runs(args.repo, args.workflow_file, before, pr_number, base_sha, branch, token,
                       include_unfinished=True) or []
    failed_run, failed_e2e = prior_failed_e2e_specs(
        args.repo, args.workflow_file, before, pr_number, token,
        base_sha=base_sha, branch=branch, verified_runs=runs,
    ) if token and pr_number else (None, [])
    if failed_run and safe_failed_spec_repair(changed, failed_e2e):
        mode, contracts, reason = "e2e", [], "rerun_previous_failed_e2e_specs"
        source_run = failed_run
    else:
        source_run = full_frontend_source(args.repo, runs[:1], token)
        if not source_run:
            return _full("prior_green_or_targetable_failure_missing", args.evidence)
        mode, contracts, reason = classify_incremental_files(changed, patterns)
        failed_e2e = []
    evidence = {
        "mode": mode,
        "reason": reason,
        "source_sha": before,
        "source_run_id": source_run.get("id"),
        "source_run_url": source_run.get("html_url"),
        "candidate_sha": after,
        "pr_number": pr_number,
        "base_sha": base_sha,
        "branch": branch,
        "changed_files": changed,
        "contract_files": contracts,
        "e2e_files": failed_e2e,
    }
    if args.evidence:
        Path(args.evidence).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    contract_relative = [path.removeprefix("frontend/") for path in contracts]
    _emit("mode", mode)
    _emit("contract_files", ",".join(contract_relative))
    _emit("e2e_files", ",".join(failed_e2e))
    _emit("source_sha", before)
    _emit("source_run_id", str(source_run.get("id") or ""))
    _emit("reason", reason)
    print(f"FRONTEND_INCREMENTAL_SOURCE_RUN={source_run.get('id')}")
    print("FRONTEND_INCREMENTAL_PLAN_GREEN")
    return 0


def cmd_self_test(_: argparse.Namespace) -> int:
    patterns = ["frontend/src/**", "frontend/tests/e2e/**", "frontend/tests/*.contract.mjs", "frontend/package.json"]
    assert classify_incremental_files(["frontend/tests/mobile-ui-conformity.contract.mjs"], patterns)[0] == "contracts"
    assert classify_incremental_files(["docs/note.md"], patterns)[0] == "reuse"
    assert E2E_SPEC_PATTERN.search("tests/e2e/article-detail.frontend-regression.spec.js:437")
    assert classify_incremental_files(["frontend/src/App.jsx"], patterns)[0] == "full"
    assert classify_incremental_files(["frontend/tests/unknown.txt"], patterns)[0] == "full"
    assert classify_incremental_files(
        ["frontend/tests/mobile-ui-conformity.contract.mjs", "docs/note.md"],
        patterns,
    )[0] == "contracts"
    print("FRONTEND_INCREMENTAL_PLAN_SELF_TEST_GREEN")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    workflow = sub.add_parser("workflow")
    workflow.add_argument("--repo", required=True)
    workflow.add_argument("--workflow-file", required=True)
    workflow.add_argument("--event", default=os.getenv("GITHUB_EVENT_PATH", ""))
    workflow.add_argument("--evidence", default="")
    workflow.set_defaults(func=cmd_workflow)

    self_test = sub.add_parser("self-test")
    self_test.set_defaults(func=cmd_self_test)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

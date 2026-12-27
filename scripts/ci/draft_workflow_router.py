#!/usr/bin/env python3
"""Fail-closed Draft CI router for Inhuis.

Routed workflows keep their normal pull_request path contract for Ready candidates,
but during Draft synchronize cycles they are dispatched only when the latest delta
touches their declared paths or when the same workflow was red on the previous head.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from frontend_regression_plan import isolated_shared_spec
from native_ci_impact import governance_only

ROUTED_MARKER = "# draft-ci-router: routed"
WORKFLOW_DIR = Path(".github/workflows")
CANONICAL_VERSION_FILES = {
    "VERSION.txt",
    "backend/VERSION.txt",
    "version.json",
    "frontend/version.json",
    "frontend/public/version.json",
    "frontend/package.json",
}


def run_git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def changed_files(old_sha: str, new_sha: str) -> list[str]:
    if not old_sha or not new_sha or old_sha == new_sha:
        return []
    output = run_git("diff", "--name-only", old_sha, new_sha)
    return [line.strip() for line in output.splitlines() if line.strip()]


def is_canonical_version_only_delta(files: list[str]) -> bool:
    return set(files) == CANONICAL_VERSION_FILES


def workflow_name(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("name:"):
            return line.split(":", 1)[1].strip().strip("'\"") or fallback
    return fallback


def extract_pull_request_paths(text: str) -> list[str]:
    lines = text.splitlines()
    pr_index = None
    for index, line in enumerate(lines):
        if line == "  pull_request:":
            pr_index = index
            break
    if pr_index is None:
        return []

    paths_index = None
    for index in range(pr_index + 1, len(lines)):
        line = lines[index]
        if line.startswith("  ") and not line.startswith("    "):
            break
        if line == "    paths:":
            paths_index = index
            break
    if paths_index is None:
        return []

    paths: list[str] = []
    for index in range(paths_index + 1, len(lines)):
        line = lines[index]
        if not line.startswith("      "):
            break
        match = re.match(r"^\s*-\s+(.+?)\s*$", line)
        if not match:
            continue
        value = match.group(1).strip().strip("'\"")
        if value:
            paths.append(value)
    return paths


def glob_regex(pattern: str) -> re.Pattern[str]:
    pieces: list[str] = ["^"]
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if index + 1 < len(pattern) and pattern[index + 1] == "*":
                if index + 2 < len(pattern) and pattern[index + 2] == "/":
                    pieces.append("(?:.*/)?")
                    index += 3
                else:
                    pieces.append(".*")
                    index += 2
                continue
            pieces.append("[^/]*")
        elif char == "?":
            pieces.append("[^/]")
        else:
            pieces.append(re.escape(char))
        index += 1
    pieces.append("$")
    return re.compile("".join(pieces))


def path_matches(path: str, patterns: list[str]) -> bool:
    included = False
    has_positive = any(not pattern.startswith("!") for pattern in patterns)
    if not has_positive:
        included = True
    for raw_pattern in patterns:
        negative = raw_pattern.startswith("!")
        pattern = raw_pattern[1:] if negative else raw_pattern
        if glob_regex(pattern).match(path):
            included = not negative
    return included


def routed_workflows() -> list[dict[str, object]]:
    workflows: list[dict[str, object]] = []
    for path in sorted([*WORKFLOW_DIR.glob("*.yml"), *WORKFLOW_DIR.glob("*.yaml")]):
        text = path.read_text(encoding="utf-8")
        if ROUTED_MARKER not in text:
            continue
        paths = extract_pull_request_paths(text)
        if not paths:
            raise RuntimeError(f"{path}: routed workflow mist pull_request.paths")
        if "  workflow_dispatch:" not in text:
            raise RuntimeError(f"{path}: routed workflow mist workflow_dispatch")
        for line_number, line in enumerate(text.splitlines(), start=1):
            if "github.event.pull_request" in line and "||" not in line:
                raise RuntimeError(
                    f"{path}:{line_number}: routed workflow gebruikt pull_request-context zonder workflow_dispatch-fallback"
                )
        workflows.append(
            {
                "path": path.as_posix(),
                "file": path.name,
                "name": workflow_name(text, path.name),
                "paths": paths,
            }
        )
    return workflows


def api_json(repo: str, endpoint: str, token: str) -> dict:
    url = f"https://api.github.com/repos/{repo}/{endpoint.lstrip('/')}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "inhuis-draft-ci-router",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def api_post(repo: str, endpoint: str, token: str, payload: dict | None = None) -> None:
    url = f"https://api.github.com/repos/{repo}/{endpoint.lstrip('/')}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8") if payload is not None else b"",
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "inhuis-draft-ci-router",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status not in (201, 202, 204):
                raise RuntimeError(f"dispatch gaf HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"dispatch faalde: HTTP {exc.code}: {detail}") from exc


ACTIVE_STATUSES = {"queued", "in_progress", "waiting", "requested", "pending"}
RETRY_CONCLUSIONS = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}


def runs_for_sha(repo: str, sha: str, token: str) -> list[dict]:
    if not sha:
        return []
    runs = []
    for page in range(1, 11):
        payload = api_json(repo, f"actions/runs?head_sha={urllib.parse.quote(sha)}&per_page=100&page={page}", token)
        batch = payload.get("workflow_runs")
        if not isinstance(batch, list):
            raise RuntimeError("invalid workflow run inventory")
        runs.extend(batch)
        if len(batch) < 100:
            return runs
    raise RuntimeError("workflow run inventory exceeds safe pagination limit")


def run_matches_workflow(run: dict, workflow: dict) -> bool:
    if run.get("path") != workflow["path"]:
        return False
    if run.get("name") == workflow["name"]:
        return True
    # GitHub may expose run-name as the run's name, not the YAML name.
    from draft_incremental_context import PREFIX, parse_context, is_iterative_dispatch
    title = str(run.get("display_title") or "")
    ctx = parse_context(title[len(PREFIX):]) if is_iterative_dispatch(run) else None
    return bool(ctx and ctx["head"] == run.get("head_sha")
                and (run.get("actor") or {}).get("login") == "github-actions[bot]")


def latest_runs_by_name(repo: str, sha: str, token: str) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    by_path = {str(w["path"]): w for w in routed_workflows()}
    for run in runs_for_sha(repo, sha, token):
        workflow = by_path.get(str(run.get("path") or ""))
        if workflow and run_matches_workflow(run, workflow):
            name = str(workflow["name"])
        else:
            name = str(run.get("name") or "")
        if name and name not in latest:
            latest[name] = run
    return latest


def is_obsolete_router_run(run: dict, *, repo: str, branch: str, old_sha: str,
                           new_sha: str, workflow: dict) -> bool:
    # Only cancel router-dispatched runs, never manual, PR, push or release runs.
    # A matching replacement must already be visible on the current SHA.
    return bool(
        old_sha and old_sha != new_sha and branch not in {"main", "master"}
        and run.get("head_sha") == old_sha
        and run.get("head_branch") == branch
        and (run.get("head_repository") or {}).get("full_name") == repo
        and run.get("event") == "workflow_dispatch"
        and (run.get("actor") or {}).get("login") == "github-actions[bot]"
        and run.get("status") in ACTIVE_STATUSES
        and run_matches_workflow(run, workflow)
        and isinstance(run.get("id"), int)
    )


def current_draft(repo: str, token: str, number: int, branch: str, sha: str) -> bool:
    pr = api_json(repo, f"pulls/{number}", token)
    head = pr.get("head") or {}
    return bool(pr.get("state") == "open" and pr.get("draft") is True
                and head.get("sha") == sha and head.get("ref") == branch
                and (head.get("repo") or {}).get("full_name") == repo)


def cancel_superseded(repo: str, token: str, number: int, branch: str, old_sha: str,
                      new_sha: str, plan: dict) -> list[int]:
    if not old_sha or old_sha == new_sha or not current_draft(repo, token, number, branch, new_sha):
        return []
    # Prove the previous head is an ancestor, not a force-pushed or unrelated commit.
    if api_json(repo, f"compare/{old_sha}...{new_sha}", token).get("status") != "ahead":
        return []
    # A branch shared by multiple open PRs is ambiguous: do not cancel anything.
    owner = repo.split("/", 1)[0]
    query = urllib.parse.urlencode({"state": "open", "head": f"{owner}:{branch}", "per_page": 100})
    open_prs = api_json(repo, f"pulls?{query}", token)
    if not isinstance(open_prs, list) or len(open_prs) != 1 or open_prs[0].get("number") != number:
        return []
    candidates = {str(item["path"]): item for item in routed_workflows()}
    old_runs = [run for run in runs_for_sha(repo, old_sha, token)
                if (workflow := candidates.get(str(run.get("path") or "")))
                and is_obsolete_router_run(run, repo=repo, branch=branch,
                    old_sha=old_sha, new_sha=new_sha, workflow=workflow)]
    if not old_runs:
        return []
    # GitHub dispatch is asynchronous. Wait only for replacement evidence for
    # eligible obsolete runs; timeout preserves the old run, never cancels blind.
    replacements = {}
    wanted = {str(candidates[run["path"]]["name"]) for run in old_runs}
    for attempt in range(7):
        if not current_draft(repo, token, number, branch, new_sha):
            return []
        replacements = latest_runs_by_name(repo, new_sha, token)
        if wanted.issubset(replacements) or attempt == 6:
            break
        time.sleep(5)
    cancelled = []
    for run in old_runs:
        workflow = candidates.get(str(run.get("path") or ""))
        name = str(workflow["name"]) if workflow else ""
        replacement = replacements.get(name, {})
        if not workflow or not is_obsolete_router_run(run, repo=repo, branch=branch,
                old_sha=old_sha, new_sha=new_sha, workflow=workflow):
            continue
        if (replacement.get("head_sha") != new_sha or replacement.get("head_branch") != branch
                or (replacement.get("head_repository") or {}).get("full_name") != repo
                or replacement.get("path") != workflow["path"]
                or not (replacement.get("status") in ACTIVE_STATUSES
                        or replacement.get("conclusion") == "success")):
            continue
        if not current_draft(repo, token, number, branch, new_sha):
            break
        fresh = api_json(repo, f"actions/runs/{run['id']}", token)
        if not is_obsolete_router_run(fresh, repo=repo, branch=branch, old_sha=old_sha,
                                     new_sha=new_sha, workflow=workflow):
            continue
        # Re-read the replacement immediately before cancellation; stale evidence
        # must never authorize cancellation of an older still-useful run.
        replacement_id = replacement.get("id")
        if not isinstance(replacement_id, int) or replacement_id == run["id"]:
            continue
        live = api_json(repo, f"actions/runs/{replacement_id}", token)
        if (live.get("head_sha") != new_sha or live.get("head_branch") != branch
                or (live.get("head_repository") or {}).get("full_name") != repo
                or not run_matches_workflow(live, workflow)
                or not (live.get("status") in ACTIVE_STATUSES
                        or (live.get("status") == "completed" and live.get("conclusion") == "success"))):
            continue
        if not current_draft(repo, token, number, branch, new_sha):
            break
        try:
            api_post(repo, f"actions/runs/{run['id']}/cancel", token)
        except RuntimeError as exc:
            # GitHub can finish the old run between the final GET and POST.
            # Ignore only the documented completed-run conflict, and prove
            # the exact old run is now completed. All other errors fail closed.
            cause = exc.__cause__
            if not isinstance(cause, urllib.error.HTTPError) or cause.code != 409:
                raise
            if not any(message in str(exc) for message in (
                "Cannot cancel a workflow run that is completed.",
                "Cannot cancel a workflow run that is not in progress.",
            )):
                raise
            finished = api_json(repo, f"actions/runs/{run['id']}", token)
            if (finished.get("id") != run["id"]
                    or finished.get("status") != "completed"
                    or not is_obsolete_router_run(dict(finished, status=fresh["status"]),
                        repo=repo, branch=branch, old_sha=old_sha, new_sha=new_sha,
                        workflow=workflow)):
                raise
            print(f"ROUTER_OBSOLETE_ALREADY_COMPLETED={run['id']}")
            continue
        cancelled.append(run["id"])
    return cancelled


# Native iOS probe does not use Android retailer bridges or desktop-only
# article administration. These reviewed paths remain covered by their own
# frontend/backend authorities and by the full Ready path contract.
# A router implementation change is exercised by the mandatory router and
# incremental-planner contracts. It changes neither native binary nor runtime.
# Preserve native Ready triggers; never exclude unknown application paths.
NATIVE_WORKFLOWS = frozenset({"ios-inhuis-feasibility.yml", "android-inhuis-testapp.yml"})
PLATFORM_ACCEPTANCE_MARKER = "DRAFT_PLATFORM_ACCEPTED_SHA"


def platform_accepted(body, head):
    """Functional PO acceptance is an explicit, exact-candidate PR record."""
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return False
    markers = re.findall(r"(?m)^[ \t]*DRAFT_PLATFORM_ACCEPTED_SHA:[^\n]*", body or "")
    return len(markers) == 1 and markers[0].strip() == f"{PLATFORM_ACCEPTANCE_MARKER}: {head}"


def accepted_platform_pr(repo, token, number, branch, base, head):
    if not number:
        return None
    pr = api_json(repo, f"pulls/{number}", token)
    valid = bool(pr.get("state") == "open" and pr.get("draft") is True
                and pr.get("number") == number
                and (pr.get("head") or {}).get("sha") == head
                and (pr.get("head") or {}).get("ref") == branch
                and ((pr.get("head") or {}).get("repo") or {}).get("full_name") == repo
                and (pr.get("base") or {}).get("sha") == base
                and (pr.get("base") or {}).get("ref") == "main"
                and ((pr.get("base") or {}).get("repo") or {}).get("full_name") == repo
                and platform_accepted(pr.get("body"), head))
    return pr if valid else None


def current_platform_acceptance(repo, token, number, branch, base, head):
    return accepted_platform_pr(repo, token, number, branch, base, head) is not None


def ios_runner_pool(body, head):
    """Explicit, exact-head pool choice; no automatic fallback or broad override."""
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        raise ValueError("Invalid iOS runner pool candidate")
    markers = re.findall(r"(?m)^[ \t]*DRAFT_IOS_RUNNER_POOL:[^\n]*", body or "")
    if not markers:
        return "arm64"
    if len(markers) != 1:
        raise ValueError("Ambiguous iOS runner pool request")
    match = re.fullmatch(r"DRAFT_IOS_RUNNER_POOL: ([0-9a-f]{40}) (arm64|intel)",
                         markers[0].strip())
    if not match or match[1] != head:
        raise ValueError("Invalid or stale iOS runner pool request")
    return match[2]


def current_ios_runner_pool(repo, token, number, branch, base, head):
    pr = accepted_platform_pr(repo, token, number, branch, base, head)
    if pr is None:
        raise RuntimeError("iOS platform withheld: exact-candidate PO acceptance missing")
    return ios_runner_pool(pr.get("body"), head)


def native_dispatch_inputs(file_name, args, token):
    inputs = {"router_pr": str(args.pr_number), "router_base": args.base_sha}
    if file_name == "ios-inhuis-feasibility.yml":
        inputs["router_draft"] = "true"
        inputs["runner_pool"] = current_ios_runner_pool(
            args.repo, token, args.pr_number, args.head_ref, args.base_sha, args.head_sha)
    elif file_name == "android-inhuis-testapp.yml":
        inputs["candidate_sha"] = args.head_sha
    else:
        raise ValueError("Unknown native authority")
    return inputs


NATIVE_ORCHESTRATION_ONLY = (
    "scripts/ci/draft_workflow_router.py",
    "quality/ci/draft_ci_workflow_inventory.json",
)

IOS_DRAFT_EXCLUDED = (
    "frontend/src/features/storeConnections/**",
    "frontend/tests/*lidl*contract.mjs",
    "frontend/tests/*jumbo*contract.mjs",
    "frontend/tests/*native-ah*contract.mjs",
    "frontend/tests/onboarding-store-connections.contract.mjs",
    "frontend/src/features/articleSynonyms/**",
    "frontend/src/features/externalDatabases/**",
)

def platform_path_matches(workflow, path, *, draft):
    if not path_matches(path, list(workflow["paths"])):
        return False
    if draft and workflow["file"] in {"pr253-full-frontend-regression.yml",
                                      "ios-inhuis-feasibility.yml", "android-inhuis-testapp.yml"}:
        if isolated_shared_spec(path):
            return False
    if workflow["file"] in NATIVE_WORKFLOWS:
        if path in NATIVE_ORCHESTRATION_ONLY:
            return False
    if draft and workflow["file"] == "ios-inhuis-feasibility.yml":
        return not any(path_matches(path, [pattern]) for pattern in IOS_DRAFT_EXCLUDED)
    return True


def build_plan(
    *,
    repo: str,
    token: str,
    action: str,
    draft: bool,
    base_sha: str,
    before_sha: str,
    head_sha: str,
    accepted_platform: bool = False,
    pr_number: int = 0,
    head_ref: str = "",
) -> dict:
    workflows = routed_workflows()
    by_name = {str(item["name"]): item for item in workflows}

    if action == "edited" and not (draft and accepted_platform):
        comparison_base = head_sha
        comparison_mode = "no-delta"
    elif action == "synchronize" and draft and before_sha and before_sha != "0" * 40:
        comparison_base = before_sha
        comparison_mode = "latest-delta"
    elif action == "converted_to_draft":
        comparison_base = head_sha
        comparison_mode = "no-delta"
    else:
        comparison_base = base_sha
        comparison_mode = "full-pr"

    previous_runs = {}
    previous_router_failed = False
    if action == "synchronize" and before_sha and before_sha != "0" * 40:
        previous_runs = latest_runs_by_name(repo, before_sha, token)
        previous_router_failed = previous_runs.get("Draft CI targeted router", {}).get("conclusion") in RETRY_CONCLUSIONS
        if draft and previous_router_failed and not (by_name.keys() & previous_runs.keys()):
            # A pre-dispatch failure leaves no routed child runs to retry. Recover
            # the unprocessed delta from the most recent first-parent candidate
            # with child runs; never treat a missing run as green evidence.
            comparison_mode = "recovered-unrouted-delta"
            comparison_base, previous_runs = base_sha, {}
            try:
                run_git("merge-base", "--is-ancestor", before_sha, head_sha)
                history = run_git("rev-list", "--first-parent", "--max-count=8",
                                  before_sha, "^" + base_sha).splitlines()
            except (OSError, subprocess.SubprocessError):
                history = []
            if history[:1] == [before_sha] and all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in history):
                for sha in history[1:]:
                    runs = latest_runs_by_name(repo, sha, token)
                    if by_name.keys() & runs.keys():
                        comparison_base, previous_runs = sha, runs
                        break

    files = changed_files(comparison_base, head_sha)
    version_only_delta = is_canonical_version_only_delta(files)
    selected: dict[str, dict] = {}

    if not version_only_delta:
        for workflow in workflows:
            if any(platform_path_matches(workflow, path, draft=draft) for path in files):
                selected[str(workflow["name"])] = workflow

    previous_failed: list[str] = []
    if action == "synchronize" and before_sha and before_sha != "0" * 40:
        for name, run in previous_runs.items():
            if name not in by_name:
                continue
            if (run.get("status") in ACTIVE_STATUSES or
                    (run.get("status") == "completed" and run.get("conclusion") in RETRY_CONCLUSIONS)):
                selected[name] = by_name[name]
                previous_failed.append(name)

    # A withheld iOS run has no run record on the preceding SHA. Requeue it
    # when the previous router failed, provided the complete PR impacts iOS.
    if draft and action == "synchronize" and before_sha and before_sha != "0" * 40:
        if previous_router_failed:
            for workflow in workflows:
                if workflow["file"] == "ios-inhuis-feasibility.yml" and any(
                    platform_path_matches(workflow, path, draft=True)
                    for path in changed_files(base_sha, head_sha)
                ):
                    selected[str(workflow["name"])] = workflow

    # Functional Draft is a scheduling phase, never a successful native test.
    # On phase release use the full PR path contract, not just the last repair.
    deferred_native = []
    native_not_applicable = set()
    full_delta = changed_files(base_sha, head_sha)
    if governance_only(full_delta, base_sha, head_sha):
        for workflow in workflows:
            if workflow["file"] in NATIVE_WORKFLOWS:
                name = str(workflow["name"])
                native_not_applicable.add(name)
                selected.pop(name, None)
    if draft and (action != "edited" or accepted_platform):
        for workflow in workflows:
            if workflow["file"] not in NATIVE_WORKFLOWS:
                continue
            name = str(workflow["name"])
            if name in native_not_applicable:
                continue
            applicable = name in selected or any(
                platform_path_matches(workflow, path, draft=False) for path in full_delta
            )
            if applicable and accepted_platform:
                selected[name] = workflow
            elif applicable:
                prior = previous_runs.get(name, {})
                deferred_native.append({"name": name, "file": workflow["file"],
                                        "reason": "functional_po_acceptance_pending",
                                        "previous_run_id": prior.get("id"),
                                        "previous_conclusion": prior.get("conclusion")})
                selected.pop(name, None)

    current_runs = latest_runs_by_name(repo, head_sha, token)
    dispatch_targets: list[dict] = []
    skipped_existing: list[dict] = []
    for name in sorted(selected):
        workflow = selected[name]
        existing = current_runs.get(name)
        existing_usable = bool(existing and (
            existing.get("status") in ACTIVE_STATUSES
            or (existing.get("status") == "completed" and existing.get("conclusion") == "success")
        ))
        if existing_usable and workflow["file"] in NATIVE_WORKFLOWS and pr_number:
            from native_exact_gate import router_existing
            existing_usable = router_existing(repo, token, workflow["path"], pr_number,
                                              base_sha, head_sha, head_ref, existing)
        if existing_usable:
            skipped_existing.append(
                {
                    "name": name,
                    "file": workflow["file"],
                    "run_id": existing.get("id"),
                    "status": existing.get("status"),
                    "conclusion": existing.get("conclusion"),
                }
            )
            continue
        dispatch_targets.append(workflow)

    # A decision is not green evidence. Record every centrally routed workflow,
    # including nonselected ones and the actual reason for a retry.
    deferred = {item["name"]: item for item in deferred_native}
    reused = {item["name"]: item for item in skipped_existing}
    decisions = []
    for workflow in sorted(workflows, key=lambda x: x["file"]):
        name = str(workflow["name"])
        if name in native_not_applicable:
            decision, reason = "not_applicable", "complete_delta_reviewed_ci_governance_only"
        elif name in deferred:
            decision, reason = "deferred", deferred[name]["reason"]
        elif name in reused:
            decision, reason = "existing", "exact_head_run_" + str(reused[name]["status"])
        elif name in selected:
            decision = "planned"
            reason = ("previous_failed_or_active" if name in previous_failed else
                      "platform_acceptance_full_pr" if accepted_platform and workflow["file"] in NATIVE_WORKFLOWS
                      else "matching_dependency")
        else:
            decision = "not_selected"
            reason = ("canonical_version_only" if version_only_delta else
                      "no_matching_latest_dependency_or_previous_failure")
        decisions.append({"file": workflow["file"], "name": name, "decision": decision, "reason": reason,
                          "previous_run_id": (previous_runs.get(name) or {}).get("id"),
                          "previous_conclusion": (previous_runs.get(name) or {}).get("conclusion")})
    return {
        "schema_version": 1,
        "workflow_decisions": decisions,
        "dispatch_confirmed": [],
        "live_reuse_confirmed": [],
        "action": action,
        "draft": draft,
        "comparison_mode": comparison_mode,
        "comparison_base_sha": comparison_base,
        "head_sha": head_sha,
        "changed_files": files,
        "canonical_version_only_delta": version_only_delta,
        "previous_failed_workflows": sorted(name for name in previous_failed if name in selected),
        "draft_phase": ("platform" if accepted_platform else "functional") if draft else "final",
        "deferred_native": deferred_native,
        "selected_workflows": [str(item["name"]) for item in dispatch_targets],
        "dispatch_targets": dispatch_targets,
        "skipped_existing": skipped_existing,
        "routed_workflow_count": len(workflows),
    }


def write_outputs(plan: dict) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with open(output_path, "a", encoding="utf-8") as handle:
        handle.write(f"target_count={len(plan['dispatch_targets'])}\n")
        handle.write(f"comparison_mode={plan['comparison_mode']}\n")


def self_test() -> None:
    assert glob_regex("frontend/src/**").match("frontend/src/a/b.jsx")
    assert not glob_regex("frontend/src/*").match("frontend/src/a/b.jsx")
    assert glob_regex("*.md").match("README.md")
    assert not glob_regex("*.md").match("docs/README.md")
    assert path_matches("frontend/src/a.jsx", ["frontend/src/**"])
    assert path_matches("docs/a.md", ["docs/**", "!docs/private/**"])
    assert not path_matches("docs/private/a.md", ["docs/**", "!docs/private/**"])
    assert is_canonical_version_only_delta(sorted(CANONICAL_VERSION_FILES))
    assert not is_canonical_version_only_delta(["frontend/package.json"])
    assert not is_canonical_version_only_delta(sorted(CANONICAL_VERSION_FILES | {"README.md"}))

    sample = """name: Demo
on:
  workflow_dispatch:
  pull_request:
    types:
      - ready_for_review
    paths:
      - 'frontend/src/**'
      - '.github/workflows/demo.yml'

jobs:
  demo:
    runs-on: ubuntu-latest
"""
    assert extract_pull_request_paths(sample) == [
        "frontend/src/**",
        ".github/workflows/demo.yml",
    ]

    safe_dispatch_line = "ref: ${{ github.event.pull_request.head.sha || github.sha }}"
    unsafe_dispatch_line = "ref: ${{ github.event.pull_request.head.sha }}"
    assert "github.event.pull_request" in safe_dispatch_line and "||" in safe_dispatch_line
    assert "github.event.pull_request" in unsafe_dispatch_line and "||" not in unsafe_dispatch_line
    assert path_matches("backend/tests/test_unpacking.py", ["backend/tests/**/*unpacking*"])
    assert path_matches("backend/tests/nested/test_unpacking.py", ["backend/tests/**/*unpacking*"])
    workflow = {"path": ".github/workflows/demo.yml", "name": "Demo"}
    run = {"id": 123, "head_sha": "old", "head_branch": "task", "head_repository": {"full_name": "owner/repo"},
           "event": "workflow_dispatch", "actor": {"login": "github-actions[bot]"}, "status": "queued",
           "path": workflow["path"], "name": "Demo"}
    scope = dict(repo="owner/repo", branch="task", old_sha="old", new_sha="new", workflow=workflow)
    assert is_obsolete_router_run(run, **scope)
    for field, value in (("head_sha", "new"), ("head_branch", "other"), ("event", "push"),
                         ("actor", {"login": "human"}), ("status", "completed"), ("path", "other"),
                         ("head_repository", {"full_name": "other/repo"})):
        assert not is_obsolete_router_run(dict(run, **{field: value}), **scope)
    assert not is_obsolete_router_run(run, **dict(scope, branch="main"))
    # Exercise the actual planner without network calls or production mutations.
    from unittest.mock import patch
    def fixture(name, paths):
        return {"name": name, "path": f".github/workflows/{name}.yml",
                "file": f"{name}.yml", "paths": paths}
    inventory = [fixture("changed", ["backend/tests/a.py"]),
                 fixture("green", ["frontend/**"]),
                 fixture("red", ["docs/**"]),
                 fixture("duplicate", ["backend/tests/a.py"]),
                 fixture("active", ["elsewhere/**"])]
    previous = {"green": {"status": "completed", "conclusion": "success"},
                "red": {"status": "completed", "conclusion": "failure"},
                "active": {"status": "in_progress"}}
    current = {"duplicate": {"status": "queued", "id": 1234}}
    module = sys.modules[__name__]
    with patch.object(module, "routed_workflows", return_value=inventory), \
         patch.object(module, "changed_files", return_value=["backend/tests/a.py"]), \
         patch.object(module, "latest_runs_by_name", side_effect=[previous, current]):
        plan = build_plan(repo="owner/repo", token="test", action="synchronize",
                          draft=True, base_sha="base", before_sha="old", head_sha="new")
    assert plan["comparison_mode"] == "latest-delta"
    assert set(plan["selected_workflows"]) == {"changed", "red", "active"}, plan
    assert [item["name"] for item in plan["skipped_existing"]] == ["duplicate"], plan

    # A previous policy/preflight failure before dispatch must not silently
    # lose its changed paths or older failed children on the following repair.
    stalled, source, target, base = "d"*40, "c"*40, "e"*40, "b"*40
    stalled_runs = {"Draft CI targeted router": {"status": "completed", "conclusion": "failure"}}
    def unrecovered_delta(before, after):
        return ["backend/tests/a.py"] if before == source else []
    with patch.object(module, "routed_workflows", return_value=inventory), \
         patch.object(module, "changed_files", side_effect=unrecovered_delta), \
         patch.object(module, "latest_runs_by_name", side_effect=[stalled_runs, previous, current]), \
         patch.object(module, "run_git", side_effect=["", stalled + "\n" + source]):
        recovered = build_plan(repo="owner/repo", token="test", action="synchronize",
                               draft=True, base_sha=base, before_sha=stalled, head_sha=target)
    assert recovered["comparison_mode"] == "recovered-unrouted-delta", recovered
    assert recovered["comparison_base_sha"] == source
    assert set(recovered["selected_workflows"]) == {"changed", "red", "active"}, recovered
    assert [item["name"] for item in recovered["skipped_existing"]] == ["duplicate"]
    assert "green" not in recovered["selected_workflows"]
    # A partial dispatch is not undispatched; keep its actual run inventory.
    with patch.object(module, "routed_workflows", return_value=inventory), \
         patch.object(module, "changed_files", return_value=[]), \
         patch.object(module, "latest_runs_by_name", side_effect=[dict(stalled_runs, red=previous["red"]), {}]):
        partial = build_plan(repo="owner/repo", token="test", action="synchronize",
                             draft=True, base_sha=base, before_sha=stalled, head_sha=target)
    assert partial["comparison_mode"] == "latest-delta"
    assert partial["selected_workflows"] == ["red"]
    # No identifiable ancestor with children: fail safe to the full PR paths.
    with patch.object(module, "routed_workflows", return_value=inventory), \
         patch.object(module, "changed_files", side_effect=lambda before, after: ["backend/tests/a.py"] if before == base else []), \
         patch.object(module, "latest_runs_by_name", side_effect=[stalled_runs, {}]), \
         patch.object(module, "run_git", side_effect=["", stalled]):
        no_source = build_plan(repo="owner/repo", token="test", action="synchronize",
                              draft=True, base_sha=base, before_sha=stalled, head_sha=target)
    assert no_source["comparison_base_sha"] == base
    assert set(no_source["selected_workflows"]) == {"changed", "duplicate"}
    # Real API returns the dynamic run title in both name and display_title.
    from draft_incremental_context import PREFIX, encode_context
    sha = "a" * 40
    marker = PREFIX + encode_context(746, "b" * 40, "c" * 40, sha, 123)
    marked = dict(run, name=marker, display_title=marker, head_sha=sha)
    assert run_matches_workflow(marked, workflow)
    assert not run_matches_workflow(dict(marked, path="other"), workflow)
    assert not run_matches_workflow(dict(marked, actor={"login": "human"}), workflow)
    with patch.object(module, "routed_workflows", return_value=[workflow]), \
         patch.object(module, "runs_for_sha", return_value=[marked]):
        assert latest_runs_by_name("owner/repo", sha, "test") == {"Demo": marked}
    replacement = dict(run, head_sha="new", id=456)
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "routed_workflows", return_value=[workflow]), \
         patch.object(module, "latest_runs_by_name", return_value={"Demo": replacement}), \
         patch.object(module, "runs_for_sha", return_value=[run]), \
         patch.object(module, "api_json", side_effect=[{"status": "ahead"}, [{"number": 1}], run, replacement]), \
         patch.object(module, "api_post") as post:
        assert cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {}) == [123]
        post.assert_called_once_with("owner/repo", "actions/runs/123/cancel", "test")
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "routed_workflows", return_value=[workflow]), \
         patch.object(module, "latest_runs_by_name", return_value={}), \
         patch.object(time, "sleep"), \
         patch.object(module, "api_json", side_effect=[{"status": "ahead"}, [{"number": 1}]]), \
         patch.object(module, "runs_for_sha", return_value=[run]), \
         patch.object(module, "api_post") as post:
        assert cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {}) == []
        post.assert_not_called()
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "routed_workflows", return_value=[workflow]), \
         patch.object(module, "latest_runs_by_name", side_effect=[{}, {"Demo": replacement}]), \
         patch.object(module, "runs_for_sha", return_value=[run]), \
         patch.object(module, "api_json", side_effect=[{"status": "ahead"}, [{"number": 1}], run, replacement]), \
         patch.object(time, "sleep") as wait, \
         patch.object(module, "api_post") as post:
        assert cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {}) == [123]
        wait.assert_called_once_with(5)
        post.assert_called_once_with("owner/repo", "actions/runs/123/cancel", "test")
    for responses in ([{"status": "diverged"}],
                      [{"status": "ahead"}, [{"number": 1}, {"number": 2}]],
                      [{"status": "ahead"}, [{"number": 2}]]):
        with patch.object(module, "current_draft", return_value=True), \
             patch.object(module, "api_json", side_effect=responses), \
             patch.object(module, "api_post") as post:
            assert cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {}) == []
            post.assert_not_called()
    for invalid in (dict(replacement, status="completed", conclusion="failure"),
                    dict(replacement, head_sha="other"),
                    dict(replacement, head_branch="other")):
        with patch.object(module, "current_draft", return_value=True), \
             patch.object(module, "routed_workflows", return_value=[workflow]), \
             patch.object(module, "latest_runs_by_name", return_value={"Demo": replacement}), \
             patch.object(module, "runs_for_sha", return_value=[run]), \
             patch.object(module, "api_json", side_effect=[{"status": "ahead"}, [{"number": 1}], run, invalid]), \
             patch.object(module, "api_post") as post:
            assert cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {}) == []
            post.assert_not_called()
    # Reproduce the GET/POST race and verify that only a confirmed terminal
    # state is harmless. Unexpected HTTP errors or stale/mismatched evidence
    # must still fail the router; never report an unperformed cancellation.
    for message in (
        "Cannot cancel a workflow run that is completed.",
        "Cannot cancel a workflow run that is not in progress.",
        "Unexpected cancellation conflict.",
    ):
        def cancellation_conflict(*args, **kwargs):
            try:
                raise urllib.error.HTTPError("https://api.github.com/test", 409, "Conflict", {}, None)
            except urllib.error.HTTPError as cause:
                raise RuntimeError("dispatch faalde: HTTP 409: " + json.dumps({"message": message})) from cause

        for finished, harmless in (
            (dict(run, status="completed", conclusion="success"), True),
            (dict(run, status="in_progress"), False),
            (dict(run, status="completed", head_sha="new"), False),
            (dict(run, status="completed", id=999), False),
        ):
            with patch.object(module, "current_draft", return_value=True), \
                 patch.object(module, "routed_workflows", return_value=[workflow]), \
                 patch.object(module, "latest_runs_by_name", return_value={"Demo": replacement}), \
                 patch.object(module, "runs_for_sha", return_value=[run]), \
                 patch.object(module, "api_json", side_effect=[{"status": "ahead"}, [{"number": 1}], run, replacement, finished]), \
                 patch.object(module, "api_post", side_effect=cancellation_conflict):
                try:
                    result = cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {})
                except RuntimeError:
                    assert not harmless or message == "Unexpected cancellation conflict."
                else:
                    assert harmless and message != "Unexpected cancellation conflict." and result == [], result
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "routed_workflows", return_value=[workflow]), \
         patch.object(module, "latest_runs_by_name", return_value={"Demo": replacement}), \
         patch.object(module, "runs_for_sha", return_value=[run]), \
         patch.object(module, "api_json", side_effect=[{"status": "ahead"}, [{"number": 1}], run, replacement]), \
         patch.object(module, "api_post", side_effect=RuntimeError("unexpected API error")):
        try:
            cancel_superseded("owner/repo", "test", 1, "task", "old", "new", {})
        except RuntimeError as exc:
            assert str(exc) == "unexpected API error"
        else:
            raise AssertionError("Unexpected cancellation error was swallowed")
    ios = fixture("ios-inhuis-feasibility", ["frontend/**", "backend/**", "packaging/ios-inhuis-probe/**"])
    android = fixture("android-inhuis-testapp", ["packaging/mobile-inhuis-app/**", "frontend/src/features/storeConnections/**"])
    for path in ("frontend/src/features/storeConnections/StoreConnectionsPage.jsx",
                 "frontend/tests/lidl-web-receipt-bridge.contract.mjs",
                 "frontend/src/features/articleSynonyms/ArticleSynonymsPage.jsx"):
        assert not platform_path_matches(ios, path, draft=True)
        assert platform_path_matches(ios, path, draft=False)
    for path in ("frontend/src/features/unknown/New.jsx", "backend/app/api/router.py",
                 "packaging/ios-inhuis-probe/app.mjs"):
        assert platform_path_matches(ios, path, draft=True)
    kassa_spec = "frontend/tests/e2e/f6-kassa-review-controlled-5xx.fullstack.spec.js"
    pr253 = fixture("pr253-full-frontend-regression", ["frontend/tests/e2e/**"])
    for workflow in (ios, pr253, dict(android, paths=["frontend/**"])):
        assert not platform_path_matches(workflow, kassa_spec, draft=True)
        assert platform_path_matches(workflow, kassa_spec, draft=False)
        assert platform_path_matches(workflow, "frontend/tests/e2e/unknown.fullstack.spec.js", draft=True)
        assert platform_path_matches(workflow, "frontend/tests/e2e/store-import-progress.frontend-regression.spec.js", draft=True)
    assert not platform_path_matches(android, "packaging/ios-inhuis-probe/app.mjs", draft=True)
    assert platform_path_matches(android, "frontend/src/features/storeConnections/StoreConnectionsPage.jsx", draft=True)
    for workflow in (ios, android):
        platform_ci = dict(workflow, paths=[*workflow["paths"], *NATIVE_ORCHESTRATION_ONLY])
        for path in NATIVE_ORCHESTRATION_ONLY:
            assert not platform_path_matches(platform_ci, path, draft=True)
            assert not platform_path_matches(platform_ci, path, draft=False)
    # Exact phase marker: no wildcard or carry after a push.
    approved_sha = "e" * 40
    marker = f"DRAFT_PLATFORM_ACCEPTED_SHA: {approved_sha}"
    assert platform_accepted(marker, approved_sha)
    assert not platform_accepted(marker, "f" * 40)
    assert not platform_accepted(marker + "\n" + marker, approved_sha)
    assert not platform_accepted("prefix " + marker, approved_sha)
    assert not platform_accepted("", approved_sha)
    live = {"number": 123, "state": "open", "draft": True, "body": marker,
            "head": {"sha": approved_sha, "ref": "task", "repo": {"full_name": "owner/repo"}},
            "base": {"sha": "a"*40, "ref": "main", "repo": {"full_name": "owner/repo"}}}
    with patch.object(module, "api_json", return_value=live):
        assert current_platform_acceptance("owner/repo", "test", 123, "task", "a"*40, approved_sha)
        assert not current_platform_acceptance("owner/repo", "test", 123, "task", "b"*40, approved_sha)
        assert not current_platform_acceptance("owner/repo", "test", 123, "task", "a"*40, "f"*40)
        assert current_ios_runner_pool("owner/repo", "test", 123, "task", "a"*40, approved_sha) == "arm64"
    choice = f"DRAFT_IOS_RUNNER_POOL: {approved_sha} intel"
    assert ios_runner_pool(marker + "\n" + choice, approved_sha) == "intel"
    assert ios_runner_pool(marker + "\n" + choice.replace("intel", "arm64"), approved_sha) == "arm64"
    for invalid in (choice + "\n" + choice, choice.replace("intel", "large"),
                    choice.replace(approved_sha, "f"*40), "DRAFT_IOS_RUNNER_POOL: intel"):
        try:
            ios_runner_pool(invalid, approved_sha)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid iOS runner pool request accepted")
    with patch.object(module, "api_json", return_value=dict(live, body=marker+"\n"+choice)):
        assert current_ios_runner_pool("owner/repo", "test", 123, "task", "a"*40, approved_sha) == "intel"
        try:
            current_ios_runner_pool("owner/repo", "test", 123, "task", "b"*40, approved_sha)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Invalid candidate runner pool request accepted")

    functional = fixture("functional", ["backend/**"])
    native_inventory = [functional, dict(ios, paths=["backend/**"]), dict(android, paths=["backend/**"])]
    old_native = {ios["name"]: {"status": "completed", "conclusion": "failure", "id": 41},
                  android["name"]: {"status": "in_progress", "id": 42}}
    for approval in (False, True):
        with patch.object(module, "routed_workflows", return_value=native_inventory), \
             patch.object(module, "changed_files", return_value=["backend/app/api/router.py"]), \
             patch.object(module, "latest_runs_by_name", side_effect=[old_native, {}]):
            phase = build_plan(repo="owner/repo", token="test", action="synchronize",
                               draft=True, base_sha="base", before_sha="old", head_sha="new",
                               accepted_platform=approval)
        expected = {functional["name"], ios["name"], android["name"]} if approval else {functional["name"]}
        assert set(phase["selected_workflows"]) == expected, phase
        assert set(x["name"] for x in phase["deferred_native"]) == (
            set() if approval else {ios["name"], android["name"]})
        if not approval:
            assert {x["previous_run_id"] for x in phase["deferred_native"]} == {41, 42}
    # Governance-only candidates do not resurrect unrelated native failure.
    with patch.object(module, "routed_workflows", return_value=native_inventory), \
         patch.object(module, "changed_files", return_value=["scripts/ci/draft_workflow_router.py"]), \
         patch.object(module, "latest_runs_by_name", side_effect=[old_native, {}]):
        phase = build_plan(repo="owner/repo", token="test", action="synchronize",
                           draft=True, base_sha="base", before_sha="old", head_sha="new")
        assert not phase["deferred_native"] and not phase["selected_workflows"]
        assert sum(d["decision"] == "not_applicable" for d in phase["workflow_decisions"]) == 2
    # Approval after several commits, and unchanged non-Draft coverage.
    for draft, approval, action in ((True, True, "edited"), (False, False, "synchronize"),
                                    (True, False, "edited")):
        with patch.object(module, "routed_workflows", return_value=native_inventory), \
             patch.object(module, "changed_files", side_effect=lambda before, after: [] if before == after else ["backend/app/api/router.py"]), \
             patch.object(module, "latest_runs_by_name", return_value={}):
            phase = build_plan(repo="owner/repo", token="test", action=action,
                               draft=draft, base_sha="base", before_sha="old", head_sha="new",
                               accepted_platform=approval)
        assert set(phase["selected_workflows"]) == (
            {functional["name"], ios["name"], android["name"]} if approval or not draft else set())
    from types import SimpleNamespace
    native_args = SimpleNamespace(repo="owner/repo", pr_number=123, head_ref="task",
                                 base_sha="a"*40, head_sha=approved_sha)
    with patch.object(module, "api_json", return_value=dict(live, body=marker+"\n"+choice)):
        assert native_dispatch_inputs("ios-inhuis-feasibility.yml", native_args, "test") == {
            "router_pr":"123", "router_base":"a"*40, "router_draft":"true", "runner_pool":"intel"}
        assert native_dispatch_inputs("android-inhuis-testapp.yml", native_args, "test") == {
            "router_pr":"123", "router_base":"a"*40, "candidate_sha":approved_sha}
    args = SimpleNamespace(action="synchronize", pr_number=123, base_sha="a"*40,
                           before_sha="b"*40, head_sha="c"*40)
    with patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}):
        recovered_context = incremental_dispatch_inputs("pr253-full-frontend-regression.yml", args, True,
                                                        recovered_before="d"*40)["router_context"]
        assert recovered_context.split(":")[2] == "d"*40

    with patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}):
        context = incremental_dispatch_inputs("pr253-full-frontend-regression.yml", args, True)
        assert context.get("router_context", "").split(":") == ["123", "a"*40, "b"*40, "c"*40, "42"]
        assert incremental_dispatch_inputs("tp-ci-04-inventory-shared-stack-postgresql-validation.yml", args, True) == context
        assert incremental_dispatch_inputs("pr253-full-frontend-regression.yml", args, False) == {}
        assert incremental_dispatch_inputs("ios-inhuis-feasibility.yml", args, True) == {}
        args.action = "opened"
        assert incremental_dispatch_inputs("pr253-full-frontend-regression.yml", args, True)["router_context"].split(":")[2] == "a"*40
    # Platform release is a scheduling transition, not a new candidate or a
    # manual test. Every registered incremental planner must keep its context.
    from draft_incremental_context import parse_context
    shared_files = [Path(c["workflow_file"]).name for c in json.loads(
        Path("quality/ci/f7_pr_fast_regression_gate.json").read_text())["clusters"]]
    frontend_file = "pr253-full-frontend-regression.yml"
    incremental_files = [frontend_file, *shared_files]
    assert len(shared_files) == 5
    args.action, args.before_sha = "edited", ""
    args.repo, args.head_ref = "owner/repo", "task"
    parent, prior = "d"*40, "e"*40
    history = parent + "\n" + prior
    release = dict(accepted_platform=True, token="test")
    with patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}), \
         patch.object(module, "run_git", return_value=history) as git, \
         patch("draft_incremental_context.source_runs", side_effect=[[], [{"conclusion": "success"}]]) as runs:
        assert incremental_dispatch_inputs(frontend_file, args, True) == {}
        assert incremental_dispatch_inputs(frontend_file, args, False, **release) == {}
        assert incremental_dispatch_inputs("ios-inhuis-feasibility.yml", args, True, **release) == {}
        for file in incremental_files:
            inputs = incremental_dispatch_inputs(file, args, True, **release)
            ctx = parse_context(inputs["router_context"])
            assert ctx == {"pr": "123", "base": args.base_sha, "head": args.head_sha,
                           "before": prior if file == frontend_file else parent, "router_run": "42"}
        assert runs.call_count == 2  # shared planner already scans its own history
        runs.assert_called_with(args.repo, frontend_file, prior, args.pr_number,
                                args.base_sha, args.head_ref, "test", include_unfinished=True)
        git.assert_called_with("rev-list", "--first-parent", "--max-count=8",
                               args.head_sha + "^1", "^" + args.base_sha)
    # A newer red, unfinished or unreadable source must never be bypassed.
    for latest in ([{"conclusion": "failure"}], [{"status": "in_progress"}], None):
        with patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}), \
             patch.object(module, "run_git", return_value=history), \
             patch("draft_incremental_context.source_runs", return_value=latest) as runs:
            ctx = parse_context(incremental_dispatch_inputs(frontend_file, args, True, **release)["router_context"])
            assert ctx["before"] == parent
            runs.assert_called_once()
    # No usable history still sends a verified context; existing planners
    # fail closed to the complete applicable test plan, not unproven reuse.
    for result in ("", "not-a-sha"):
        with patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}), \
             patch.object(module, "run_git", return_value=result):
            ctx = parse_context(incremental_dispatch_inputs(frontend_file, args, True, **release)["router_context"])
            assert ctx["before"] == args.base_sha

    with patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}), \
         patch.object(module, "run_git", side_effect=subprocess.CalledProcessError(128, "git")):
        ctx = parse_context(incremental_dispatch_inputs(frontend_file, args, True, **release)["router_context"])
        assert ctx["before"] == args.base_sha
    with patch.dict(os.environ, {"GITHUB_RUN_ID": ""}), \
         patch.object(module, "run_git", return_value=""):
        try:
            incremental_dispatch_inputs(frontend_file, args, True, **release)
        except RuntimeError as exc:
            assert "incremental router context unavailable" in str(exc)
        else:
            raise AssertionError("Platform release silently dropped the context")

    # Exercise the actual dispatch path: full applicable selection remains,
    # exact-head green/active runs are kept, and missing checks receive context.
    import tempfile
    inventory = [fixture(file.removesuffix(".yml"), ["backend/**"]) for file in incremental_files]
    green, active = inventory[1], inventory[2]
    existing = {green["name"]: {"id": 101, "status": "completed", "conclusion": "success"},
                active["name"]: {"id": 102, "status": "in_progress"}}
    with tempfile.TemporaryDirectory() as temp, \
         patch.dict(os.environ, {"GITHUB_RUN_ID": "42", "GITHUB_TOKEN": "test", "GITHUB_OUTPUT": ""}), \
         patch.object(sys, "argv", ["router", "run", "--repo", args.repo, "--action", "edited",
                                  "--draft", "true", "--base-sha", args.base_sha, "--head-sha", args.head_sha,
                                  "--head-ref", args.head_ref, "--pr-number", str(args.pr_number),
                                  "--evidence", str(Path(temp) / "plan.json")]), \
         patch.object(module, "routed_workflows", return_value=inventory), \
         patch.object(module, "changed_files", return_value=["backend/app/api/router.py"]), \
         patch.object(module, "current_platform_acceptance", return_value=True), \
         patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "latest_runs_by_name", return_value=existing), \
         patch.object(module, "run_git", return_value=history), \
         patch("draft_incremental_context.source_runs", side_effect=[[], [{"conclusion": "success"}]]), \
         patch.object(module, "api_post") as post:
        assert main() == 0
        saved = json.loads((Path(temp) / "plan.json").read_text())
        assert saved["comparison_mode"] == "full-pr"
        assert {x["run_id"] for x in saved["skipped_existing"]} == {101, 102}
        assert set(saved["dispatch_confirmed"]) == set(incremental_files) - {green["file"], active["file"]}
        assert post.call_count == len(incremental_files) - 2
        for call in post.call_args_list:
            payload = call.args[3]
            expected = prior if frontend_file in call.args[1] else parent
            assert parse_context(payload["inputs"]["router_context"])["before"] == expected
    exact = {"head_sha": "new", "head_branch": "task", "status": "completed", "conclusion": "success"}
    native = {"file": "ios-inhuis-feasibility.yml", "name": "Inhuis iOS isolated feasibility"}
    native_only = {"dispatch_targets": [native], "skipped_existing": []}
    prerequisites = platform_prerequisite_names(native_only, native)
    assert set(prerequisites) == set(NATIVE_DIRECT_PREREQUISITES)
    assert native["name"] not in prerequisites
    assert "Draft CI targeted router" not in prerequisites
    # Direct prerequisites must really trigger on every PR synchronization.
    # Otherwise the router polls for a run GitHub never creates.
    direct_by_name = {}
    for workflow_path in WORKFLOW_DIR.glob("*.yml"):
        source = workflow_path.read_text(encoding="utf-8")
        name = workflow_name(source, workflow_path.name)
        if name in NATIVE_DIRECT_PREREQUISITES:
            assert name not in direct_by_name, name
            direct_by_name[name] = source
    assert set(direct_by_name) == set(NATIVE_DIRECT_PREREQUISITES)
    for name, source in direct_by_name.items():
        assert not extract_pull_request_paths(source), f"{name}: required direct gate has a PR path filter"
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "latest_runs_by_name", return_value={n: exact for n in prerequisites}):
        assert wait_for_platform_prerequisites("owner/repo", "test", "new", "task", 1, prerequisites)
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "latest_runs_by_name", return_value={n: dict(exact, conclusion="failure") for n in prerequisites}):
        assert not wait_for_platform_prerequisites("owner/repo", "test", "new", "task", 1, prerequisites)
    mixed = {"dispatch_targets": [native, {"file": "android-inhuis-testapp.yml", "name": "Android"}],
             "skipped_existing": [{"name": "Frontend"}]}
    assert set(platform_prerequisite_names(mixed, native)) == set(prerequisites) | {"Android", "Frontend"}

    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "latest_runs_by_name", return_value={"A": exact, "B": exact}):
        assert wait_for_platform_prerequisites("owner/repo", "test", "new", "task", 1, ["A", "B"])
    with patch.object(module, "current_draft", return_value=True), \
         patch.object(module, "latest_runs_by_name", return_value={"A": dict(exact, conclusion="failure")}):
        assert not wait_for_platform_prerequisites("owner/repo", "test", "new", "task", 1, ["A"])
    with patch.object(module, "current_draft", return_value=False):
        assert not wait_for_platform_prerequisites("owner/repo", "test", "new", "task", 1, ["A"])
    print("DRAFT_CI_ROUTER_PLANNER_AND_CANCEL_CONTRACT_GREEN")
    print("DRAFT_CI_ROUTER_SELF_TEST_GREEN")


# Always-on direct checks are independent of this router, including when
# the only selected routed authority is iOS. Never wait on the router itself.
NATIVE_DIRECT_PREREQUISITES = (
    "Change risk classification",
    "Incremental CI carry-forward validation",
    "PostgreSQL test infrastructure boundary",
    "UI styleguide governance validation",
    "Release version sync validation",
    "P0 residual matrix closure",
)


def platform_prerequisite_names(plan, native):
    names = set(NATIVE_DIRECT_PREREQUISITES)
    names.update(str(x["name"]) for x in plan["dispatch_targets"]
                 if x["file"] != native["file"] and not (
                     native["file"] == "android-inhuis-testapp.yml" and x["file"] in NATIVE_WORKFLOWS))
    names.update(str(x["name"]) for x in plan["skipped_existing"]
                 if x["name"] != native["name"] and not (
                     native["file"] == "android-inhuis-testapp.yml" and x.get("file") in NATIVE_WORKFLOWS))
    return sorted(names)


def wait_for_platform_prerequisites(repo, token, sha, branch, number, names):
    # Bounded by router job timeout; never treat missing/skipped/cancelled as green.
    # Keep polling on cheap Linux rather than reserving a macOS runner.
    names = set(names)
    if not number or not names:
        return False
    for attempt in range(90):
        if not current_draft(repo, token, number, branch, sha):
            return False
        runs = latest_runs_by_name(repo, sha, token)
        relevant = [runs.get(name, {}) for name in names]
        if any(run.get("status") == "completed" and run.get("conclusion") != "success"
               for run in relevant):
            return False
        if all(run.get("head_sha") == sha and run.get("head_branch") == branch
               and run.get("status") == "completed" and run.get("conclusion") == "success"
               for run in relevant):
            return True
        if attempt != 89:
            time.sleep(10)
    return False


# Only planners that explicitly accept the verified context receive it.
def platform_incremental_before(file_name, args, token):
    """Recover a comparison ancestor for an accepted edit (no event.before).

    Shared planners already scan up to eight first-parent candidates, retaining
    per-group evidence and stopping on red/unknown results. PR253 instead checks
    one source SHA, so locate its latest identifiable attempt, never an older
    green behind a newer red, active or uninspectable attempt.
    The child planner still validates ancestry, exact PR/base/branch provenance,
    actual test outcomes and the entire source-to-head delta.
    """
    from draft_incremental_context import SHA, source_runs
    try:
        # Exclude main ancestry, not merely the immediate parent: one push can
        # contain several commits, and a merge can introduce a second parent.
        history = run_git("rev-list", "--first-parent", "--max-count=8",
                          args.head_sha + "^1", "^" + args.base_sha).splitlines()
    except (OSError, subprocess.SubprocessError):
        history = []
    if not history or any(not SHA.fullmatch(sha) or sha == args.head_sha for sha in history):
        return args.base_sha
    if file_name != "pr253-full-frontend-regression.yml":
        return history[0]  # the shared planner owns cumulative proof selection
    for sha in history:
        runs = source_runs(args.repo, file_name, sha, args.pr_number,
                           args.base_sha, args.head_ref, token, include_unfinished=True)
        if runs is None:
            # Unknown inventory: don't inspect older attempts or fabricate proof.
            return history[0]
        if runs:
            return sha
    return history[0]


def incremental_dispatch_inputs(file_name, args, draft, *, accepted_platform=False, token="", recovered_before=""):
    from draft_incremental_context import encode_context
    if not (draft and args.pr_number and
            (args.action in {"synchronize", "opened", "reopened"}
             or (args.action == "edited" and accepted_platform))):
        return {}
    if not (file_name == "pr253-full-frontend-regression.yml"
            or re.fullmatch(r"tp-ci-0[23457]-.+-shared-stack-postgresql-validation\.yml", file_name)):
        return {}
    if args.action == "edited":
        before = platform_incremental_before(file_name, args, token)
    else:
        before = (recovered_before or args.before_sha) if args.action == "synchronize" else args.base_sha
    value = encode_context(args.pr_number, args.base_sha, before,
                           args.head_sha, os.getenv("GITHUB_RUN_ID", ""))
    if args.action == "edited":
        if not value:
            raise RuntimeError("Platform release: verified incremental router context unavailable")
        print(f"ROUTER_PLATFORM_INCREMENTAL_CONTEXT={file_name}:{before}")
    return {"router_context": value} if value else {}


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("self-test")

    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--repo", required=True)
    run_parser.add_argument("--action", required=True)
    run_parser.add_argument("--draft", required=True)
    run_parser.add_argument("--base-sha", required=True)
    run_parser.add_argument("--before-sha", default="")
    run_parser.add_argument("--head-sha", required=True)
    run_parser.add_argument("--head-ref", required=True)
    run_parser.add_argument("--pr-number", type=int, default=0)
    run_parser.add_argument("--evidence", default="draft-ci-router-plan.json")

    args = parser.parse_args()
    if args.command == "self-test":
        self_test()
        return 0

    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("GITHUB_TOKEN ontbreekt")

    draft = str(args.draft).strip().lower() == "true"
    accepted = draft and current_platform_acceptance(args.repo, token, args.pr_number,
                                                      args.head_ref, args.base_sha, args.head_sha)
    if args.action == "edited" and not accepted:
        print("ROUTER_PLATFORM_RELEASE_NOT_REQUESTED")
        print("DRAFT_CI_ROUTER_GREEN")
        return 0
    plan = build_plan(
        repo=args.repo,
        token=token,
        action=args.action,
        draft=draft,
        base_sha=args.base_sha,
        before_sha=args.before_sha,
        head_sha=args.head_sha,
        accepted_platform=accepted,
        pr_number=args.pr_number,
        head_ref=args.head_ref,
    )
    Path(args.evidence).write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(f"ROUTER_COMPARISON_MODE={plan['comparison_mode']}")
    print(f"ROUTER_CHANGED_FILE_COUNT={len(plan['changed_files'])}")
    print(f"ROUTER_CANONICAL_VERSION_ONLY_DELTA={'true' if plan['canonical_version_only_delta'] else 'false'}")
    print(f"ROUTER_ROUTED_WORKFLOW_COUNT={plan['routed_workflow_count']}")
    print(f"ROUTER_DRAFT_PHASE={plan['draft_phase']}")
    for item in plan["deferred_native"]:
        print(f"ROUTER_NATIVE_DEFERRED={item['file']}:{item['reason']}:prior={item['previous_conclusion']}")
    print(f"ROUTER_TARGET_COUNT={len(plan['dispatch_targets'])}")
    for item in plan["dispatch_targets"]:
        print(f"ROUTER_TARGET={item['file']}")
    for item in plan["skipped_existing"]:
        print(f"ROUTER_REUSE_EXISTING={item['name']}:{item['status']}:{item.get('conclusion')}")

    # Dispatch functional authorities first, then Android, then iOS.
    # Both native platforms require PO acceptance and same-SHA prerequisites.
    targets = sorted(plan["dispatch_targets"], key=lambda item: {
        "android-inhuis-testapp.yml": 1, "ios-inhuis-feasibility.yml": 2
    }.get(item["file"], 0))
    for item in targets:
        if draft and item["file"] in NATIVE_WORKFLOWS:
            if not current_platform_acceptance(args.repo, token, args.pr_number,
                    args.head_ref, args.base_sha, args.head_sha):
                raise RuntimeError("Native platform withheld: exact-candidate PO acceptance missing")
            prerequisites = platform_prerequisite_names(plan, item)
            print("ROUTER_NATIVE_PREREQUISITES=" + ",".join(prerequisites))
            if not wait_for_platform_prerequisites(args.repo, token, args.head_sha,
                    args.head_ref, args.pr_number, prerequisites):
                print("ROUTER_NATIVE_BLOCKED=" + item["file"])
                raise RuntimeError("Native platform withheld: relevant exact-candidate prerequisite failed or remains unproven")
            if not current_platform_acceptance(args.repo, token, args.pr_number,
                    args.head_ref, args.base_sha, args.head_sha):
                raise RuntimeError("Native platform withheld: PO acceptance changed while waiting")
        if draft and args.pr_number and not current_draft(args.repo, token, args.pr_number, args.head_ref, args.head_sha):
            raise RuntimeError("Draft candidate changed before dispatch")
        existing = latest_runs_by_name(args.repo, args.head_sha, token).get(str(item["name"]), {})
        existing_usable = (existing.get("status") in ACTIVE_STATUSES or existing.get("conclusion") == "success")
        if existing_usable and item["file"] in NATIVE_WORKFLOWS and args.pr_number:
            from native_exact_gate import router_existing
            existing_usable = router_existing(args.repo, token, item["path"], args.pr_number,
                                              args.base_sha, args.head_sha, args.head_ref, existing)
        if existing_usable:
            plan["live_reuse_confirmed"].append({"file": item["file"], "run_id": existing.get("id"),
                                                 "status": existing.get("status"), "conclusion": existing.get("conclusion")})
            Path(args.evidence).write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"ROUTER_REUSE_LIVE={item['file']}")
            continue
        file_name = str(item["file"])
        inputs = incremental_dispatch_inputs(file_name, args, draft,
                                               accepted_platform=accepted, token=token,
                                               recovered_before=(plan["comparison_base_sha"]
                                                   if plan["comparison_mode"] == "recovered-unrouted-delta" else ""))
        if file_name in NATIVE_WORKFLOWS and draft and args.pr_number:
            inputs = native_dispatch_inputs(file_name, args, token)
            if file_name == "ios-inhuis-feasibility.yml":
                plan["ios_runner_pool"] = inputs["runner_pool"]
                print("ROUTER_IOS_RUNNER_POOL=" + inputs["runner_pool"])
        api_post(
            args.repo,
            f"actions/workflows/{urllib.parse.quote(file_name)}/dispatches",
            token,
            {"ref": args.head_ref, **({"inputs": inputs} if inputs else {})},
        )
        plan["dispatch_confirmed"].append(file_name)
        Path(args.evidence).write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"ROUTER_DISPATCHED={file_name}")

    if draft and args.action == "synchronize" and args.pr_number:
        plan["cancelled_obsolete_runs"] = cancel_superseded(args.repo, token, args.pr_number, args.head_ref, args.before_sha, args.head_sha, plan)
        Path(args.evidence).write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"ROUTER_CANCELLED_OBSOLETE={len(plan['cancelled_obsolete_runs'])}")
    write_outputs(plan)
    print("DRAFT_CI_ROUTER_GREEN")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"DRAFT_CI_ROUTER_ERROR={exc}", file=sys.stderr)
        raise

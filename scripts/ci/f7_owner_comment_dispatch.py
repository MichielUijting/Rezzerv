"""Owner-only bridge to the existing manual F7 Full Regression workflow.

The issue_comment workflow runs trusted default-branch code, not PR code.
No shell interpolation, merge, release, branch mutation or test-gate bypass.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

COMMAND = re.compile(r"/inhuis-f7 ([0-9a-f]{40})", re.ASCII)
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", re.ASCII)
BRANCH = re.compile(r"codex/[a-z0-9][a-z0-9_./-]*", re.ASCII)
WORKFLOW = "f7-full-regression-gate.yml"
ACTIVE = {"queued", "in_progress", "requested", "waiting", "pending"}
PREFLIGHT = {
    "Change risk classification",
    "F7-02 PR Fast Regression aggregate gate",
    "Release version sync validation",
    "Release package validation",
    "UI styleguide governance validation",
    "Draft CI targeted router",
}


def authorized_request(event, repo, command=COMMAND):
    """Treat the GitHub-authored event as data; never evaluate comment text."""
    if not REPOSITORY.fullmatch(repo):
        raise ValueError("invalid_repository")
    repository = event.get("repository") or {}
    owner = repository.get("owner") or {}
    comment = event.get("comment") or {}
    actor = comment.get("user") or {}
    issue = event.get("issue") or {}
    if repository.get("full_name") != repo or event.get("action") != "created":
        raise ValueError("wrong_event")
    if repository.get("default_branch") != "main":
        raise ValueError("unexpected_default_branch")
    if (actor.get("type") != "User" or not owner.get("id")
            or actor.get("id") != owner["id"]
            or actor.get("login") != owner.get("login")
            or comment.get("author_association") != "OWNER"):
        raise ValueError("owner_required")
    if not isinstance(issue.get("pull_request"), dict) or issue.get("state") != "open":
        raise ValueError("open_pr_required")
    number = issue.get("number")
    if type(number) is not int or number <= 0:
        raise ValueError("invalid_pr_number")
    match = command.fullmatch(comment.get("body") or "")
    if not match:
        raise ValueError("invalid_exact_sha_command")
    return number, match.group(1)


def candidate(pr, *, repo, number, sha, main_sha):
    head = pr.get("head") or {}
    base = pr.get("base") or {}
    branch = head.get("ref") or ""
    if (pr.get("number") != number or pr.get("state") != "open"
            or pr.get("merged") is not False
            or (head.get("repo") or {}).get("full_name") != repo
            or (base.get("repo") or {}).get("full_name") != repo
            or base.get("ref") != "main" or base.get("sha") != main_sha):
        raise ValueError("wrong_pr_repository_base_or_state")
    if (not BRANCH.fullmatch(branch) or ".." in branch
            or "//" in branch or branch.endswith(("/", ".", ".lock"))):
        raise ValueError("invalid_task_branch")
    if head.get("sha") != sha:
        raise ValueError("stale_candidate")
    return branch


def require_preflight(runs, sha, branch, number, base_sha):
    latest = {}
    for run in runs:
        if run.get("head_sha") != sha or run.get("head_branch") != branch:
            continue
        name = run.get("name")
        if run.get("event") != "pull_request" or not any(
            pr.get("number") == number
            and (pr.get("base") or {}).get("ref") == "main"
            and (pr.get("base") or {}).get("sha") == base_sha
            and (pr.get("head") or {}).get("sha") == sha
            for pr in (run.get("pull_requests") or [])
        ):
            continue
        if name not in PREFLIGHT:
            continue
        old = latest.get(name)
        if old is None or run["id"] > old["id"]:
            latest[name] = run
    if any(latest.get(name, {}).get("status") != "completed"
           or latest.get(name, {}).get("conclusion") != "success"
           for name in PREFLIGHT):
        raise ValueError("preflight_not_proven")


def already_requested(runs, sha, branch):
    for run in runs:
        if run.get("head_sha") != sha or run.get("head_branch") != branch:
            continue
        if run.get("status") in ACTIVE:
            return True
        # A manual F7 dispatch always forces all 21 authorities. An ordinary
        # green PR decision could have used the S/M risk-authorized bypass.
        if (run.get("event") == "workflow_dispatch"
                and run.get("status") == "completed" and run.get("conclusion") == "success"):
            return True
    return False


def gh_api(method, endpoint, payload=None):
    command = ["gh", "api", "--method", method, endpoint]
    if payload is not None:
        command += ["--input", "-"]
    result = subprocess.run(command, input=json.dumps(payload) if payload is not None else None,
                            text=True, capture_output=True, check=True, timeout=30)
    return json.loads(result.stdout) if result.stdout.strip() else None


def request(event, repo, api=gh_api):
    number, sha = authorized_request(event, repo)
    prefix = f"repos/{repo}"
    main_sha = api("GET", f"{prefix}/branches/main")["commit"]["sha"]
    pr_endpoint = f"{prefix}/pulls/{number}"
    branch = candidate(api("GET", pr_endpoint), repo=repo, number=number, sha=sha, main_sha=main_sha)
    runs = api("GET", f"{prefix}/actions/runs?head_sha={sha}&event=pull_request&per_page=100")
    require_preflight(runs["workflow_runs"], sha, branch, number, main_sha)
    endpoint = f"{prefix}/actions/workflows/{WORKFLOW}"
    existing = api("GET", f"{endpoint}/runs?head_sha={sha}&per_page=100")
    if already_requested(existing["workflow_runs"], sha, branch):
        return "F7_OWNER_COMMAND_ALREADY_REQUESTED"
    # Check live identity again directly before the only side effect.
    latest_main = api("GET", f"{prefix}/branches/main")["commit"]["sha"]
    if latest_main != main_sha or candidate(api("GET", pr_endpoint), repo=repo, number=number,
                                            sha=sha, main_sha=latest_main) != branch:
        raise ValueError("candidate_changed_before_dispatch")
    api("POST", f"{endpoint}/dispatches",
        {"ref": branch, "inputs": {"candidate_ref": branch, "candidate_sha": sha}})
    return "F7_OWNER_COMMAND_DISPATCH_ACCEPTED"


def main():
    if os.environ.get("GITHUB_EVENT_NAME") != "issue_comment":
        raise SystemExit("F7_OWNER_COMMAND_REJECTED: wrong_event")
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        print(request(event, os.environ["GITHUB_REPOSITORY"]))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        # No raw comment, token, API response or command output in workflow logs.
        raise SystemExit("F7_OWNER_COMMAND_REJECTED: authorization, candidate, preflight or API check failed") from None


if __name__ == "__main__":
    main()

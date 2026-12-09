"""Verified context bridge for Draft-router dispatches; never final proof."""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

PREFIX = "Draft incremental "
SHA = re.compile(r"[0-9a-f]{40}")
BOT = "github-actions[bot]"
ROOT = Path(__file__).resolve().parents[2]


def is_iterative_dispatch(run):
    return (run.get("event") == "workflow_dispatch"
            and str(run.get("display_title") or "").startswith(PREFIX))


def encode_context(pr, base, before, head, router_run):
    raw = ":".join(map(str, (pr, base, before, head, router_run)))
    return raw if parse_context(raw) else ""


def parse_context(value):
    parts = str(value or "").split(":")
    if len(parts) != 5:
        return None
    pr, base, before, head, run = parts
    if not (pr.isdecimal() and int(pr) > 0 and run.isdecimal() and int(run) > 0
            and all(SHA.fullmatch(x) and x != "0"*40 for x in (base, before, head))
            and before != head and base != head):
        return None
    return {"pr": pr, "base": base, "before": before, "head": head, "router_run": run}


def api(repo, endpoint, token):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/{endpoint}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def repo_is(run, repo):
    return (run.get("head_repository") or {}).get("full_name") == repo


def pr_context(run, pr, base):
    return any(str(x.get("number")) == str(pr)
               and (x.get("base") or {}).get("sha") == base
               for x in run.get("pull_requests") or [])


def source_matches(run, *, repo, pr, base, branch, sha):
    if (run.get("head_sha") != sha or run.get("head_branch") != branch
            or not repo_is(run, repo) or run.get("status") != "completed"):
        return False
    if run.get("event") == "pull_request":
        return pr_context(run, pr, base)
    if not is_iterative_dispatch(run) or (run.get("actor") or {}).get("login") != BOT:
        return False
    context = parse_context(run["display_title"][len(PREFIX):])
    return bool(context and context["pr"] == str(pr)
                and context["base"] == base and context["head"] == sha)


def verified_event(repo, event, token):
    """Return original PR-shaped comparison context, or None for a full run."""
    try:
        if os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or not token:
            return None
        raw = (event.get("inputs") or {}).get("router_context")
        ctx = parse_context(raw)
        if not ctx:
            return None
        branch = os.environ["GITHUB_REF_NAME"]
        head = os.environ["GITHUB_SHA"]
        if head != ctx["head"] or branch == "main":
            return None
        checked = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.strip()
        if checked != head:
            return None
        run = api(repo, "actions/runs/" + os.environ["GITHUB_RUN_ID"], token)
        if not (run.get("event") == "workflow_dispatch"
                and run.get("head_sha") == head and run.get("head_branch") == branch
                and repo_is(run, repo) and (run.get("actor") or {}).get("login") == BOT
                and run.get("display_title") == PREFIX + raw):
            return None
        origin = api(repo, "actions/runs/" + ctx["router_run"], token)
        if not (origin.get("name") == "Draft CI targeted router"
                and origin.get("event") == "pull_request"
                and origin.get("head_sha") == head and origin.get("head_branch") == branch
                and repo_is(origin, repo) and pr_context(origin, ctx["pr"], ctx["base"])):
            return None
        pr = api(repo, "pulls/" + ctx["pr"], token)
        if not (pr.get("state") == "open" and pr.get("draft") is True
                and str(pr.get("number")) == ctx["pr"]
                and pr["head"]["sha"] == head and pr["head"]["ref"] == branch
                and pr["head"]["repo"]["full_name"] == repo
                and pr["base"]["sha"] == ctx["base"] and pr["base"]["ref"] == "main"
                and pr["base"]["repo"]["full_name"] == repo):
            return None
        print("DRAFT_INCREMENTAL_CONTEXT_VERIFIED=" + ctx["pr"])
        return {"action": "synchronize", "before": ctx["before"], "after": head,
                "pull_request": pr, "number": int(ctx["pr"])}
    except Exception as exc:
        print("DRAFT_INCREMENTAL_CONTEXT_FALLBACK=" + type(exc).__name__)
        return None


def source_runs(repo, workflow_file, sha, pr, base, branch, token):
    try:
        workflow = urllib.parse.quote(Path(workflow_file).name, safe="")
        query = urllib.parse.urlencode({"head_sha": sha, "per_page": 50})
        payload = api(repo, f"actions/workflows/{workflow}/runs?{query}", token)
        rows = [r for r in payload.get("workflow_runs", [])
                if source_matches(r, repo=repo, pr=pr, base=base, branch=branch, sha=sha)]
        return sorted(rows, key=lambda x: (x.get("created_at") or "", x.get("id") or 0),
                      reverse=True)
    except Exception as exc:
        print("DRAFT_INCREMENTAL_SOURCE_FALLBACK=" + type(exc).__name__)
        return []


def jobs_for_run(repo, run, token):
    try:
        payload = api(repo, f"actions/runs/{int(run['id'])}/jobs?filter=latest&per_page=100", token)
        jobs = payload.get("jobs") or []
        if payload.get("total_count") != len(jobs):
            return []
        return jobs
    except Exception:
        return []


def step_success(jobs, name):
    steps = [s for j in jobs for s in j.get("steps") or [] if s.get("name") == name]
    return len(steps) == 1 and steps[0].get("status") == "completed" and steps[0].get("conclusion") == "success"


def full_frontend_source(repo, runs, token):
    # A green targeted or carry-only run is not proof of the whole suite.
    for run in runs:
        if run.get("conclusion") == "success" and step_success(
            jobs_for_run(repo, run, token), "Run complete frontend regression set"
        ):
            return run
    return None


def shared_steps(workflow_file, authorities):
    """Use existing workflow step IDs, not a second hand-maintained mapping."""
    source = (ROOT / workflow_file).read_text(encoding="utf-8")
    found = {}
    for match in re.finditer(r"(?m)^      - name: (.+)\n        id: ([a-z0-9_]+)\n", source):
        name, key = match.groups()
        if key in authorities:
            if key in found:
                return {}
            found[key] = name
    return found if set(found) == set(authorities) else {}


def shared_green_authorities(repo, run, token, workflow_file, authorities):
    # continue-on-error can report a failed step as green in the Jobs API.
    # Require the workflow's selected-authority enforcement to have succeeded.
    if run.get("conclusion") != "success":
        return set()
    jobs = jobs_for_run(repo, run, token)
    names = shared_steps(workflow_file, authorities)
    enforcement = [s for j in jobs for s in j.get("steps") or []
                   if str(s.get("name") or "").startswith("Enforce ")
                   and "shared-stack gate" in s["name"]]
    if len(enforcement) != 1 or enforcement[0].get("conclusion") != "success":
        return set()
    return {key for key, name in names.items() if step_success(jobs, name)}

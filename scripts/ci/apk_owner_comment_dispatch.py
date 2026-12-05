"""Owner-only exact Android APK dispatch; never execute candidate code here."""
import json
import os
from pathlib import Path
import re
import subprocess

from f7_owner_comment_dispatch import (
    ACTIVE, authorized_request, candidate, gh_api, require_preflight,
)

COMMAND = re.compile(r"/inhuis-apk ([0-9a-f]{40})", re.ASCII)
WORKFLOW = "android-inhuis-testapp.yml"


def request(event, repo, api=gh_api):
    number, sha = authorized_request(event, repo, COMMAND)
    prefix = f"repos/{repo}"
    main_sha = api("GET", f"{prefix}/branches/main")["commit"]["sha"]
    pr_endpoint = f"{prefix}/pulls/{number}"
    branch = candidate(api("GET", pr_endpoint), repo=repo, number=number,
                       sha=sha, main_sha=main_sha)
    runs = api("GET", f"{prefix}/actions/runs?head_sha={sha}&event=pull_request&per_page=100")
    require_preflight(runs["workflow_runs"], sha, branch, number, main_sha)
    endpoint = f"{prefix}/actions/workflows/{WORKFLOW}"
    existing = api("GET", f"{endpoint}/runs?head_sha={sha}&per_page=100")
    for run in existing["workflow_runs"]:
        if run.get("head_sha") != sha or run.get("head_branch") != branch:
            continue
        if run.get("status") in ACTIVE:
            return "APK_OWNER_COMMAND_ALREADY_REQUESTED"
        if run.get("status") == "completed" and run.get("conclusion") == "success":
            run_id = run["id"]
            if type(run_id) is not int or run_id <= 0:
                raise ValueError("invalid_run_id")
            artifacts = api("GET", f"{prefix}/actions/runs/{run_id}/artifacts?per_page=100")
            if any(a.get("name") == f"inhuis-android-{sha}" and a.get("expired") is False
                   for a in artifacts["artifacts"]):
                return "APK_OWNER_COMMAND_ARTIFACT_AVAILABLE"
    # Never use an old workflow schema: the target must support the exact-SHA input.
    # GitHub rejects unknown workflow inputs; the Android job also checks event SHA.
    latest_main = api("GET", f"{prefix}/branches/main")["commit"]["sha"]
    if latest_main != main_sha or candidate(api("GET", pr_endpoint), repo=repo,
            number=number, sha=sha, main_sha=latest_main) != branch:
        raise ValueError("candidate_changed_before_dispatch")
    api("POST", f"{endpoint}/dispatches",
        {"ref": branch, "inputs": {"candidate_sha": sha}})
    return "APK_OWNER_COMMAND_DISPATCH_ACCEPTED"


def main():
    if os.environ.get("GITHUB_EVENT_NAME") != "issue_comment":
        raise SystemExit("APK_OWNER_COMMAND_REJECTED: wrong_event")
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        print(request(event, os.environ["GITHUB_REPOSITORY"]))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        raise SystemExit("APK_OWNER_COMMAND_REJECTED: authorization, candidate, preflight or API check failed") from None


if __name__ == "__main__":
    main()

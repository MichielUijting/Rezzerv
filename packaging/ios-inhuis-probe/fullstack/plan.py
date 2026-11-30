"""Fail-closed change-aware native iOS Draft-group planner."""
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.request import Request, urlopen

GROUPS = ("account", "shopping", "inventory", "kassa", "almost", "native")
DRIVER = "packaging/ios-inhuis-probe/fullstack/driver.js"
NATIVE = "packaging/ios-inhuis-probe/fullstack/NativeInputUITests.swift"
STAGE_GROUP = {
    **dict.fromkeys(("initial", "register", "after-onboarding", "logout",
        "login-after-logout", "dashboard", "inventory", "almost-out", "settings"), "account"),
    **dict.fromkeys(("shopping-login", "shopping", "settings-save", "more",
        "settings-reopen"), "shopping"),
    **dict.fromkeys(("fixture-logout", "fixture-login", "filled-inventory",
        "article-detail", "unpacking"), "inventory"),
    **dict.fromkeys(("kassa-logout", "kassa-login", "kassa-review"), "kassa"),
    **dict.fromkeys(("almost-logout", "almost-login", "almost-inventory",
        "almost-before", "almost-confirm", "network-offline", "network-recovered"), "almost"),
    **dict.fromkeys(("native-login", "native-ready"), "native"),
}
STAGE_RE = re.compile(r"\b(?:if|else if)\s*\(stage === '([^']+)'\)")

def changed_driver_groups(before, after):
    old, new = before.splitlines(), after.splitlines()
    scopes, scope = [], None
    for line in new:
        if line.startswith("run().catch("):
            scope = None
        match = STAGE_RE.search(line)
        if match:
            scope = STAGE_GROUP.get(match.group(1))
        scopes.append(scope)
    groups = set()
    for tag, _a, _b, c, d in difflib.SequenceMatcher(
        None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete" or c == d or any(
            "stage ===" in line or "run().catch(" in line for line in new[c:d]):
            return None
        touched = set(scopes[c:d])
        if len(touched) != 1 or None in touched:
            return None
        groups.update(touched)
    return groups or None

def classify_delta(paths, before=None, after=None):
    selected = set()
    for path in paths:
        if path == NATIVE:
            selected.add("native")
        elif path == DRIVER and before is not None and after is not None:
            group = changed_driver_groups(before, after)
            if group is None:
                return None
            selected.update(group)
        else:
            return None
    return selected or None

def api(path, token):
    endpoint = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    request = Request(endpoint + path, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "inhuis-ios-ci-planner"})
    with urlopen(request, timeout=12) as response:
        return json.load(response)

def previous_jobs(parent):
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GH_TOKEN", "")
    if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return None
    try:
        runs = api(f"/repos/{repo}/actions/runs?head_sha={parent}&per_page=30", token)["workflow_runs"]
        ours = [run for run in runs if run.get("name") == "Inhuis iOS isolated feasibility"
                and run.get("path", "").split("@")[0].endswith("/ios-inhuis-feasibility.yml")]
        if not ours:
            return None
        latest = max(ours, key=lambda run: (run.get("created_at", ""), run.get("run_attempt", 1)))
        if latest.get("status") != "completed":
            return None
        jobs = api(f"/repos/{repo}/actions/runs/{latest['id']}/jobs?per_page=100", token)["jobs"]
        return jobs if 0 < len(jobs) < 100 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None

def previous_failures(jobs):
    if jobs is None:
        return None
    seen, failed = set(), set()
    for job in jobs:
        name, conclusion = job.get("name", ""), job.get("conclusion")
        group = next((g for g in GROUPS if name.endswith(f"({g})")), None)
        if group:
            seen.add(group)
            if conclusion != "success":
                failed.add(group)
        elif conclusion not in ("success", "skipped"):
            return None
    return failed if seen else None

def git(*args):
    return subprocess.check_output(["git", *args], text=True, stderr=subprocess.DEVNULL).strip()

def plan():
    if os.environ.get("GITHUB_EVENT_NAME") != "pull_request" or os.environ.get(
        "IOS_CI_IS_DRAFT", "").lower() != "true":
        return ["full"], True, True, "final or manual: complete proof"
    try:
        head = git("rev-parse", "HEAD")
        parents = git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        if len(parents) != 1 or head != os.environ.get("IOS_CI_HEAD_SHA"):
            raise ValueError("invalid parent or head")
        parent = parents[0]
        paths = git("diff", "--name-only", parent, head).splitlines()
        before = git("show", parent + ":" + DRIVER) if DRIVER in paths else None
        after = Path(DRIVER).read_text() if DRIVER in paths else None
        selected = classify_delta(paths, before, after)
        jobs = previous_jobs(parent)
        failed = previous_failures(jobs)
        if selected is None or failed is None:
            return list(GROUPS), True, True, "unproven impact/prior result: all groups"
        selected.update(failed)
        physical_green = any("Compile unsigned physical iPhone" in j.get("name", "")
            and j.get("conclusion") == "success" for j in jobs)
        offline_green = any(j.get("name") == "simulator"
            and j.get("conclusion") == "success" for j in jobs)
        return [g for g in GROUPS if g in selected], not physical_green, not offline_green, "targeted tests plus prior failures"
    except (OSError, ValueError, subprocess.CalledProcessError):
        return list(GROUPS), True, True, "planning error: all groups"

def main():
    groups, device, simulator, reason = plan()
    if not groups or any(g not in (*GROUPS, "full") for g in groups):
        raise RuntimeError("Invalid plan")
    values = dict(groups=json.dumps(groups, separators=(",", ":")),
                  device=str(device).lower(), simulator=str(simulator).lower())
    print("INHUIS_IOS_DRAFT_PLAN", json.dumps({
        "groups": groups, "device": device, "simulator": simulator, "reason": reason}))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            for key, value in values.items():
                file.write(f"{key}={value}\n")

if __name__ == "__main__":
    main()

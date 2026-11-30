"""Fail-closed change-aware native iOS Draft-group planner."""
import difflib
import io
import zipfile
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.request import Request, urlopen
from urllib.parse import quote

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

# Only reviewed module-local sources are eligible for a targeted rerun.
# New, moved, shared or cross-cutting sources always invalidate every group.
MODULE_IMPACTS = (
    ("frontend/src/features/onboarding/", {"account"}),
    ("frontend/src/features/shopping/", {"shopping"}),
    ("frontend/src/features/kassa/", {"kassa"}),
    ("frontend/src/features/almostOut/", {"almost"}),
)
EXACT_IMPACTS = {
    "frontend/src/features/articles/MobileArticlePage.jsx": {"inventory", "almost"},
    "frontend/src/features/articles/mobileArticleDetailModel.js": {"inventory", "almost"},
    "frontend/src/features/articles/mobileArticleDetail.css": {"inventory", "almost"},
    "frontend/src/features/settings/SettingsAlmostOutPage.jsx": {"account", "shopping", "almost"},
    "frontend/src/features/settings/services/almostOutSettingsService.js": {"account", "shopping", "almost"},
    "backend/tests/p0_unpacking_fixture.py": {"inventory"},
    "backend/tests/p0_inventory_correction_fixture.py": {"inventory"},
    "backend/tests/p0_kassa_review_fixture.py": {"kassa"},
    "backend/tests/p0_almost_out_recalculation_fixture.py": {"almost"},
}
def known_module_impact(path):
    if path in EXACT_IMPACTS:
        return set(EXACT_IMPACTS[path])
    for prefix, groups in MODULE_IMPACTS:
        if path.startswith(prefix) and (path.endswith(".jsx") or path.endswith(".js") or path.endswith(".css")):
            return set(groups)
    return None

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
        elif re.fullmatch(r'packaging/ios-inhuis-probe/fullstack/test_[A-Za-z0-9_-]+[.]py', path):
            # Pure test-side additions never change the production simulator.
            continue
        else:
            impact = known_module_impact(path)
            if impact is None:
                return None
            selected.update(impact)
    return selected

def api(path, token):
    endpoint = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    request = Request(endpoint + path, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "inhuis-ios-ci-planner"})
    with urlopen(request, timeout=12) as response:
        return json.load(response)


def batch_jobs(run, jobs):
    """Read only the compact status artifact from the exact previous head/run."""
    if not any("independent groups on one runner" in j.get("name","") for j in jobs):
        return jobs
    repo,token=os.environ["GITHUB_REPOSITORY"],os.environ["GH_TOKEN"]
    records=api(f"/repos/{repo}/actions/runs/{run['id']}/artifacts?name=inhuis-ios-group-results",token)["artifacts"]
    if len(records)!=1 or records[0].get("expired") or records[0].get("size_in_bytes",0)>65536:
        return None
    endpoint=os.environ.get("GITHUB_API_URL","https://api.github.com")
    request=Request(f"{endpoint}/repos/{repo}/actions/artifacts/{records[0]['id']}/zip",
        headers={"Accept":"application/vnd.github+json","User-Agent":"inhuis-ios-ci-planner"})
    # Do not forward the GitHub credential to the artifact storage redirect.
    request.add_unredirected_header("Authorization","Bearer "+token)
    with urlopen(request,timeout=15) as response:
        payload=response.read(65537)
    if len(payload)>65536:
        return None
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if archive.namelist()!=["group-results.json"] or archive.getinfo("group-results.json").file_size>65536:
            return None
        summary=json.loads(archive.read("group-results.json"))
    if summary["head"]!=run["head_sha"] or summary["run_id"]!=str(run["id"]):
        return None
    selected,carried,results=summary["selected"],summary["carried"],summary["results"]
    if not isinstance(selected,list) or not isinstance(carried,list) or set(selected)&set(carried):
        return None
    if set(selected)|set(carried)!=set(GROUPS) or set(results)!=set(selected):
        return None
    batch=[j for j in jobs if "independent groups on one runner" in j.get("name","")]
    if len(batch)!=1 or batch[0].get("conclusion") not in ("success","failure"):
        return None
    if any(type(results[g].get("exit_code")) is not int for g in selected):
        return None
    has_failed=any(results[g]["exit_code"]!=0 for g in selected)
    if has_failed!=(batch[0]["conclusion"]=="failure"):
        return None
    others=[dict(j) for j in jobs if j not in batch]
    # Packaging jobs may only be skipped by a successful, proven Draft plan.
    for j in others:
        if j.get("conclusion")=="skipped" and (j.get("name")=="simulator" or "Compile unsigned physical iPhone" in j.get("name","")):
            j["conclusion"]="success"
    # The previous schema carried a group name but no originating green-run
    # attestation. It is NOT proof of success on the current source lineage.
    # A direct green group can be carried; a name-only carry must run again.
    return others+[{"name":"independent group ("+g+")",
        "conclusion":"success" if g in selected and results[g]["exit_code"]==0 else "failure"} for g in GROUPS]

def previous_jobs(head):
    """Use the newest completed ancestor with real group evidence.

    A cancelled intermediate Draft run is not a proof source, but it also
    must not force all six groups to run when a usable earlier run exists.
    """
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GH_TOKEN", "")
    branch = os.environ.get("GITHUB_HEAD_REF", "")
    if (not token or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", branch)
            or ".." in branch or branch.startswith("/") or branch.endswith("/")):
        return None
    try:
        runs = api(f"/repos/{repo}/actions/workflows/ios-inhuis-feasibility.yml/runs"
                   f"?branch={quote(branch, safe='')}&status=completed&per_page=70",
                   token)["workflow_runs"]
        ours = sorted((run for run in runs
            if run.get("name") == "Inhuis iOS isolated feasibility"
            and run.get("path", "").split("@")[0].endswith("/ios-inhuis-feasibility.yml")
            and run.get("status") == "completed"
            and re.fullmatch(r"[0-9a-f]{40}", str(run.get("head_sha", "")))
            and run["head_sha"] != head),
            key=lambda run: (run.get("created_at", ""), run.get("run_attempt", 1)),
            reverse=True)
        for run in ours:
            try:
                git("merge-base", "--is-ancestor", run["head_sha"], head)
            except subprocess.CalledProcessError:
                continue
            jobs = api(f"/repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100",
                       token)["jobs"]
            if not 0 < len(jobs) < 100:
                continue
            parsed = batch_jobs(run, jobs)
            if previous_failures(parsed) is not None:
                return parsed, run["head_sha"]
        return None
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile,
            subprocess.CalledProcessError):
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
    return failed | (set(GROUPS)-seen) if seen else None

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
        evidence = previous_jobs(head)
        if evidence is None:
            return list(GROUPS), True, True, "no completed ancestor with valid group proof"
        jobs, anchor = evidence
        paths = git("diff", "--name-only", anchor, head).splitlines()
        before = git("show", anchor + ":" + DRIVER) if DRIVER in paths else None
        after = Path(DRIVER).read_text() if DRIVER in paths else None
        selected = classify_delta(paths, before, after)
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
    if any(g not in (*GROUPS, "full") for g in groups):
        raise RuntimeError("Invalid plan")
    if not groups and reason != "targeted tests plus prior failures":
        raise RuntimeError("Unproven empty Draft selection")
    carried = [g for g in GROUPS if g not in groups] if groups != ["full"] else []
    values = dict(groups=json.dumps(groups, separators=(",", ":")),
                  carried=json.dumps(carried, separators=(",", ":")),
                  device=str(device).lower(), simulator=str(simulator).lower())
    print("INHUIS_IOS_DRAFT_PLAN", json.dumps({
        "groups": groups, "device": device, "simulator": simulator, "reason": reason}))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            for key, value in values.items():
                file.write(f"{key}={value}\n")

if __name__ == "__main__":
    main()

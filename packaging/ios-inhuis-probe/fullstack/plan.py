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
RUNNER = "packaging/ios-inhuis-probe/fullstack/run.sh"
# Changes to these files must pass the cheap preflight but do not alter a
# functional group's existing runtime inputs or its persisted data.
ORCHESTRATION_ONLY = frozenset({
    ".github/workflows/ios-inhuis-feasibility.yml",
    "packaging/ios-inhuis-probe/fullstack/plan.py",
    "packaging/ios-inhuis-probe/fullstack/aggregate.py",
    "quality/ci/long_running_test_contracts.json",
    "quality/ci/validate_long_running_test_contracts.py",
    "AGENTS.md", "docs/project/CHATGPT-CODEX-WORKRULES.md",
    "scripts/ci/draft_workflow_router.py",
    "quality/ci/draft_ci_workflow_inventory.json",
    # Browser-only regression spec is not imported by the native test runtime.
    "frontend/tests/e2e/store-import-progress.frontend-regression.spec.js",
})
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

def same_functional_runner(before, after):
    """Only proof packaging after the group's closing subshell may change."""
    marker = "\n)\n# Independent group failures"
    if not before or not after or marker not in before or marker not in after:
        return False
    return before.split(marker, 1)[0] == after.split(marker, 1)[0]


def native_resolution_only(before, after):
    """Recognize only insertion/removal of the reviewed native-only retry block.

    The common runner, every other group, and the actual XCTest command
    must remain byte-identical. An arbitrary native shell edit is not exempt.
    """
    if not before or not after:
        return False
    start = '# Resolve pinned Swift packages before running any native UI actions. A\n'
    end = 'done\nxcodebuild test -project'
    def normalize(source):
        if start not in source:
            return source
        if source.count(start) != 1:
            return None
        left, right = source.split(start, 1)
        if end not in right or not left.endswith('ruby "$probe/fullstack/generate-xcuitest.rb"\n'):
            return None
        block, tail = right.split(end, 1)
        expected = r"""# transient release-asset HTTP 618 must not force a repeat of the UI test.
# Never retry XCTest itself or suppress a dependency/checksum failure.
for resolve_attempt in 1 2 3; do
    if xcodebuild -resolvePackageDependencies -project "$probe/ios/App/App.xcodeproj" \
        -scheme InhuisNativeUITests -derivedDataPath "$shared/native" \
        > "$IOS_CI_EVIDENCE/native-package-resolution.txt" 2>&1; then
        cat "$IOS_CI_EVIDENCE/native-package-resolution.txt"
        break
    else
        resolve_rc=$?
    fi
    cat "$IOS_CI_EVIDENCE/native-package-resolution.txt"
    if [[ "$resolve_attempt" == 3 ]] || ! grep -Eq 'badResponseStatusCode\(618\)' "$IOS_CI_EVIDENCE/native-package-resolution.txt"; then
        exit "$resolve_rc"
    fi
    echo "INHUIS_IOS_NATIVE_PACKAGE_HTTP_618_RETRY attempt=$resolve_attempt"
    sleep "$((resolve_attempt * 10))"
"""
        # Exact reviewed block, not a generic shell-pattern allowlist.
        return left + 'xcodebuild test -project' + tail if block == expected else None
    a, b = normalize(before), normalize(after)
    return a is not None and b is not None and a == b and before != after


def classify_delta(paths, before=None, after=None, before_runner=None, after_runner=None):
    selected = set()
    for path in paths:
        if path == NATIVE:
            selected.add("native")
        elif path == DRIVER and before is not None and after is not None:
            group = changed_driver_groups(before, after)
            if group is None:
                return None
            selected.update(group)
        elif path == RUNNER and native_resolution_only(before_runner, after_runner):
            selected.add("native")
        elif path == RUNNER and same_functional_runner(before_runner, after_runner):
            # The shared setup, group code, and isolation are byte-identical.
            continue
        elif path in ORCHESTRATION_ONLY:
            continue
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


def verified_shard_origin(run_id, head, attempt, origin, slot, conclusion, jobs, records, token):
    """Prove that a retained artifact belongs to the latest actual execution.

    GitHub copies successful jobs into later attempts with new job IDs, but
    preserves the original execution timestamps. Never trust a claimed older
    attempt without matching the original and latest job and artifact metadata.
    """
    if type(origin) is not int or not 1 <= origin <= attempt:
        return False
    name = f"iPhone functional shard ({slot})"
    latest = [j for j in jobs if j.get("name") == name]
    artifacts = [a for a in records if a.get("name") == f"inhuis-ios-group-results-{slot}"]
    if len(latest) != 1 or len(artifacts) != 1:
        return False
    job, artifact = latest[0], artifacts[0]
    repo = os.environ["GITHUB_REPOSITORY"]
    historical = api(f"/repos/{repo}/actions/runs/{run_id}/attempts/{origin}/jobs?per_page=100", token)
    original = [j for j in historical["jobs"] if j.get("name") == name]
    if historical.get("total_count", len(historical["jobs"])) >= 100 or len(original) != 1:
        return False
    old = original[0]
    for item in (job, old):
        if (str(item.get("run_id")) != str(run_id) or item.get("head_sha") != head
                or item.get("conclusion") != conclusion or item.get("status") != "completed"
                or not item.get("started_at") or not item.get("completed_at")):
            return False
    if old.get("run_attempt") != origin or job.get("run_attempt") != attempt:
        return False
    if any(old[k] != job[k] for k in ("started_at", "completed_at")):
        return False
    source = artifact.get("workflow_run") or {}
    created = artifact.get("created_at")
    return (not artifact.get("expired") and str(source.get("id")) == str(run_id)
            and source.get("head_sha") == head and isinstance(created, str)
            and old["started_at"] <= created <= old["completed_at"])


def partial_shard_jobs(run, jobs):
    """Recover only actual successful group results from completed shard artifacts.

    Missing or cancelled shards remain failed/unproven. This is Draft planning
    evidence only; the final aggregate gate still requires every group.
    """
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]
    attempt = int(run.get("run_attempt", 1))
    records = api(f"/repos/{repo}/actions/runs/{run['id']}/artifacts?per_page=100", token)["artifacts"]
    passed, seen, failed = {}, set(), set()
    uncertain = False
    for slot in range(1, 4):
        matching = [j for j in jobs if j.get("name") == f"iPhone functional shard ({slot})"]
        if not matching:
            continue
        if len(matching) != 1:
            return None
        job = matching[0]
        if job.get("conclusion") not in ("success", "failure"):
            # Only a job with no execution steps AND no assigned runner
            # can be treated as not having tested the software at all.
            if not (job.get("conclusion") in ("cancelled", "timed_out", "startup_failure", "skipped")
                    and not job.get("steps") and not job.get("runner_id")
                    and not job.get("runner_name")):
                uncertain = True
            continue
        artifacts = [a for a in records if a.get("name") == f"inhuis-ios-group-results-{slot}"]
        if len(artifacts) != 1 or artifacts[0].get("expired") or not 0 < artifacts[0].get("size_in_bytes", 0) <= 65536:
            uncertain = True
            continue
        endpoint = os.environ.get("GITHUB_API_URL", "https://api.github.com")
        request = Request(f"{endpoint}/repos/{repo}/actions/artifacts/{artifacts[0]['id']}/zip",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "inhuis-ios-ci-planner"})
        request.add_unredirected_header("Authorization", "Bearer " + token)
        with urlopen(request, timeout=15) as response:
            payload = response.read(65537)
        if len(payload) > 65536:
            return None
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if archive.namelist() != ["group-results.json"] or archive.getinfo("group-results.json").file_size > 65536:
                return None
            data = json.loads(archive.read("group-results.json"))
        if (data.get("head") != run["head_sha"] or data.get("run_id") != str(run["id"])
                or type(data.get("run_attempt")) is not int or not 1 <= data["run_attempt"] <= attempt
                or data.get("slot") != slot
                or data.get("carried") != []):
            return None
        origin = data["run_attempt"]
        if origin != attempt and not verified_shard_origin(
                run["id"], run["head_sha"], attempt, origin, slot,
                job["conclusion"], jobs, records, token):
            return None
        selected, results = data.get("selected"), data.get("results")
        if (not isinstance(selected, list) or not selected or len(selected) != len(set(selected))
                or not set(selected) <= set(GROUPS) or seen & set(selected)
                or not isinstance(results, dict) or set(results) != set(selected)):
            return None
        if any(not isinstance(results[g], dict) or results[g].get("group") != g
               or type(results[g].get("exit_code")) is not int or results[g]["exit_code"] < 0 for g in selected):
            return None
        if any(results[g]["exit_code"] != 0 for g in selected) != (matching[0]["conclusion"] == "failure"):
            return None
        seen.update(selected)
        for g in selected:
            if results[g]["exit_code"] == 0:
                passed[g] = {"head": run["head_sha"], "run_id": str(run["id"]), "run_attempt": origin}
            else:
                failed.add(g)
    # Require successful common preflight, real backend and compiled app.
    required = ("Cheap source, syntax and contract checks",
                "Linux real backend repeated startup and API contract",
                "Source-fingerprinted unsigned HTTPS simulator app")
    if any(not any(j.get("name") == name and j.get("conclusion") == "success" for j in jobs) for name in required):
        return None
    # Separate simulator/device failures remain unproven, not green.
    others = [j for j in jobs if j.get("conclusion") == "success" and
              (j.get("name") == "simulator" or "Compile unsigned physical iPhone" in j.get("name", ""))]
    return others + [{"name": f"independent group ({g})",
                      "conclusion": "success" if g in passed else "failure",
                      "proof": passed.get(g),
                      "evidence_state": ("green" if g in passed else
                          "failed" if g in failed else "unknown" if uncertain else "not_executed")}
                     for g in GROUPS]


def batch_jobs(run, jobs):
    """Accept legacy one-runner proof or a validated three-shard aggregation.

    A carried name by itself is never green. New carried proof references must
    identify a previously executed successful group on an unchanged lineage.
    """
    old = [j for j in jobs if "independent groups on one runner" in j.get("name", "")]
    shards = [j for j in jobs if "iPhone functional shard (" in j.get("name", "")]
    aggregation = [j for j in jobs if j.get("name") == "Aggregate exact iPhone group evidence"]
    if not old and not shards and not aggregation:
        return jobs
    if len(old) > 1 or len(shards) > 3 or (old and shards):
        return None
    # An interrupted shard cannot have complete aggregate proof. Recover only
    # independently verified successful shards from this same attempt instead.
    if shards and not old and any(j.get("conclusion") in ("cancelled", "timed_out", "skipped", "startup_failure") for j in shards):
        return partial_shard_jobs(run, jobs)
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]
    records = api(f"/repos/{repo}/actions/runs/{run['id']}/artifacts?name=inhuis-ios-group-results", token)["artifacts"]
    if len(records) != 1 or records[0].get("expired") or not 0 < records[0].get("size_in_bytes", 0) <= 65536:
        return partial_shard_jobs(run, jobs) if shards and not old else None
    endpoint = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    request = Request(f"{endpoint}/repos/{repo}/actions/artifacts/{records[0]['id']}/zip",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "inhuis-ios-ci-planner"})
    request.add_unredirected_header("Authorization", "Bearer " + token)
    with urlopen(request, timeout=15) as response:
        payload = response.read(65537)
    if len(payload) > 65536:
        return None
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if archive.namelist() != ["group-results.json"] or archive.getinfo("group-results.json").file_size > 65536:
            return None
        summary = json.loads(archive.read("group-results.json"))
    if summary["head"] != run["head_sha"] or summary["run_id"] != str(run["id"]):
        return None
    selected, carried, results = summary["selected"], summary["carried"], summary["results"]
    if (not isinstance(selected, list) or not isinstance(carried, list)
            or len(selected) != len(set(selected)) or len(carried) != len(set(carried))
            or set(selected) & set(carried) or set(selected) | set(carried) != set(GROUPS)
            or set(results) != set(selected)):
        return None
    if any(type(results[g].get("exit_code")) is not int for g in selected):
        return None
    has_failed = any(results[g]["exit_code"] != 0 for g in selected)
    if old:
        if len(old) != 1 or old[0].get("conclusion") not in ("success", "failure"):
            return None
        if has_failed != (old[0]["conclusion"] == "failure"):
            return None
    if shards or aggregation:
        if len(aggregation) != 1 or aggregation[0].get("conclusion") not in ("success", "failure"):
            return None
        if any(j.get("conclusion") not in ("success", "failure") for j in shards):
            return None
        if has_failed and not any(j.get("conclusion") == "failure" for j in shards):
            return None
        if not has_failed and any(j.get("conclusion") != "success" for j in shards):
            return None
        if has_failed != (aggregation[0]["conclusion"] == "failure"):
            return None
        if summary.get("run_attempt") != int(run.get("run_attempt", 1)):
            return None
    provenance = summary.get("provenance", {})
    if not isinstance(provenance, dict):
        return None
    others = [dict(j) for j in jobs if j not in old and j not in shards and j not in aggregation]
    for j in others:
        if j.get("conclusion") == "skipped" and (j.get("name") == "simulator" or "Compile unsigned physical iPhone" in j.get("name", "")):
            j["conclusion"] = "success"
    groups = []
    for group in GROUPS:
        passed = group in selected and results[group]["exit_code"] == 0
        origin = None
        if passed:
            origin = {"head": run["head_sha"], "run_id": str(run["id"]),
                      "run_attempt": int(run.get("run_attempt", 1))}
        elif group in carried:
            proof = provenance.get(group)
            if (isinstance(proof, dict) and re.fullmatch(r"[a-f0-9]{40}", str(proof.get("head", "")))
                    and str(proof.get("run_id", "")).isdigit()
                    and type(proof.get("run_attempt")) is int and proof["run_attempt"] >= 1):
                try:
                    git("merge-base", "--is-ancestor", proof["head"], run["head_sha"])
                    paths = git("diff", "--name-only", proof["head"], run["head_sha"]).splitlines()
                    before = git("show", proof["head"] + ":" + DRIVER) if DRIVER in paths else None
                    after = git("show", run["head_sha"] + ":" + DRIVER) if DRIVER in paths else None
                    before_runner = git("show", proof["head"] + ":" + RUNNER) if RUNNER in paths else None
                    after_runner = git("show", run["head_sha"] + ":" + RUNNER) if RUNNER in paths else None
                    impact = classify_delta(paths, before, after, before_runner, after_runner)
                    if impact is not None and group not in impact:
                        passed, origin = True, proof
                except (OSError, ValueError, subprocess.CalledProcessError):
                    pass
        groups.append({"name": f"independent group ({group})",
                       "conclusion": "success" if passed else "failure", "proof": origin})
    return others + groups

def proof_impact(origin, head):
    paths = git("diff", "--name-only", origin, head).splitlines()
    before = git("show", origin + ":" + DRIVER) if DRIVER in paths else None
    after = git("show", head + ":" + DRIVER) if DRIVER in paths else None
    before_runner = git("show", origin + ":" + RUNNER) if RUNNER in paths else None
    after_runner = git("show", head + ":" + RUNNER) if RUNNER in paths else None
    return classify_delta(paths, before, after, before_runner, after_runner)


def cumulative_evidence(runs, head, load):
    """Newest actual observation wins; never resurrect a failed/unknown test.

    A missing unstarted job is not an observation. Verify original group
    artifacts, not carried summaries, against their own head/run/attempt.
    """
    resolved, blocked, auxiliary = {}, set(), {}
    for run in runs:
        try:
            git("merge-base", "--is-ancestor", run["head_sha"], head)
        except subprocess.CalledProcessError:
            continue
        impact = proof_impact(run["head_sha"], head)
        if impact is None:
            # Unknown or shared change: no older evidence is safe.
            break
        parsed = load(run)
        if parsed is None:
            # Unverifiable newer execution must not be hidden by old green.
            break
        for job in parsed:
            name = job.get("name", "")
            group = next((g for g in GROUPS if name == f"independent group ({g})"), None)
            if group is None:
                # The physical compile does not include the native XCTest
                # source or native-only package-resolution runner block.
                # Other impacts remain conservative.
                physical_only = ("Compile unsigned physical iPhone" in name
                                 and impact == {"native"})
                if job.get("conclusion") == "success" and (not impact or physical_only):
                    auxiliary.setdefault(name, job)
                continue
            if group in resolved or group in blocked:
                continue
            state = job.get("evidence_state")
            if group in impact:
                blocked.add(group)
            elif state == "green" and job.get("proof"):
                resolved[group] = job
            elif state != "not_executed":
                blocked.add(group)
        if len(set(resolved) | blocked) == len(GROUPS):
            break
    if not resolved:
        return None
    # Return current head: compatibility was checked individually at origin.
    # Do not advertise skipped/unknown groups as successful.
    return list(auxiliary.values()) + [
        resolved.get(g, {"name": f"independent group ({g})", "conclusion": "failure"})
        for g in GROUPS], head


def previous_jobs(head):
    """Collect independently attested green groups across completed runs."""
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GH_TOKEN", "")
    branch = os.environ.get("GITHUB_HEAD_REF") or os.environ.get("IOS_CI_BRANCH", "")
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
            and str(run.get("id")) != os.environ.get("GITHUB_RUN_ID")),
            key=lambda run: (run.get("created_at", ""), run.get("run_attempt", 1)),
            reverse=True)
        def load(run):
            attempt = int(run.get("run_attempt", 1))
            jobs = api(f"/repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100",
                       token)["jobs"]
            if not 0 < len(jobs) < 100:
                return None
            if any(j.get("name", "").startswith("iPhone functional shard (") for j in jobs):
                return partial_shard_jobs(run, jobs)
            # A carry-only workflow has no fresh group observations. It
            # may not manufacture evidence; continue to original runs.
            if any(j.get("name") == "Cheap source, syntax and contract checks"
                   and j.get("conclusion") == "success" for j in jobs):
                if all(j.get("conclusion") in ("success", "skipped") for j in jobs):
                    return [{"name": f"independent group ({g})", "conclusion": "failure",
                             "evidence_state": "not_executed"} for g in GROUPS]
            return None
        return cumulative_evidence(ours, head, load)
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

def shard_matrix(groups):
    """At most three non-empty macOS runners, with two fixes run concurrently."""
    chosen = set(groups)
    if not chosen <= set(GROUPS) or len(chosen) != len(groups):
        raise ValueError("Invalid group selection")
    if len(groups) <= 3:
        allocations = [[g] for g in groups]
    else:
        allocations = [[g for g in slot if g in chosen]
                       for slot in (("account", "almost"), ("shopping", "native"),
                                    ("inventory", "kassa"))]
    return {"include": [{"slot": i + 1, "groups": row}
                        for i, row in enumerate(allocations) if row]}


def verified_draft():
    if os.environ.get("IOS_CI_IS_DRAFT", "").lower() != "true":
        return False
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        return True
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        return False
    number = os.environ.get("IOS_CI_ROUTER_PR", "")
    if not number.isdigit():
        return False
    try:
        repo = os.environ["GITHUB_REPOSITORY"]
        pr = api(f"/repos/{repo}/pulls/{number}", os.environ["GH_TOKEN"])
        head = pr["head"]
        return (pr["state"] == "open" and pr["draft"] is True
                and head["sha"] == os.environ["IOS_CI_HEAD_SHA"]
                and head["ref"] == os.environ["IOS_CI_BRANCH"]
                and head["repo"]["full_name"] == repo)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def plan():
    if not verified_draft():
        return list(GROUPS), True, True, "final or manual: exact-candidate complete proof", {}
    fallback = (list(GROUPS), True, True, "no completed ancestor with valid group proof", {})
    try:
        head = git("rev-parse", "HEAD")
        parents = git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        if len(parents) != 1 or head != os.environ.get("IOS_CI_HEAD_SHA"):
            raise ValueError("invalid parent or head")
        evidence = previous_jobs(head)
        if evidence is None:
            return fallback
        jobs, anchor = evidence
        paths = git("diff", "--name-only", anchor, head).splitlines()
        before = git("show", anchor + ":" + DRIVER) if DRIVER in paths else None
        after = Path(DRIVER).read_text() if DRIVER in paths else None
        before_runner = git("show", anchor + ":" + RUNNER) if RUNNER in paths else None
        after_runner = Path(RUNNER).read_text() if RUNNER in paths else None
        selected = classify_delta(paths, before, after, before_runner, after_runner)
        failed = previous_failures(jobs)
        if selected is None or failed is None:
            return list(GROUPS), True, True, "unproven impact/prior result: all groups", {}
        selected.update(failed)
        origins = {g: j["proof"] for g in GROUPS for j in jobs
                   if j.get("name") == f"independent group ({g})"
                   and j.get("conclusion") == "success" and j.get("proof")}
        # Never skip a group without explicit source-run attestation.
        selected.update(set(GROUPS) - set(origins))
        physical_green = any("Compile unsigned physical iPhone" in j.get("name", "")
            and j.get("conclusion") == "success" for j in jobs)
        offline_green = any(j.get("name") == "simulator"
            and j.get("conclusion") == "success" for j in jobs)
        groups = [g for g in GROUPS if g in selected]
        proof = {g: origins[g] for g in GROUPS if g not in selected}
        return groups, not physical_green, not offline_green, "targeted tests plus prior failures", proof
    except (OSError, ValueError, subprocess.CalledProcessError):
        return list(GROUPS), True, True, "planning error: all groups", {}


def main():
    groups, device, simulator, reason, proof = plan()
    if any(g not in GROUPS for g in groups):
        raise RuntimeError("Invalid plan")
    if not groups and reason != "targeted tests plus prior failures":
        raise RuntimeError("Unproven empty Draft selection")
    carried = [g for g in GROUPS if g not in groups]
    if set(carried) != set(proof):
        raise RuntimeError("Carried groups require exact provenance")
    matrix = shard_matrix(groups)
    if [g for row in matrix["include"] for g in row["groups"]] != (
            [g for row in (("account", "almost"), ("shopping", "native"), ("inventory", "kassa"))
             for g in row if g in groups] if len(groups) > 3 else list(groups)):
        raise RuntimeError("Incomplete matrix")
    values = dict(groups=json.dumps(groups, separators=(",", ":")),
                  carried=json.dumps(carried, separators=(",", ":")),
                  carry_proofs=json.dumps(proof, separators=(",", ":")),
                  matrix=json.dumps(matrix, separators=(",", ":")),
                  device=str(device).lower(), simulator=str(simulator).lower())
    print("INHUIS_IOS_DRAFT_PLAN", json.dumps({
        "groups": groups, "carried": carried, "matrix": matrix,
        "device": device, "simulator": simulator, "reason": reason}))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            for key, value in values.items():
                file.write(f"{key}={value}\n")

if __name__ == "__main__":
    main()

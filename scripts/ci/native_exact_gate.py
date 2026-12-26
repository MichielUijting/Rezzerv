#!/usr/bin/env python3
"""Native authority gate: authenticated GitHub evidence, not PR-body assertions.

Both native workflows serialize runs on authority/branch/head. The initial job
chooses an action; the terminal job independently re-reads the decision, GitHub
job results, immutable artifacts and current PR identity. Complete original
coverage is required: retained jobs and, for v3 atomic iOS groups, independently
verified original jobs from multiple runs on the same exact candidate.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.parse
import urllib.request
import zipfile

from exact_candidate_reuse import (Action, Candidate, Run, decide, accepts_final_proof,
                                   verified_retained_artifact, ci_proof_only_delta, merged_source_delta, Decision)

ANDROID = ".github/workflows/android-inhuis-testapp.yml"
IOS = ".github/workflows/ios-inhuis-feasibility.yml"
GROUPS = frozenset(("account", "shopping", "inventory", "kassa", "almost", "native"))
REQUIRED = {
    ANDROID: frozenset(("checkout", "protocol", "bridge", "dependency-audit",
                       "https", "version", "signed-apk", "checksum")),
    IOS: GROUPS | {"preflight", "backend", "native-app", "simulator", "device", "aggregate"},
}
PLAN = "Decide exact native evidence reuse"
FINAL = "Independently verify exact native authority"
IOS_DEPENDENCIES_JOB = "Prepare verified macOS backend dependency wheels"
IOS_DEPENDENCIES_STEP = "Prepare and smoke-test the complete backend wheelhouse"
IOS_POSTGRES_STEP = "Prepare and smoke-test pinned PostgreSQL 17 runtime"
IOS_MACOS_STARTUP_STEP = "Prove real backend startup on selected macOS pool before functional runners"
MAX_COMPACT = 1024 * 1024
MAX_APK = 64 * 1024 * 1024
HEX = re.compile(r"[0-9a-f]{64}")


class EvidenceError(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise EvidenceError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ArtifactRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(urllib.parse.urlparse(newurl).scheme == "https", "unsafe artifact redirect")
        target = super().redirect_request(req, fp, code, msg, headers, newurl)
        if urllib.parse.urlparse(newurl).hostname != "api.github.com":
            target.remove_header("Authorization")
        return target


class GitHub:
    def __init__(self, repo, token):
        require(bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)) and token,
                "invalid repository or unavailable API token")
        self.repo, self.token = repo, token
        self.opener = urllib.request.build_opener(ArtifactRedirect())

    def request(self, path, limit=MAX_COMPACT*8):
        url = f"https://api.github.com/repos/{self.repo}/{path.lstrip('/')}"
        req = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json", "Authorization": "Bearer " + self.token,
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "inhuis-native-exact-gate"})
        with self.opener.open(req, timeout=30) as response:
            data = response.read(limit+1)
        require(len(data) <= limit, "oversized API response or artifact")
        return data

    def get(self, path):
        return json.loads(self.request(path))

    def collection(self, path, key):
        rows = []
        sep = "&" if "?" in path else "?"
        for page in range(1, 21):
            data = self.get(f"{path}{sep}per_page=100&page={page}")
            chunk = data[key]
            require(isinstance(chunk, list), "invalid API collection")
            rows += chunk
            if len(chunk) < 100:
                require(len(rows) >= data.get("total_count", len(rows)), "incomplete API collection")
                return rows
        raise EvidenceError("API pagination limit exceeded")

    def run(self, run_id, attempt=None):
        suffix = f"/attempts/{attempt}" if attempt else ""
        return self.get(f"actions/runs/{run_id}{suffix}")

    def jobs(self, run_id, attempt):
        return self.collection(f"actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")

    def artifacts(self, run_id):
        return self.collection(f"actions/runs/{run_id}/artifacts", "artifacts")

    def zip(self, artifact, limit):
        data = self.request(f"actions/artifacts/{int(artifact['id'])}/zip", limit)
        require(sha(data) == artifact_digest(artifact), "artifact ZIP digest mismatch")
        try:
            return zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise EvidenceError("invalid artifact ZIP") from exc


def artifact_digest(a):
    digest = a.get("digest", "")
    require(isinstance(digest, str) and digest.startswith("sha256:")
            and HEX.fullmatch(digest[7:]), "missing official artifact digest")
    return digest[7:]


def artifact_for(api, run_id, name):
    rows = [a for a in api.artifacts(run_id) if a.get("name") == name and not a.get("expired")]
    if not rows:
        return None
    require(len(rows) == 1, "ambiguous artifact name")
    a = rows[0]
    require((a.get("workflow_run") or {}).get("id", run_id) == run_id,
            "artifact belongs to a different run")
    artifact_digest(a)
    return a


def json_artifact(api, run_id, name, filename):
    artifact = artifact_for(api, run_id, name)
    if artifact is None:
        return None, None
    with api.zip(artifact, MAX_COMPACT) as archive:
        require(archive.namelist() == [filename], "unexpected compact artifact members")
        require(archive.getinfo(filename).file_size <= MAX_COMPACT, "oversized proof member")
        data = json.loads(archive.read(filename))
    require(isinstance(data, dict), "invalid compact proof")
    return data, artifact


def context_name(attempt):
    return f"inhuis-native-context-attempt-{attempt}"


def proof_name(attempt):
    return f"inhuis-native-proof-attempt-{attempt}"


def exact_run(run, c, run_id, attempt):
    return (run.get("id") == run_id and run.get("run_attempt") == attempt
            and run.get("head_sha") == c.head_sha and run.get("head_branch") == c.branch
            and run.get("path") == c.workflow
            and (run.get("head_repository") or {}).get("full_name") == c.repository
            and (run.get("repository") or {}).get("full_name") == c.repository
            and run.get("event") in {"pull_request", "workflow_dispatch"})


def find_job(jobs, name):
    found = [j for j in jobs if j.get("name") == name]
    require(len(found) <= 1, "ambiguous job in attempt: " + name)
    return found[0] if found else {}


def green_job(jobs, name, steps=()):
    job = find_job(jobs, name)
    require(job.get("status") == "completed" and job.get("conclusion") == "success",
            "required job not green: " + name)
    for step in steps:
        found = [s for s in job.get("steps", []) if s.get("name") == step]
        require(len(found) == 1 and found[0].get("conclusion") == "success",
                "required step not green: " + step)


ANDROID_STEPS = (
    "Prove exact Android checkout identity",
    "Test native protocol and proven Jumbo/Lidl browser functions",
    "Verify Inhuis Jumbo and Lidl bridge and context contracts",
    "Install locked dependencies and audit",
    "Build Inhuis Android project",
    "Enforce Android HTTPS-only network policy",
    "Set exact Inhuis Android version from canonical package",
    "Assemble debug-signed test APK",
    "Verify native APK and checksum",
)


def verify_apk(api, artifact):
    with api.zip(artifact, MAX_APK) as archive:
        require(len(archive.namelist()) == 2, "unexpected APK artifact members")
        names = {Path(n).name:n for n in archive.namelist()}
        require(set(names) == {"app-debug.apk", "app-debug.apk.sha256"}, "missing APK or sidecar")
        require(all(archive.getinfo(n).file_size <= MAX_APK for n in names.values()), "oversized APK")
        apk = archive.read(names["app-debug.apk"])
        require(archive.getinfo(names["app-debug.apk.sha256"]).file_size <= 1024, "oversized checksum sidecar")
        sidecar = archive.read(names["app-debug.apk.sha256"]).decode("ascii").split()
        require(bool(sidecar) and sidecar[0] == sha(apk), "APK checksum mismatch")
        with zipfile.ZipFile(io.BytesIO(apk)) as inner:
            require({"AndroidManifest.xml", "classes.dex"} <= set(inner.namelist()), "invalid APK structure")


AGGREGATE_NAME = "inhuis-ios-group-results"
AGGREGATE_JOB = "Aggregate exact iPhone group evidence"
AGGREGATE_STEP = "Validate every runner and all original green attestations"


def ios_aggregate_artifact(api, c, run_id, attempt, jobs=None):
    """Select the unique authentic aggregate of the actual retained/executed job.

    A retry of an aggregate can leave multiple same-named compact artifacts.
    They are not interchangeable. Verify every candidate's attempt identity,
    original successful job and creation window; reject duplicate attempts.
    Select the newest authenticated attempt only, and if retained, prove the
    current job is a copy of that exact execution. Never use name/id order.
    """
    artifacts = [a for a in api.artifacts(run_id)
                 if a.get("name") == AGGREGATE_NAME and not a.get("expired")]
    if not artifacts:
        return None, None
    current = jobs if jobs is not None else api.jobs(run_id, attempt)
    green_job(current, AGGREGATE_JOB, (AGGREGATE_STEP,))
    sources, seen = {}, set()
    historical = {attempt: current}
    for artifact in artifacts:
        artifact_digest(artifact)
        with api.zip(artifact, MAX_COMPACT) as archive:
            require(archive.namelist() == ["group-results.json"],
                    "unexpected iOS aggregate members")
            require(archive.getinfo("group-results.json").file_size <= MAX_COMPACT,
                    "oversized iOS aggregate")
            summary = json.loads(archive.read("group-results.json"))
        require(isinstance(summary, dict) and summary.get("schema_version") in (2, 3)
                and summary.get("head") == c.head_sha
                and str(summary.get("run_id")) == str(run_id),
                "iOS aggregate belongs to a different candidate")
        origin = summary.get("run_attempt")
        require(type(origin) is int and 1 <= origin <= attempt,
                "invalid iOS aggregate attempt")
        require(origin not in seen, "ambiguous iOS aggregate for the same attempt")
        seen.add(origin)
        if origin not in historical:
            run = api.run(run_id, origin)
            require(exact_run(run, c, run_id, origin) and run.get("status") == "completed",
                    "original iOS aggregate run is not exact")
            historical[origin] = api.jobs(run_id, origin)
        original = historical[origin]
        conclusion = find_job(original, AGGREGATE_JOB).get("conclusion")
        require(conclusion in {"success", "failure"} and verified_retained_artifact(
            run_id, c.head_sha, origin, origin, AGGREGATE_JOB,
            conclusion, original, original, artifact),
            "unverified original iOS aggregate job or artifact")
        if conclusion == "failure":
            # Authentic historical failure is diagnostic, not reusable proof.
            # A later authenticated successful aggregate can supersede it.
            require(origin < attempt, "current iOS aggregate is not green")
            continue
        green_job(original, AGGREGATE_JOB, (AGGREGATE_STEP,))
        sources[origin] = (summary, artifact)
    require(bool(sources), "no successful original iOS aggregate")
    origin = max(sources)
    summary, artifact = sources[origin]
    require(verified_retained_artifact(
        run_id, c.head_sha, attempt, origin, AGGREGATE_JOB,
        "success", current, historical[origin], artifact),
        "current iOS aggregate job does not match selected original")
    return summary, artifact


IOS_GROUP_ORDER = ("account", "shopping", "inventory", "kassa", "almost", "native")


def ios_proof_slots(summary):
    # Historical v2 receipts retain their original three-shard contract.
    # A v3 receipt always has six separately verified jobs, not just six strings.
    version = summary.get("schema_version")
    require(version in (2, 3), "unknown iOS proof schema")
    return range(1, 4 if version == 2 else 7)


IOS_GROUP_STEP = "Run selected independent groups with one shared CI setup"
IOS_GROUP_UPLOAD = "Preserve compact independent group status for Draft planning"
COMPOSITE_PREFIX = "exact-ios-source/"


def ios_common_jobs(jobs, *, require_macos_dependencies=False):
    green_job(jobs, "Cheap source, syntax and contract checks",
              ("Fail early on syntax or contract violations",
               "Check shared onboarding and platform dependency security before macOS"))
    green_job(jobs, "Linux real backend repeated startup and API contract")
    green_job(jobs, "Source-fingerprinted unsigned HTTPS simulator app")
    dependency_job = find_job(jobs, IOS_DEPENDENCIES_JOB)
    if require_macos_dependencies or dependency_job:
        steps = (IOS_DEPENDENCIES_STEP,)
        # Historical full receipts retain their original job contract.
        if require_macos_dependencies or any(
                step.get("name") == IOS_POSTGRES_STEP for step in dependency_job.get("steps", [])):
            steps += (IOS_POSTGRES_STEP,)
        if require_macos_dependencies or any(
                step.get("name") == IOS_MACOS_STARTUP_STEP for step in dependency_job.get("steps", [])):
            steps += (IOS_MACOS_STARTUP_STEP,)
        green_job(jobs, IOS_DEPENDENCIES_JOB, steps)


def composite_ios_evidence(api, c, run_id, attempt, summary, aggregate_artifact):
    """Independently attest complete v3 coverage on ONE exact candidate.

    The aggregate is only a locator. Every selected/carried group must resolve
    to its latest actual, original green job and immutable compact artifact
    under the same repo/PR/branch/base/head/workflow contract. No cross-head
    Draft carry, missing coverage or receipt chain is admitted.
    """
    selected, carried = summary.get("selected"), summary.get("carried")
    results, origins = summary.get("results"), summary.get("provenance")
    require(c.pull_request and summary.get("schema_version") == 3
            and isinstance(selected, list) and isinstance(carried, list)
            and len(selected) == len(set(selected)) and len(carried) == len(set(carried))
            and set(selected) | set(carried) == GROUPS and not set(selected) & set(carried)
            and isinstance(results, dict) and set(results) == set(selected)
            and isinstance(origins, dict) and set(origins) == GROUPS
            and all(isinstance(r, dict) and type(r.get("exit_code")) is int
                    and r["exit_code"] == 0 for r in results.values()),
            "incomplete same-candidate iOS aggregate")
    anchor = api.run(run_id)
    require(exact_run(anchor, c, run_id, attempt), "composite anchor is not exact")
    query = urllib.parse.urlencode({"head_sha": c.head_sha})
    path = f"actions/workflows/{urllib.parse.quote(Path(c.workflow).name)}/runs?{query}"
    runs = {run_id: anchor}
    for run in api.collection(path, "workflow_runs"):
        rid, at = run["id"], run["run_attempt"]
        if exact_run(run, c, rid, at):
            if rid < run_id:
                runs[rid] = run
            elif rid > run_id:
                newer_rows = api.jobs(rid, at)
                require(not any(
                    (j.get("name", "").startswith("iPhone functional shard (")
                     or j.get("name") in {"simulator", "Compile unsigned physical iPhone target (not installable)"})
                    and j.get("conclusion") != "skipped"
                    for j in newer_rows), "newer exact iOS execution supersedes composite source")
    jobs_cache, valid_runs = {}, {}
    def jobs(rid, at):
        key = (rid, at)
        if key not in jobs_cache:
            jobs_cache[key] = api.jobs(rid, at)
        return jobs_cache[key]
    for rid, run in sorted(runs.items(), reverse=True):
        at = run["run_attempt"]
        if rid != run_id:
            require(run.get("status") == "completed", "earlier exact iOS run still active")
        context = read_context(api, c, rid, at)
        rows = jobs(rid, at)
        if context is None or context.get("action") != Action.EXECUTE.value:
            require(not any(
                (j.get("name", "").startswith("iPhone functional shard (")
                 or j.get("name") in {"simulator", "Compile unsigned physical iPhone target (not installable)"})
                and j.get("conclusion") != "skipped" for j in rows),
                "actual composite iOS execution lacks authenticated planning context")
        else:
            green_job(rows, PLAN, ("Verify exact candidate and choose native action",))
            origin = context["attempt"]
            context_artifact = artifact_for(api, rid, context_name(origin))
            require(context_artifact is not None and
                    verified_retained_artifact(rid, c.head_sha, at, origin, PLAN, "success",
                                               rows, jobs(rid, origin), context_artifact),
                    "unverified composite source planning context")
            valid_runs[rid] = (at, rows)
    require(run_id in valid_runs, "composite anchor lacks original execution context")

    evidence = {AGGREGATE_NAME: [aggregate_artifact["id"], artifact_digest(aggregate_artifact)]}
    def record(rid, at, name, artifact):
        key = f"{COMPOSITE_PREFIX}{rid}/{at}/{name}"
        evidence[key] = [artifact["id"], artifact_digest(artifact)]
    def latest_job(name):
        # A skipped/unallocated job is not an observation. An observed red or
        # cancelled job is never silently replaced by an older green result.
        for rid, (at, rows) in valid_runs.items():
            row = find_job(rows, name)
            if row and row.get("conclusion") != "skipped":
                return rid, at, rows
        raise EvidenceError("missing original iOS job: " + name)
    def original(rid, at, origin, rows, name, steps, artifact):
        require(type(origin) is int and 1 <= origin <= at, "invalid original attempt")
        old_run = api.run(rid, origin)
        require(exact_run(old_run, c, rid, origin) and
                ((rid, origin) == (run_id, attempt) or old_run.get("status") == "completed"),
                "original iOS run is not exact")
        old = jobs(rid, origin)
        old_context = read_context(api, c, rid, origin)
        require(old_context is not None and old_context.get("action") == Action.EXECUTE.value,
                "original iOS job lacks original execution context")
        green_job(old, name, steps)
        green_job(rows, name, steps)
        require(verified_retained_artifact(rid, c.head_sha, at, origin, name,
                                           "success", rows, old, artifact),
                "unverified original composite iOS job or artifact")
    for slot, group in enumerate(IOS_GROUP_ORDER, 1):
        ref = origins[group]
        require(isinstance(ref, dict) and set(ref) == {"head", "run_id", "run_attempt"}
                and ref["head"] == c.head_sha and isinstance(ref["run_id"], str)
                and ref["run_id"].isdigit(), "non-exact carried iOS source")
        name = f"iPhone functional shard ({slot})"
        rid, at, rows = latest_job(name)
        require(str(rid) == ref["run_id"] and ((rid == run_id) == (group in selected)),
                "iOS source is not the latest original selected group")
        ios_common_jobs(rows, require_macos_dependencies=True)
        artifact_name = f"inhuis-ios-group-results-{slot}"
        shard, artifact = json_artifact(api, rid, artifact_name, "group-results.json")
        origin = ref["run_attempt"]
        require(shard is not None and shard.get("head") == c.head_sha
                and shard.get("run_id") == str(rid) and shard.get("run_attempt") == origin
                and shard.get("slot") == slot and shard.get("selected") == [group]
                and shard.get("carried") == [] and isinstance(shard.get("results"), dict)
                and set(shard["results"]) == {group}, "invalid original composite shard")
        result = shard["results"][group]
        require(isinstance(result, dict) and result.get("group") == group
                and type(result.get("exit_code")) is int and result["exit_code"] == 0
                and (group not in selected or result == results[group]), "non-green composite group")
        original(rid, at, origin, rows, name, (IOS_GROUP_STEP, IOS_GROUP_UPLOAD), artifact)
        record(rid, origin, artifact_name, artifact)

    # The offline simulator and physical target may have run separately. Bind
    # their latest green jobs to the actual original artifact creation window.
    for name, step, prefix in (
        ("simulator", "Install and launch in an available iPhone simulator", "inhuis-ios-simulator-"),
        ("Compile unsigned physical iPhone target (not installable)",
         "Compile for physical iPhone without code signing", "inhuis-ios-unsigned-device-"),
    ):
        rid, at, rows = latest_job(name)
        green_job(rows, name, (step,))
        artifact_name = prefix + c.head_sha
        artifact = artifact_for(api, rid, artifact_name)
        require(artifact is not None, "missing original simulator/device artifact")
        for origin in range(1, at + 1):
            old = jobs(rid, origin)
            if verified_retained_artifact(rid, c.head_sha, at, origin, name,
                                          "success", rows, old, artifact):
                original(rid, at, origin, rows, name, (step,), artifact)
                record(rid, origin, artifact_name, artifact)
                break
        else:
            raise EvidenceError("unverified original simulator/device artifact")
    return evidence


def full_evidence(api, c, run_id, attempt, *, proof_job=False, require_macos_dependencies=False):
    """Require complete original coverage, not a carried or skipped status."""
    jobs = api.jobs(run_id, attempt)
    green_job(jobs, PLAN, ("Verify exact candidate and choose native action",))
    if proof_job:
        green_job(jobs, FINAL, ("Verify original or reused native proof",))
    evidence = {}
    if c.workflow == ANDROID:
        green_job(jobs, "build-apk", ANDROID_STEPS)
        names = [f"inhuis-android-{c.head_sha}"]
    else:
        summary, a = ios_aggregate_artifact(api, c, run_id, attempt, jobs)
        require(summary is not None, "missing aggregate group evidence")
        if summary.get("schema_version") == 3 and (summary.get("carried")
                or set(summary.get("selected", [])) != GROUPS
                or any(find_job(jobs, name).get("conclusion") != "success"
                       for name in ("simulator", "Compile unsigned physical iPhone target (not installable)"))):
            return composite_ios_evidence(api, c, run_id, attempt, summary, a)
        ios_common_jobs(jobs, require_macos_dependencies=require_macos_dependencies)
        green_job(jobs, "simulator", ("Install and launch in an available iPhone simulator",))
        green_job(jobs, "Compile unsigned physical iPhone target (not installable)",
                  ("Compile for physical iPhone without code signing",))
        green_job(jobs, "Aggregate exact iPhone group evidence",
                  ("Validate every runner and all original green attestations",))
        require(summary.get("schema_version") in (2, 3) and summary.get("head") == c.head_sha
                and str(summary.get("run_id")) == str(run_id)
                and type(summary.get("run_attempt")) is int and 1 <= summary["run_attempt"] <= attempt
                and set(summary.get("selected", [])) == GROUPS and summary.get("carried") == []
                and set(summary.get("results", {})) == GROUPS
                and set(summary.get("provenance", {})) == GROUPS, "not original full iOS candidate coverage")
        slots = ios_proof_slots(summary)
        for slot in slots:
            green_job(jobs, f"iPhone functional shard ({slot})")
        mixed_attempts = False
        for group in GROUPS:
            result = summary["results"][group]
            origin = summary["provenance"][group]
            source_attempt = origin.get("run_attempt")
            require(type(result.get("exit_code")) is int and result["exit_code"] == 0
                    and origin.get("head") == c.head_sha
                    and str(origin.get("run_id")) == str(run_id)
                    and type(source_attempt) is int and 1 <= source_attempt <= attempt,
                    "iOS group missing green exact run evidence")
            mixed_attempts |= source_attempt != attempt
        if mixed_attempts or summary["schema_version"] == 3:
            # The aggregator authenticates retained shards; independently reread
            # their actual original jobs and digested artifacts here, too.
            evidence.update(retained_ios_shards(api, c, run_id, attempt, jobs, summary))
        evidence["inhuis-ios-group-results"] = [a["id"], artifact_digest(a)]
        names = [f"inhuis-ios-simulator-{c.head_sha}", f"inhuis-ios-unsigned-device-{c.head_sha}"]
    for name in names:
        a = artifact_for(api, run_id, name)
        require(a is not None, "missing required artifact: " + name)
        if c.workflow == ANDROID:
            verify_apk(api, a)
        evidence[name] = [a["id"], artifact_digest(a)]
    return evidence


def retained_ios_shards(api, c, run_id, attempt, jobs, summary):
    evidence, observed = {}, set()
    historical = {attempt: jobs}
    for slot in ios_proof_slots(summary):
        name = f"inhuis-ios-group-results-{slot}"
        shard, artifact = json_artifact(api, run_id, name, "group-results.json")
        require(shard is not None, "missing original iOS shard artifact")
        origin = shard.get("run_attempt")
        groups = shard.get("selected")
        require(shard.get("head") == c.head_sha and shard.get("run_id") == str(run_id)
                and shard.get("slot") == slot and shard.get("carried") == []
                and type(origin) is int and 1 <= origin <= attempt
                and isinstance(groups, list) and bool(groups)
                and len(groups) == len(set(groups)) and set(groups) <= GROUPS
                and not (set(groups) & observed)
                and isinstance(shard.get("results"), dict)
                and set(shard["results"]) == set(groups),
                "invalid original iOS shard identity or coverage")
        if summary.get("schema_version") == 3:
            require(groups == [IOS_GROUP_ORDER[slot - 1]], "incorrect atomic iOS group slot")
        if origin not in historical:
            run = api.run(run_id, origin)
            require(exact_run(run, c, run_id, origin) and run.get("status") == "completed",
                    "original iOS shard run is not exact")
            historical[origin] = api.jobs(run_id, origin)
        require(verified_retained_artifact(
            run_id, c.head_sha, attempt, origin, f"iPhone functional shard ({slot})",
            "success", jobs, historical[origin], artifact),
            "unverified original iOS shard job or artifact")
        for group in groups:
            require(shard["results"][group] == summary["results"][group]
                    and summary["provenance"][group]["run_attempt"] == origin,
                    "original iOS shard contradicts aggregate")
        observed.update(groups)
        evidence[name] = [artifact["id"], artifact_digest(artifact)]
    require(observed == GROUPS, "original iOS shard coverage incomplete")
    return evidence


def read_context(api, c, run_id, attempt):
    # A failed-job-only retry copies the successful planner job, rather than
    # executing it again. Its authentic context keeps the original attempt.
    for origin in range(attempt, 0, -1):
        data, artifact = json_artifact(api, run_id, context_name(origin), "context.json")
        if data is None:
            continue
        if data.get("candidate") != asdict(c):
            return None
        require(data.get("run_id") == run_id and data.get("attempt") == origin,
                "wrong context run identity")
        if origin != attempt:
            original = api.run(run_id, origin)
            require(exact_run(original, c, run_id, origin)
                    and original.get("status") == "completed",
                    "original planning run is not exact")
            jobs, old = api.jobs(run_id, attempt), api.jobs(run_id, origin)
            for batch in (jobs, old):
                green_job(batch, PLAN, ("Verify exact candidate and choose native action",))
            require(verified_retained_artifact(
                run_id, c.head_sha, attempt, origin, PLAN, "success", jobs, old, artifact),
                "unverified retained planning context")
        return data
    return None


def original_proof(api, c, run_id, attempt):
    """Verify direct source only, never accept a synthetic/skipped job as proof."""
    run = api.run(run_id, attempt)
    require(exact_run(run, c, run_id, attempt) and run.get("status") == "completed"
            and run.get("conclusion") == "success", "source run is not exact green")
    context = read_context(api, c, run_id, attempt)
    if not context or context.get("action") != Action.EXECUTE.value:
        return None
    proof, artifact = json_artifact(api, run_id, proof_name(attempt), "proof.json")
    if proof is None:
        return None
    require(proof.get("candidate") == asdict(c) and proof.get("run_id") == run_id
            and proof.get("attempt") == attempt and proof.get("origin") == [run_id, attempt],
            "source proof identity mismatch")
    # Expired/missing artifacts invalidate prior evidence, not the candidate.
    for name, identity in proof.get("evidence", {}).items():
        if c.workflow == IOS and name.startswith(COMPOSITE_PREFIX):
            # Independently recomputed from original sources below. Do not
            # resolve cross-run artifacts against the anchor run by name.
            continue
        if c.workflow == IOS and name == AGGREGATE_NAME:
            _, a = ios_aggregate_artifact(api, c, run_id, attempt)
        else:
            a = artifact_for(api, run_id, name)
        if a is None:
            return None
        require([a["id"], artifact_digest(a)] == identity, "source artifact identity changed")
    actual = full_evidence(api, c, run_id, attempt, proof_job=True)
    require(proof.get("evidence") == actual, "source evidence differs from independently checked artifacts")
    return {"origin": [run_id, attempt], "digest": artifact_digest(artifact), "evidence": actual}


def verified_proof(api, c, run_id, attempt):
    context = read_context(api, c, run_id, attempt)
    if not context:
        return None
    if context.get("action") == Action.EXECUTE.value:
        return original_proof(api, c, run_id, attempt)
    if context.get("action") not in (Action.REUSE.value, Action.ATTACH.value):
        return None
    proof, artifact = json_artifact(api, run_id, proof_name(attempt), "proof.json")
    if proof is None:
        return None
    require(proof.get("candidate") == asdict(c) and proof.get("run_id") == run_id
            and proof.get("attempt") == attempt, "reuse receipt identity mismatch")
    green_job(api.jobs(run_id, attempt), FINAL, ("Verify original or reused native proof",))
    origin = proof.get("origin", [])
    require(isinstance(origin, list) and len(origin) == 2
            and all(type(x) is int and x > 0 for x in origin)
            and tuple(origin) != (run_id, attempt), "invalid reuse origin")
    if proof.get("reuse_scope") == "merged-source":
        source = verified_merged_source(api, c, *origin)
        require(source is not None and all(proof.get(key) == source[key] for key in
                ("source_candidate", "ci_delta", "reuse_scope", "source_merge")),
                "merged source receipt identity or delta mismatch")
    elif "source_candidate" in proof or "ci_delta" in proof:
        source = verified_ci_source(api, c, *origin)
        require(source is not None
                and proof.get("source_candidate") == source["source_candidate"]
                and proof.get("ci_delta") == source["ci_delta"],
                "CI-only source receipt identity or delta mismatch")
    else:
        source = original_proof(api, c, *origin)
    if source is None:
        return None
    require(proof.get("source_digest") == source["digest"]
            and proof.get("evidence") == source["evidence"], "reuse receipt source mismatch")
    return source


def equivalent_candidate(api, target, head):
    """Reconstruct the original candidate/tree from authenticated GitHub data."""
    if not target.pull_request or not re.fullmatch(r"[0-9a-f]{40}", head or "") or head == target.head_sha:
        return None, None
    # Compare before fetching artifacts. A branch/source label is not proof.
    comparison = api.get(f"compare/{head}...{target.head_sha}")
    commit = api.get(f"git/commits/{head}")
    tree = (commit.get("tree") or {}).get("sha", "")
    require(commit.get("sha") == head and bool(re.fullmatch(r"[0-9a-f]{40}", tree)),
            "invalid original tree identity")
    source = Candidate(target.repository, target.pull_request, target.branch,
                       target.base_sha, head, target.workflow,
                       sha(("native-exact-v1\n" + tree + "\n" + target.workflow).encode()))
    delta = ci_proof_only_delta(comparison, source, target)
    return (source, delta) if delta is not None else (None, None)


def original_ci_evidence(api, source, run_id, attempt):
    """Re-attest original raw coverage; never infer green from a red/skipped test.

    A source with a failed independent verifier can be recovered only when
    every substantive job passed and the verifier was the *only* failed job.
    Recompute the complete evidence under the repaired gate. This is not a
    change of the source run's recorded conclusion.
    """
    run = api.run(run_id)
    require(exact_run(run, source, run_id, attempt) and run.get("status") == "completed",
            "CI-only source is not the latest completed original attempt")
    context = read_context(api, source, run_id, attempt)
    require(context is not None and context.get("action") == Action.EXECUTE.value,
            "CI-only source is not original execution")
    jobs = api.jobs(run_id, attempt)
    if run.get("conclusion") == "success":
        proof = original_proof(api, source, run_id, attempt)
        if proof is not None:
            return proof
        require(source.workflow == IOS, "missing original successful native proof")
        evidence = full_evidence(api, source, run_id, attempt, proof_job=True)
        require(any(k.startswith(COMPOSITE_PREFIX) for k in evidence),
                "missing original successful native proof")
    else:
        require(source.workflow == IOS and run.get("conclusion") == "failure",
                "CI-only source is not a recoverable verifier failure")
        final_job = find_job(jobs, FINAL)
        require(final_job.get("status") == "completed" and final_job.get("conclusion") == "failure"
                and [s.get("name") for s in final_job.get("steps", []) if s.get("conclusion") == "failure"]
                    == ["Verify original or reused native proof"]
                and all(j.get("status") == "completed" and j.get("conclusion") in {"success", "skipped"}
                        for j in jobs if j.get("name") != FINAL),
                "CI-only source has non-verifier failure or missing execution")
        evidence = full_evidence(api, source, run_id, attempt)
        if not any(k.startswith(COMPOSITE_PREFIX) for k in evidence):
            require(all(j.get("conclusion") == "success" for j in jobs if j.get("name") != FINAL),
                    "non-composite CI-only source has missing execution")
    # Bind the freshly re-verified raw source artifacts and candidate, not an
    # invented green conclusion or an unavailable old final receipt.
    digest = sha(json.dumps({"candidate":asdict(source),"run_id":run_id,
                            "attempt":attempt,"evidence":evidence},sort_keys=True).encode())
    return {"origin":[run_id,attempt],"digest":digest,"evidence":evidence}


def verified_ci_source(api, target, run_id, attempt):
    run = api.run(run_id)
    source, delta = equivalent_candidate(api, target, run.get("head_sha"))
    if source is None:
        return None
    proof = original_ci_evidence(api, source, run_id, attempt)
    return proof | {"source_candidate":asdict(source),"ci_delta":delta}


def ancestor_compare(comparison, ancestor):
    return ((comparison.get("base_commit") or {}).get("sha") == ancestor
            and (comparison.get("merge_base_commit") or {}).get("sha") == ancestor
            and comparison.get("status") in {"ahead", "identical"}
            and comparison.get("behind_by") == 0)


def verified_merged_source(api, target, run_id, attempt):
    """Reconstruct and authenticate a complete original from a merged PR.

    No receipt chain and no source from an open PR, unrelated branch, mixed
    test result or altered workflow. The locator is never authority.
    """
    run = api.run(run_id)
    if (run.get("run_attempt") != attempt or run.get("status") != "completed"
            or run.get("conclusion") != "success"
            or run.get("path") != target.workflow
            or (run.get("head_repository") or {}).get("full_name") != target.repository):
        return None
    # The source locator may point to a successful retry retaining its planner.
    for origin in range(attempt, 0, -1):
        ctx, _ = json_artifact(api, run_id, context_name(origin), "context.json")
        if ctx is not None:
            break
    else:
        return None
    try:
        source = Candidate(**ctx["candidate"])
    except (TypeError, KeyError):
        return None
    if (not source.valid() or source.pull_request == target.pull_request
            or source.repository != target.repository or source.workflow != target.workflow
            or not exact_run(run, source, run_id, attempt)
            or (read_context(api, source, run_id, attempt) or {}).get("action") != Action.EXECUTE.value):
        return None
    pr = api.get(f"pulls/{source.pull_request}")
    merge = pr.get("merge_commit_sha") or ""
    if (pr.get("merged") is not True or pr.get("state") != "closed"
            or pr.get("number") != source.pull_request
            or (pr.get("head") or {}).get("sha") != source.head_sha
            or (pr.get("head") or {}).get("ref") != source.branch
            or ((pr.get("head") or {}).get("repo") or {}).get("full_name") != source.repository
            or ((pr.get("base") or {}).get("repo") or {}).get("full_name") != source.repository
            or not re.fullmatch(r"[a-f0-9]{40}", merge)):
        return None
    if not ancestor_compare(api.get(f"compare/{merge}...{target.base_sha}"), merge):
        return None
    commit = api.get(f"git/commits/{source.head_sha}")
    tree = (commit.get("tree") or {}).get("sha", "")
    if (commit.get("sha") != source.head_sha or not re.fullmatch(r"[a-f0-9]{40}", tree)
            or source.contract_sha256 != sha(("native-exact-v1\n" + tree + "\n" + source.workflow).encode())):
        return None
    comparison = api.get(f"compare/{source.head_sha}...{target.head_sha}")
    delta = merged_source_delta(comparison, source, target)
    if delta is None:
        return None
    proof = original_proof(api, source, run_id, attempt)
    if proof is None:
        return None
    return proof | {"source_candidate": asdict(source), "ci_delta": delta,
                    "reuse_scope": "merged-source", "source_merge": merge}


def merged_prior_proof(api, c, current_run_id):
    """Optional exact per-authority source locator, independently verified.

    A source run ID only locates proof. Invalid or missing source does not
    grant green, and an observed exact target failure still takes priority.
    """
    pr = api.get(f"pulls/{c.pull_request}")
    marker = "NATIVE_MERGED_SOURCE_IOS:" if c.workflow == IOS else "NATIVE_MERGED_SOURCE_ANDROID:"
    lines = [line[len(marker):].strip() for line in (pr.get("body") or "").splitlines()
             if line.startswith(marker)]
    if not lines:
        return None
    require(len(lines) == 1 and re.fullmatch(r"[1-9][0-9]{0,18}", lines[0]),
            "ambiguous or invalid merged native source locator")
    rid = int(lines[0])
    require(rid != current_run_id, "self-referential merged native source")
    run = api.run(rid)
    proof = verified_merged_source(api, c, rid, run["run_attempt"])
    require(proof is not None, "merged native source cannot prove unchanged complete coverage")
    return proof


def equivalent_prior_proof(api, c, current_run_id):
    """Find the newest compatible original/receipt, without masking newer red.

    A later receipt never becomes a new origin: independently verify the
    directly executed original and its *complete* eligible delta again.
    """
    query = urllib.parse.urlencode({"branch": c.branch})
    path = f"actions/workflows/{urllib.parse.quote(Path(c.workflow).name)}/runs?{query}"
    runs = api.collection(path, "workflow_runs")
    for run in sorted(runs, key=lambda row: row["id"], reverse=True):
        rid, attempt = run["id"], run["run_attempt"]
        if (rid == current_run_id or run.get("head_sha") == c.head_sha
                or run.get("head_branch") != c.branch or run.get("path") != c.workflow
                or (run.get("head_repository") or {}).get("full_name") != c.repository):
            continue
        source, delta = equivalent_candidate(api, c, run.get("head_sha"))
        if source is None:
            continue
        require(exact_run(run, source, rid, attempt) and run.get("status") == "completed",
                "newest CI-equivalent native run is not completed")
        context = read_context(api, source, rid, attempt)
        require(context is not None, "newest CI-equivalent run lacks authenticated context")
        if context.get("action") == Action.EXECUTE.value:
            proof = original_ci_evidence(api, source, rid, attempt)
            return proof | {"source_candidate":asdict(source),"ci_delta":delta}
        # A previous current-candidate receipt may point to a much older
        # original. Verify the receipt and then the original directly, not
        # a chain of claimed compatible deltas.
        require(run.get("conclusion") == "success", "newest CI-equivalent receipt is not green")
        receipt = verified_proof(api, source, rid, attempt)
        require(receipt is not None, "newest CI-equivalent receipt has no verified proof")
        proof = (verified_merged_source(api, c, *receipt["origin"])
                 if receipt.get("reuse_scope") == "merged-source"
                 else verified_ci_source(api, c, *receipt["origin"]))
        require(proof is not None, "original receipt source not directly CI-equivalent")
        return proof
    return None


def candidate_identity(api, workflow):
    env = os.environ
    head = env["NATIVE_HEAD"]
    branch = env["NATIVE_BRANCH"]
    require(re.fullmatch(r"[0-9a-f]{40}", head) and branch
            and subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == head,
            "checkout not exact candidate")
    number = env.get("NATIVE_PR", "")
    base = env.get("NATIVE_BASE", "")
    if number:
        require(number.isdigit() and int(number) > 0 and re.fullmatch(r"[0-9a-f]{40}", base),
                "incomplete PR/base identity")
        pr = api.get(f"pulls/{number}")
    else:
        require(env["GITHUB_EVENT_NAME"] == "workflow_dispatch", "missing PR identity")
        owner = api.repo.split("/")[0]
        query = urllib.parse.urlencode({"state":"open", "head":owner+":"+branch, "per_page":100})
        matches = [p for p in api.get("pulls?"+query)
                   if p["head"]["repo"]["full_name"] == api.repo and p["head"]["ref"] == branch
                   and p["head"]["sha"] == head]
        require(len(matches) <= 1, "ambiguous manual dispatch PR")
        pr = matches[0] if matches else None
        if pr:
            number, base = str(pr["number"]), pr["base"]["sha"]
    if pr:
        require(pr["state"] == "open" and pr["head"]["sha"] == head
                and pr["head"]["ref"] == branch and pr["head"]["repo"]["full_name"] == api.repo
                and pr["base"]["sha"] == base and pr["base"]["repo"]["full_name"] == api.repo,
                "PR head/base/branch changed")
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True).strip()
    digest = sha(("native-exact-v1\n" + tree + "\n" + workflow).encode())
    return Candidate(api.repo, int(number or 0), branch, base, head, workflow, digest)


def router_existing(repo, token, workflow, pr_number, base, head, branch, run):
    """Only reuse authenticated matching native run context in the Draft router.

    For active runs no success is claimed; per-candidate concurrency handles
    early scheduling before the context artifact exists.
    """
    if not run:
        return False
    tree = subprocess.check_output(["git","rev-parse","HEAD^{tree}"],text=True).strip()
    c = Candidate(repo,pr_number,branch,base,head,workflow,
                  sha(("native-exact-v1\n"+tree+"\n"+workflow).encode()))
    api = GitHub(repo,token)
    rid, attempt = run["id"],run["run_attempt"]
    if not exact_run(run,c,rid,attempt):
        return False
    if run["status"] in {"queued","in_progress","waiting","requested","pending"}:
        # Exact branch/head and serialized; if its base differs, let it stop
        # on independent final validation rather than schedule duplicate work.
        return True
    if run["status"] != "completed" or run.get("conclusion") != "success":
        return False
    context = read_context(api,c,rid,attempt)
    if not context:
        return False
    if verified_proof(api,c,rid,attempt):
        return True
    if workflow == IOS and context.get("action") == "execute":
        jobs = api.jobs(rid,attempt)
        green_job(jobs,FINAL,("Verify original or reused native proof",))
        # A partial Draft has no full proof. It must not be used by Ready.
        summary,_ = ios_aggregate_artifact(api,c,rid,attempt,jobs)
        if (summary is None or summary.get("head") != head
                or str(summary.get("run_id")) != str(rid)):
            return False
        return bool(summary.get("carried")) or any(
            find_job(jobs,name).get("conclusion") == "skipped"
            for name in ("simulator","Compile unsigned physical iPhone target (not installable)"))
    return False


def prior_runs(api, c, current_id, current_attempt):
    if not c.pull_request:
        return [], {}
    query = urllib.parse.urlencode({"head_sha": c.head_sha})
    path = f"actions/workflows/{urllib.parse.quote(Path(c.workflow).name)}/runs?{query}"
    runs = api.collection(path, "workflow_runs")
    if current_attempt > 1:
        runs += [api.run(current_id, current_attempt-1)]
    records, proofs = [], {}
    for run in runs:
        rid, attempt = run["id"], run["run_attempt"]
        if (rid, attempt) == (current_id, current_attempt) or not exact_run(run,c,rid,attempt):
            continue
        context = read_context(api, c, rid, attempt)
        if not context:
            continue
        proof = None
        if run.get("status") == "completed" and run.get("conclusion") == "success":
            proof = verified_proof(api,c,rid,attempt)
        if proof:
            proofs[(rid,attempt)] = proof
        records.append(Run(c, rid, attempt, run["status"], run.get("conclusion") or "",
                           True, bool(proof), proof["digest"] if proof else "",
                           REQUIRED[c.workflow] if proof else frozenset()))
    return records, proofs


def ci_reverification_only(api, c):
    """PO marker can forbid expensive execution; it never grants evidence."""
    pr = api.get(f"pulls/{c.pull_request}")
    return ("NATIVE_CI_REVERIFY_ONLY_SHA: " + c.head_sha) in (pr.get("body") or "").splitlines()


def only_reverification_attempts(api, c, records):
    """An explicit retry may recover a failed *verification*, not hide red tests."""
    if not records:
        return True
    heavy = {"build-apk","Cheap source, syntax and contract checks",
             "Linux real backend repeated startup and API contract",
             "Source-fingerprinted unsigned HTTPS simulator app",IOS_DEPENDENCIES_JOB,"simulator",
             "Compile unsigned physical iPhone target (not installable)",
             "Aggregate exact iPhone group evidence",
             *(f"iPhone functional shard ({slot})" for slot in range(1, 7))}
    for record in records:
        context = read_context(api,c,record.run_id,record.attempt)
        if not context or context.get("action") not in {"reuse","attach","block"}:
            return False
        for job in api.jobs(record.run_id,record.attempt):
            if job.get("name") in heavy and not (
                    job.get("status") == "completed" and job.get("conclusion") == "skipped"):
                return False
    return True


def decision(api, c, run_id, attempt):
    records, proofs = prior_runs(api,c,run_id,attempt)
    if not c.pull_request:
        return Decision(Action.EXECUTE, "standalone manual full validation"), records, proofs
    retry = attempt > 1 or os.environ.get("NATIVE_RETRY_FAILED") == "true"
    d = decide(c, REQUIRED[c.workflow], records, explicit_retry=retry)
    # Do not let an older CI-equivalent source bypass any observed current
    # candidate failure or active run. Exact-candidate reuse has priority.
    if d.action == Action.EXECUTE:
        if not records or (retry and only_reverification_attempts(api,c,records)):
            proof = equivalent_prior_proof(api, c, run_id)
            if proof is None:
                proof = merged_prior_proof(api, c, run_id)
            if proof is not None:
                key = tuple(proof["origin"])
                proofs[key] = proof
                d = Decision(Action.REUSE, "independently verified unchanged original native proof", key)
        if d.action == Action.EXECUTE and ci_reverification_only(api,c):
            d = Decision(Action.BLOCK, "PO CI-reverification-only candidate lacks complete verified source")
    return d, records, proofs


def write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, sort_keys=True) + "\n")


def planned(api, c, run_id, attempt, destination):
    d, _, _ = decision(api,c,run_id,attempt)
    context = {"candidate":asdict(c), "run_id":run_id, "attempt":attempt,
               "action":d.action.value,"source":list(d.source) if d.source else None}
    write_json(destination,context)
    print(f"NATIVE_EXACT_DECISION={d.action.value}: {d.reason}; source={d.source}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        out.write(f"action={d.action.value}\n")
    # Block is published in context; expensive jobs require explicit execute.
    # The independent final job rejects block even if all heavy jobs skip.


def final(api, c, run_id, attempt, destination):
    context = read_context(api,c,run_id,attempt)
    require(context is not None, "missing authenticated exact planning context")
    d, records, proofs = decision(api,c,run_id,attempt)
    action = context.get("action")
    require(action in {Action.EXECUTE.value,Action.REUSE.value,Action.ATTACH.value},
            "native authority blocked by prior exact failure")
    needs = json.loads(os.environ["NATIVE_NEEDS"])
    require(needs["reuse-plan"]["result"] == "success", "native decision failed")
    expensive = ["build-apk"] if c.workflow == ANDROID else [
        "preflight","backend-startup","simulator","device-compile",
        "native-app","native-dependencies","native-fullstack","aggregate-ios-proof"]
    if action in (Action.REUSE.value,Action.ATTACH.value):
        require(all(needs[key]["result"] == "skipped" for key in expensive),
                "duplicate expensive jobs ran despite reuse decision")
        source = tuple(context.get("source") or ())
        require(d.action == Action.REUSE and d.source == source and source in proofs,
                "attached/reused source not terminal complete green")
        proof = proofs[source]
        run = next((r for r in records if (r.run_id,r.attempt)==source), None)
        if run is not None:
            require(accepts_final_proof(d,c,REQUIRED[c.workflow],run,current_run_id=run_id),
                    "final reuse rejected by decision contract")
        else:
            require("source_candidate" in proof and tuple(proof["origin"]) == source
                    and (verified_merged_source(api,c,*source) if proof.get("reuse_scope") == "merged-source"
                         else verified_ci_source(api,c,*source)) == proof,
                    "CI-only reuse rejected by independent source validation")
        receipt = {"candidate":asdict(c),"run_id":run_id,"attempt":attempt,
                   "origin":proof["origin"],"source_digest":proof["digest"],"evidence":proof["evidence"]}
        if "source_candidate" in proof:
            receipt.update(source_candidate=proof["source_candidate"],ci_delta=proof["ci_delta"])
            if proof.get("reuse_scope") == "merged-source":
                receipt.update(reuse_scope=proof["reuse_scope"], source_merge=proof["source_merge"])
                print("NATIVE_MERGED_SOURCE_REVERIFIED", proof["origin"])
            print("NATIVE_CI_ONLY_SOURCE_REVERIFIED", json.dumps({
                "head":c.head_sha, "source_head":proof["source_candidate"]["head_sha"],
                "source":proof["origin"],"ci_delta":proof["ci_delta"]},sort_keys=True))
        write_json(destination, receipt)
        print(f"NATIVE_EXACT_REUSED original={proof['origin']} no expensive jobs ran")
        from datetime import datetime
        original_jobs = api.jobs(*proof["origin"])
        seconds = 0
        count = 0
        for job in original_jobs:
            name = job.get("name", "")
            if name in {PLAN, FINAL, "Decide native execution from exact candidate impact"}:
                continue
            if job.get("conclusion") == "success" and job.get("started_at") and job.get("completed_at"):
                seconds += max(0, int((datetime.fromisoformat(job["completed_at"].replace("Z","+00:00"))
                                      - datetime.fromisoformat(job["started_at"].replace("Z","+00:00"))).total_seconds()))
                count += 1
        print(f"NATIVE_ORIGINAL_EXECUTED_JOBS={count} NATIVE_ORIGINAL_RUNNER_SECONDS={seconds}")
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary:
                summary.write(f"## Exact native proof reused\nOriginal run {proof['origin'][0]}, "
                              f"attempt {proof['origin'][1]}; {count} original jobs, {seconds} measured runner-seconds. "
                              "No duplicate heavy jobs executed. This is original runner usage, not wall-clock savings.\n")
        return
    require(d.action == Action.EXECUTE, "duplicate execution: prior exact proof already required reuse")
    if c.workflow == IOS:
        plan = needs["preflight"]
        require(plan["result"] == "success" and needs["aggregate-ios-proof"]["result"] == "success",
                "iOS preflight or aggregation failed")
        outputs = plan["outputs"]
        complete = (set(json.loads(outputs["groups"])) == GROUPS
                    and outputs["device"] == "true" and outputs["simulator"] == "true")
        if not complete:
            require(os.environ.get("NATIVE_DRAFT") == "true", "non-Draft iOS requires full coverage")
            for key, needed in (("simulator",outputs["simulator"]=="true"),
                                ("device-compile",outputs["device"]=="true"),
                                ("backend-startup",json.loads(outputs["groups"])!=[]),
                                ("native-app",json.loads(outputs["groups"])!=[]),
                                ("native-dependencies",json.loads(outputs["groups"])!=[]),
                                ("native-fullstack",json.loads(outputs["groups"])!=[])):
                require(needs[key]["result"] == ("success" if needed else "skipped"),
                        "partial Draft dependency failed: "+key)
            summary, _ = ios_aggregate_artifact(api, c, run_id, attempt)
            if (summary is None or summary.get("schema_version") != 3
                    or set(summary.get("provenance", {})) != GROUPS
                    or any(p.get("head") != c.head_sha for p in summary["provenance"].values())):
                print("NATIVE_DRAFT_PARTIAL_NOT_REUSABLE_AS_FINAL_PROOF")
                return
            # Same-head complete original proof is independently authenticated
            # below, not inferred from Draft carry/status alone.
        else:
            require(all(needs[key]["result"] == "success" for key in expensive),
                    "required native execution not green")
    else:
        require(all(needs[key]["result"] == "success" for key in expensive),
                "required native execution not green")
    evidence = full_evidence(api,c,run_id,attempt, require_macos_dependencies=c.workflow == IOS)
    if c.pull_request:
        fresh = Run(c,run_id,attempt,"completed","success",True,True,
                    sha(json.dumps(evidence,sort_keys=True).encode()),REQUIRED[c.workflow])
        require(accepts_final_proof(d,c,REQUIRED[c.workflow],fresh,current_run_id=run_id),
                "fresh proof rejected by decision contract")
    write_json(destination, {"candidate":asdict(c),"run_id":run_id,"attempt":attempt,
                             "origin":[run_id,attempt],"evidence":evidence})
    print("NATIVE_EXACT_ORIGINAL_FULL_PROOF_GREEN")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("plan","final"))
    parser.add_argument("--workflow", choices=tuple(REQUIRED), required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    api = GitHub(os.environ["GITHUB_REPOSITORY"],os.environ["GH_TOKEN"])
    c = candidate_identity(api,args.workflow)
    run_id, attempt = int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"])
    require(exact_run(api.run(run_id),c,run_id,attempt), "current workflow identity mismatch")
    if args.mode == "plan":
        planned(api,c,run_id,attempt,args.output)
    else:
        final(api,c,run_id,attempt,args.output)


if __name__ == "__main__":
    try:
        main()
    except EvidenceError as exc:
        print("NATIVE_EXACT_REJECTED:", str(exc))
        raise SystemExit(1)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        print("NATIVE_EXACT_REJECTED:", type(exc).__name__)
        raise SystemExit(1)


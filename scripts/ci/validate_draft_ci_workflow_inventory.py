#!/usr/bin/env python3
"""Fail-closed inventory contract for the Draft CI router (PR #734)."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

WORKFLOW_DIR = Path(".github/workflows")
VALID_CATEGORIES = {
    "already_routed",
    "migrated_in_pr734",
    "mandatory_direct",
    "other_exception",
}

def trigger_section(text: str, trigger: str) -> list[str]:
    lines = text.splitlines()
    heading = "  " + trigger + ":"
    try:
        start = lines.index(heading)
    except ValueError:
        return []
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line and not line[0].isspace():
            break
        if line.startswith("  ") and not line.startswith("    "):
            break
        end += 1
    return lines[start + 1:end]

def pr_paths(text: str) -> list[str]:
    section = trigger_section(text, "pull_request")
    for index, line in enumerate(section):
        if line == "    paths:":
            paths = []
            for following in section[index + 1:]:
                if not following.startswith("      - "):
                    break
                paths.append(following.strip()[2:].strip().strip("'\""))
            return paths
    return []

ROUTED_CATEGORIES = {"already_routed", "migrated_in_pr734"}
PROFILE_NAMES = {"shared_groups", "frontend_specs", "native_groups", "native_atomic",
                 "routed_workflow", "mandatory_gate", "registered_exception"}


def shared_workflow_names():
    policy = json.loads(Path("quality/ci/f7_pr_fast_regression_gate.json").read_text(encoding="utf-8"))
    return {Path(c["workflow_file"]).name for c in policy["clusters"]}


def expected_profile(entry, shared):
    name = entry["file"]
    if name in shared:
        return "shared_groups"
    if name == "pr253-full-frontend-regression.yml":
        return "frontend_specs"
    if name == "ios-inhuis-feasibility.yml":
        return "native_groups"
    if name == "android-inhuis-testapp.yml":
        return "native_atomic"
    if entry["category"] in ROUTED_CATEGORIES:
        return "routed_workflow"
    return "mandatory_gate" if entry["category"] == "mandatory_direct" else "registered_exception"


def ready_only(text):
    section = "\n".join(trigger_section(text, "pull_request"))
    if len(re.findall(r"(?m)^    types:", section)) != 1:
        return False
    inline = re.search(r"""(?m)^    types:[ \t]*\[[ \t]*(?:ready_for_review|'ready_for_review'|"ready_for_review")[ \t]*\][ \t]*(?:#.*)?$""", section)
    if inline:
        return True
    block = re.search(r"(?m)^    types:[ \t]*(?:#[^\n]*)?\n((?:      - [^\n]+\n?)+)", section)
    return bool(block and [line.strip()[2:].split("#", 1)[0].strip().strip("'\"")
                           for line in block[1].splitlines()] == ["ready_for_review"])


def review_record(value):
    # This is a mandatory traceable review record, not cryptographic PO approval.
    return isinstance(value, str) and len(value.strip()) >= 30


def exception_record(value):
    return review_record(value) and bool(re.search(
        r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+(?:#issuecomment-\d+|#pullrequestreview-\d+)", value))


def extra_triggers(text):
    return {name for name in re.findall(r"(?m)^  ([a-z_]+):", text.split("\njobs:", 1)[0])
            if name in {"push", "pull_request_target", "workflow_run", "schedule", "repository_dispatch",
                        "issue_comment", "issues", "release", "workflow_call", "merge_group"}}


def base_review(entry, old, changed_workflow, old_text, text):
    name = entry["file"]
    category = entry["category"]
    previous = old.get("category") if old else None
    if category not in ROUTED_CATEGORIES and (
            old is None or previous != category or entry.get("reason") != old.get("reason")
            or entry.get("exception_kind") != old.get("exception_kind")):
        if not exception_record(entry.get("exception_review")) or (old and entry.get("exception_review") == old.get("exception_review")):
            raise ValueError(f"{name}: new or changed direct/exception authority needs a new traceable PO review")
    if category in ROUTED_CATEGORIES:
        removed = set(pr_paths(old_text)) - set(pr_paths(text)) if old_text else set()
        added_triggers = extra_triggers(text) - extra_triggers(old_text or "")
        if removed or added_triggers:
            if not exception_record(entry.get("coverage_review")) or (old and entry.get("coverage_review") == old.get("coverage_review")):
                raise ValueError(f"{name}: reduced Ready coverage or extra trigger requires new reviewed rationale")
        if entry["execution_profile"] == "routed_workflow" and (old is None or changed_workflow
                or previous not in ROUTED_CATEGORIES or old.get("execution_profile", "routed_workflow") != "routed_workflow"):
            if not review_record(entry.get("optimization_review")) or (old and entry.get("optimization_review") == old.get("optimization_review")):
                raise ValueError(f"{name}: new/changed workflow must document smallest safe test units and reuse limits")


def validate_profile(entry, text, shared):
    name = entry["file"]
    profile = entry.get("execution_profile")
    if profile != expected_profile(entry, shared):
        raise ValueError(f"{name}: missing or incompatible execution_profile")
    if profile in {"native_groups", "native_atomic"}:
        from native_ci_impact import impact_adapter, execution_gate, NATIVE_JOBS
        job = NATIVE_JOBS[(WORKFLOW_DIR / name).as_posix()]
        anchor = "jobs:\n" + impact_adapter(job) + f"  {job}:\n" + execution_gate(job)
        if text.count(anchor) != 1:
            raise ValueError(f"{name}: required fail-closed native impact adapter missing or modified")
    if profile in {"shared_groups", "frontend_specs", "native_groups", "native_atomic"}:
        if entry["category"] not in ROUTED_CATEGORIES:
            raise ValueError(f"{name}: specialized authority must remain centrally routed")
        required = {
            "shared_groups": ["scripts/ci/shared_fullstack_plan.py", "router_context:", "Enforce "],
            "frontend_specs": ["scripts/ci/frontend_regression_plan.py", "router_context:",
                               "Run complete frontend regression set", "Rerun only previously failed Playwright specs"],
            "native_groups": ["packaging/ios-inhuis-probe/fullstack/plan.py", "router_draft:"],
            "native_atomic": ["npm test", "Assemble debug-signed test APK", "Verify native APK and checksum"],
        }[profile]
        if not all(item in text for item in required):
            raise ValueError(f"{name}: declared optimization profile does not match workflow implementation")


def git_text(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def self_test():
    sample = "on:\n  pull_request:\n    types:\n      - ready_for_review\n    paths:\n      - 'frontend/**'\n  workflow_dispatch:\njobs:\n  test:\n"
    assert ready_only(sample)
    assert ready_only(sample.replace("types:\n      - ready_for_review", "types: [ready_for_review]"))
    assert ready_only(sample.replace("types:\n      - ready_for_review", "types: ['ready_for_review'] # existing inline YAML"))
    assert not ready_only(sample.replace("types:\n      - ready_for_review", "types: [ready_for_review, synchronize]"))
    assert not ready_only(sample.replace("- ready_for_review", "- ready_for_review\n      - synchronize"))
    generic = {"file": "example.yml", "category": "already_routed", "execution_profile": "routed_workflow",
               "reason": "router", "optimization_review": "Independent jobs and exact evidence reviewed; no safe carry yet"}
    base_review(generic, None, True, "", sample)
    for entry, old, changed, prior, current in (
        (dict(generic, optimization_review=""), None, True, "", sample),
        (generic, generic, True, sample, sample),
        (dict(generic, category="mandatory_direct", reason="bypass"), generic, True, sample, sample),
        (generic, generic, False, sample, sample.replace("frontend/**", "frontend/src/**")),
        (generic, generic, False, sample, sample.replace("  workflow_dispatch:", "  push:\n  workflow_dispatch:")),
    ):
        try:
            base_review(entry, old, changed, prior, current)
        except ValueError:
            pass
        else:
            raise AssertionError("unreviewed CI policy change accepted")
    print("CI_TEST_POLICY_SELF_TEST_GREEN")


def validate(manifest_path: Path, base_sha: str = "") -> dict[str, int]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ValueError("unsupported inventory schema")
    if data.get("test_policy_version") != 1 or set(data.get("execution_profiles", {})) != PROFILE_NAMES:
        raise ValueError("missing CI test-principle policy profiles")
    shared = shared_workflow_names()
    old_entries = {}
    changed_workflows = set()
    if base_sha:
        if not re.fullmatch(r"[0-9a-f]{40}", base_sha):
            raise ValueError("invalid base SHA")
        baseline = json.loads(git_text("show", f"{base_sha}:{manifest_path.as_posix()}"))
        old_entries = {e["file"]: e for e in baseline["workflows"]}
        changed_workflows = set(git_text("diff", "--name-only", base_sha, "HEAD", "--", ".github/workflows").splitlines())
    profile_counts = {}
    entries = data.get("workflows")
    if not isinstance(entries, list):
        raise ValueError("missing workflows array")
    actual = {path.name for path in WORKFLOW_DIR.glob("*.yml")}
    actual.update(path.name for path in WORKFLOW_DIR.glob("*.yaml"))
    names = [entry.get("file") for entry in entries]
    if base_sha:
        retired = data.get("retired_workflows", [])
        if not isinstance(retired, list) or any(not isinstance(x, dict) for x in retired):
            raise ValueError("invalid retired-workflow review records")
        retirement_by_name = {x.get("file"): x for x in retired}
        if len(retirement_by_name) != len(retired):
            raise ValueError("duplicate retired-workflow records")
        for name in set(old_entries) - set(names):
            record = retirement_by_name.get(name, {})
            if not exception_record(record.get("review")) or not review_record(record.get("replacement_or_reason")):
                raise ValueError(f"{name}: removed workflow requires reviewed retirement and replacement/reason")
    if len(names) != len(set(names)) or set(names) != actual:
        raise ValueError(f"inventory coverage mismatch: missing={sorted(actual - set(names))}, extra={sorted(set(names) - actual)}")
    if data.get("workflow_count") != len(actual):
        raise ValueError("workflow_count does not match directory")
    counts = {name: 0 for name in VALID_CATEGORIES}
    for entry in entries:
        name = entry["file"]
        category = entry.get("category")
        if category not in VALID_CATEGORIES:
            raise ValueError(f"{name}: unknown category {category}")
        text = (WORKFLOW_DIR / name).read_text(encoding="utf-8")
        validate_profile(entry, text, shared)
        profile = entry["execution_profile"]
        profile_counts[profile] = profile_counts.get(profile, 0) + 1
        if not review_record(entry.get("reason")):
            raise ValueError(f"{name}: missing scheduling rationale")
        if base_sha:
            old = old_entries.get(name)
            relative = (WORKFLOW_DIR / name).as_posix()
            changed = relative in changed_workflows
            old_text = git_text("show", f"{base_sha}:{relative}") if old and changed else (text if old else "")
            base_review(entry, old, changed, old_text, text)
        is_routed = bool(re.search(r"(?m)^# draft-ci-router: routed$", text))
        has_dispatch = bool(re.search(r"(?m)^  workflow_dispatch:", text))
        has_pr = bool(re.search(r"(?m)^  pull_request:", text))
        if category in ("already_routed", "migrated_in_pr734"):
            if not is_routed or not has_dispatch or not has_pr or not pr_paths(text):
                raise ValueError(f"{name}: routed marker, dispatch, PR trigger or paths missing")
            if not ready_only(text):
                raise ValueError(f"{name}: routed workflow must have only Ready PR event; direct Draft triggers bypass router")
            for line in text.splitlines():
                if "github.event.pull_request" in line and "||" not in line:
                    raise ValueError(f"{name}: unsafe PR-only context in workflow_dispatch")
        else:
            if is_routed:
                raise ValueError(f"{name}: exception marked as routed")
            if not entry.get("reason"):
                raise ValueError(f"{name}: undocumented exception")
            if category == "mandatory_direct" and not has_pr:
                raise ValueError(f"{name}: direct PR gate has no PR trigger")
            if category == "other_exception":
                kind = entry.get("exception_kind")
                if kind == "manual_dispatch_only":
                    if not has_dispatch or has_pr:
                        raise ValueError(f"{name}: not manual dispatch only")
                elif kind == "reusable_release_authority":
                    if not has_dispatch or not re.search(r"(?m)^  workflow_call:", text) or has_pr:
                        raise ValueError(f"{name}: not a reusable-only authority")
                elif kind == "self_change_diagnostic":
                    if not has_dispatch or pr_paths(text) != [".github/workflows/" + name]:
                        raise ValueError(f"{name}: diagnostic path changed")
                elif kind == "legacy_sqlite_direct":
                    if not has_pr or has_dispatch or "sqlite:///:memory:" not in text:
                        raise ValueError(f"{name}: legacy SQLite direct exception changed")
                else:
                    raise ValueError(f"{name}: unknown exception kind {kind}")
        counts[category] += 1
    if counts != data.get("counts"):
        raise ValueError(f"inventory totals mismatch: {counts} != {data.get('counts')}")
    if profile_counts != data.get("execution_profile_counts"):
        raise ValueError(f"execution profile totals mismatch: {profile_counts}")
    for profile, count in sorted(profile_counts.items()):
        print(f"CI_TEST_PROFILE_{profile.upper()}={count}")
    print("CI_TEST_POLICY_GREEN")
    return counts

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("quality/ci/draft_ci_workflow_inventory.json"))
    parser.add_argument("--base-sha", default="")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    counts = validate(args.manifest, args.base_sha)
    print("DRAFT_CI_WORKFLOW_INVENTORY_TOTAL=" + str(sum(counts.values())))
    for name in sorted(counts):
        print("DRAFT_CI_WORKFLOW_INVENTORY_" + name.upper() + "=" + str(counts[name]))
    print("DRAFT_CI_WORKFLOW_INVENTORY_GREEN")

if __name__ == "__main__":
    main()

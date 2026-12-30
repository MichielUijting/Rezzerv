#!/usr/bin/env python3
"""Native applicability, not native test evidence. Unknown or manual means full.

The exact workflow adapter is the only permitted execution projection:
adding this scheduling gate must not itself require an expensive native run
when every original execution step, input, trigger and other job is unchanged.
No general exemption for native workflow edits, source/test files or packages.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess

SHA = re.compile(r"[0-9a-f]{40}")
NATIVE_JOBS = {
    ".github/workflows/ios-inhuis-feasibility.yml": "preflight",
    ".github/workflows/android-inhuis-testapp.yml": "build-apk",
}
# Reviewed, explicit CI governance files: no native runtime/build/test inputs.
# A new, unclassified path is not automatically included.
GOVERNANCE_ONLY = frozenset({
    ".github/workflows/ios-runner-capacity-probe.yml",
    ".github/workflows/cbs-classification-authority.yml",
    ".github/workflows/draft-ci-targeted-router.yml",
    ".github/workflows/f7-full-regression-gate.yml",
    ".github/workflows/f7-pr-fast-regression-gate.yml",
    ".github/workflows/incremental-ci-carry-forward-validation.yml",
    ".github/workflows/pr253-full-frontend-regression.yml",
    ".github/workflows/tp-ci-02-kassa-shared-stack-postgresql-validation.yml",
    ".github/workflows/tp-ci-03-account-authorization-shared-stack-postgresql-validation.yml",
    ".github/workflows/tp-ci-04-inventory-shared-stack-postgresql-validation.yml",
    ".github/workflows/tp-ci-05-receipt-shared-stack-postgresql-validation.yml",
    ".github/workflows/tp-ci-07-core-p0-shared-stack-postgresql-validation.yml",
    "AGENTS.md",
    "docs/project/CHANGE-RISK-AND-TEST-LEVELS.md",
    "docs/project/CHATGPT-CODEX-WORKRULES.md",
    "docs/project/DEVELOPMENT-TEST-RELEASE.md",
    "quality/ci/draft_ci_workflow_inventory.json",
    "quality/ci/f7_full_regression_gate.json",
    "scripts/ci/draft_incremental_context.py",
    "scripts/ci/draft_workflow_router.py",
    "scripts/ci/f7_full_regression_gate.py",
    "scripts/ci/f7_pr_fast_regression_gate.py",
    "scripts/ci/frontend_regression_plan.py",
    "scripts/ci/incremental_carry_forward_selftest.py",
    "scripts/ci/native_ci_impact.py",
    "scripts/ci/report_pr_ci_cycle.py",
    "scripts/ci/shared_fullstack_plan.py",
    "scripts/ci/test_f7_full_regression_reuse.py",
    "scripts/ci/validate_draft_ci_workflow_inventory.py",
})
ADAPTER = """  impact:
    name: Decide native execution from exact candidate impact
    runs-on: ubuntu-latest
    timeout-minutes: 5
    outputs:
      required: ${{ steps.impact.outputs.required }}
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha || github.sha }}
          fetch-depth: 0
      - name: Validate native impact contract and candidate
        id: impact
        env:
          BASE_SHA: ${{ github.event.pull_request.base.sha || '' }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
        run: |
          set -euo pipefail
          python scripts/ci/native_ci_impact.py --self-test
          python scripts/ci/native_ci_impact.py --event "$GITHUB_EVENT_NAME" --base "$BASE_SHA" --head "$HEAD_SHA" --emit
      - name: Validate native source architecture when no runtime impact
        if: steps.impact.outputs.required == 'false'
        run: python quality/ci/validate_long_running_test_contracts.py
"""
ANDROID_STALE_GUARD = """      - name: Reject stale owner-command candidate before checkout
        working-directory: .
        env:
          REQUESTED_SHA: ${{ inputs.candidate_sha }}
          EVENT_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
        run: |
          set -euo pipefail
          if [[ -n "$REQUESTED_SHA" ]]; then
            [[ "$REQUESTED_SHA" =~ ^[0-9a-f]{40}$ ]]
            test "$REQUESTED_SHA" = "$EVENT_SHA"
          fi
"""
LEGACY_GATE = """    needs: impact
    if: needs.impact.outputs.required != 'false'
"""
GATE = """    needs: [impact, reuse-plan]
    if: needs.impact.outputs.required == 'true' && needs.reuse-plan.outputs.action == 'execute'
"""


# The iOS policy path must still run the same inexpensive preflight. It is
# deliberately distinct from the Android gate and is NOT projected away.
IOS_GATE = """    needs: [impact, reuse-plan]
    if: needs.impact.outputs.required == 'true' && (needs.reuse-plan.outputs.action == 'execute' || needs.reuse-plan.outputs.action == 'deferred')
"""


def execution_gate(job):
    return IOS_GATE if job == "preflight" else GATE


def git(*args):
    return subprocess.check_output(["git", *args], text=True, encoding="utf-8")


def read_at(ref, path):
    return git("show", f"{ref}:{path}")


def impact_adapter(job):
    if job == "build-apk":
        return ADAPTER.replace("    steps:\n", "    steps:\n" + ANDROID_STALE_GUARD, 1)
    return ADAPTER


def execution_projection(source, job):
    """Remove only the exact adapter and the exact gate at the known entry job."""
    original = "jobs:\n" + impact_adapter(job) + f"  {job}:\n" + execution_gate(job)
    if source.count(original) == 1:
        # Keep the new reuse gate in the projection: it is execution logic,
        # not a governance-only exemption. Workflow changes still require tests.
        return source.replace(original, f"jobs:\n  {job}:\n" + execution_gate(job), 1)
    legacy = "jobs:\n" + impact_adapter(job) + f"  {job}:\n" + LEGACY_GATE
    if source.count(legacy) == 1:
        return source.replace(legacy, f"jobs:\n  {job}:\n", 1)
    if "  impact:\n" in source or "needs: impact" in source:
        return None
    return source


def governance_only(paths, base, head, reader=read_at):
    if not paths:
        return False
    for path in paths:
        if path in NATIVE_JOBS:
            try:
                old = execution_projection(reader(base, path), NATIVE_JOBS[path])
                new = execution_projection(reader(head, path), NATIVE_JOBS[path])
            except (OSError, ValueError, subprocess.SubprocessError):
                return False
            if old is None or new is None or old != new:
                return False
        elif path not in GOVERNANCE_ONLY:
            return False
    return True


def decide(event, base, head):
    if event != "pull_request":
        return True, "manual_or_dispatched_full_contract"
    if not SHA.fullmatch(head or "") or git("rev-parse", "HEAD").strip() != head:
        raise ValueError("native impact checkout does not match exact candidate")
    if not SHA.fullmatch(base or "") or base == head:
        return True, "unknown_or_empty_base"
    try:
        # Never use a partial or unverified diff, or ignore deleted/renamed paths.
        subprocess.run(["git", "merge-base", "--is-ancestor", base, head], check=True,
                       capture_output=True)
        changed = [p for p in git("diff", "--name-only", "--no-renames", "-z", base, head).split("\0") if p]
        if governance_only(changed, base, head):
            return False, "complete_delta_reviewed_ci_governance_only"
    except (OSError, ValueError, subprocess.SubprocessError):
        return True, "impact_unverified_full_contract"
    return True, "runtime_test_or_unknown_impact_full_contract"


def self_test():
    for path, job in NATIVE_JOBS.items():
        source = Path(path).read_text(encoding="utf-8")
        anchor = "jobs:\n" + impact_adapter(job) + f"  {job}:\n" + execution_gate(job)
        assert source.count(anchor) == 1, (path, "missing or changed impact adapter")
        if job == "build-apk":
            assert source.index("Reject stale owner-command") < source.index("actions/checkout@v4")
            assert source.count(ANDROID_STALE_GUARD) == 2
        old = execution_projection(source, job)
        assert old is not None and old != source
        reader = lambda ref, _: source
        assert governance_only([path, "scripts/ci/draft_workflow_router.py"], "base", "head", reader)
        assert not governance_only([path], "base", "head",
                                   lambda ref, _: old if ref == "base" else source)
        assert not governance_only([path], "base", "head", lambda ref, _: old if ref == "base" else source+"\n# unreviewed execution change\n")
        assert not governance_only([path], "base", "head", lambda ref, _: old if ref == "base" else source.replace(execution_gate(job), "    if: false\n", 1))
    assert governance_only(["quality/ci/draft_ci_workflow_inventory.json"], "base", "head")
    for path in ("frontend/src/main.jsx", "backend/app/api/router.py",
                 "packaging/mobile-inhuis-app/package-lock.json",
                 "packaging/ios-inhuis-probe/fullstack/driver.js",
                 "frontend/tests/e2e/new.spec.js", "scripts/ci/unknown.py",
                 "quality/ci/long_running_test_contracts.json"):
        assert not governance_only(["scripts/ci/draft_workflow_router.py", path], "base", "head")
    assert not governance_only([], "base", "head")
    assert decide("workflow_dispatch", "", "")[0] is True
    print("NATIVE_IMPACT_SELF_TEST_GREEN")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--event", default="workflow_dispatch")
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--emit", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    required, reason = decide(args.event, args.base, args.head)
    value = str(required).lower()
    print(f"NATIVE_IMPACT_REQUIRED={value}")
    print(f"NATIVE_IMPACT_REASON={reason}")
    if not required:
        print("NATIVE_IMPACT_NOT_APPLICABLE_NO_NATIVE_TEST_PROOF")
    if args.emit:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            handle.write(f"required={value}\n")
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
                handle.write(f"## Native applicability\nRequired: {value}. Reason: {reason}. "
                             "Not applicable is not successful native test evidence.\n")


if __name__ == "__main__":
    main()

"""Pure, fail-closed policy for reusing authenticated CI evidence.

The workflow adapter MUST verify GitHub run metadata, checkout/base identity,
job conclusions and the proof artifact before constructing these records.
This module is a decision contract, not an evidence reader or workflow gate.
"""
from dataclasses import dataclass
from enum import Enum
import re


class Action(str, Enum):
    REUSE = "reuse"
    ATTACH = "attach"
    EXECUTE = "execute"
    BLOCK = "block"


@dataclass(frozen=True)
class Candidate:
    repository: str
    pull_request: int
    branch: str
    base_sha: str
    head_sha: str
    workflow: str
    contract_sha256: str

    def valid(self):
        return bool(
            self.repository and self.pull_request > 0 and self.branch
            and self.workflow.startswith(".github/workflows/")
            and re.fullmatch(r"[0-9a-f]{40}", self.base_sha)
            and re.fullmatch(r"[0-9a-f]{40}", self.head_sha)
            and _digest(self.contract_sha256)
        )


def _digest(value):
    return bool(re.fullmatch(r"[0-9a-f]{64}", value)) and value != "0" * 64


@dataclass(frozen=True)
class Run:
    candidate: Candidate
    run_id: int
    attempt: int
    status: str
    conclusion: str
    authenticated: bool
    artifact_verified: bool = False
    proof_sha256: str = ""
    passed_checks: frozenset[str] = frozenset()

    def complete(self, required):
        return (self.authenticated and self.status == "completed"
                and self.conclusion == "success" and self.artifact_verified
                and _digest(self.proof_sha256)
                and required <= self.passed_checks)


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str
    source: tuple[int, int] | None = None


def decide(candidate, required, runs, *, current_run_id=None,
           explicit_retry=False):
    """Choose one action; a latest authenticated failed run cannot be masked.

    Ignore the calling run itself when looking for prior evidence. A caller
    does not acquire a runner lock merely by calling this pure function; the
    adapter must serialize decisions/starts per candidate and authority.
    """
    required = frozenset(required)
    if not candidate.valid() or not required or "" in required:
        return Decision(Action.BLOCK, "invalid candidate or coverage contract")
    exact = [r for r in runs if r.authenticated and r.candidate == candidate
             and r.run_id != current_run_id]
    if any(r.run_id <= 0 or r.attempt <= 0 for r in exact):
        return Decision(Action.BLOCK, "invalid run identity")
    by_identity = {}
    for run in exact:
        key = (run.run_id, run.attempt)
        if key in by_identity and by_identity[key] != run:
            return Decision(Action.BLOCK, "conflicting authenticated metadata")
        by_identity[key] = run
    if not by_identity:
        return Decision(Action.EXECUTE, "no exact authenticated prior run")
    # Ignore obsolete attempts of each run, but never start against any
    # other current attempt that is still active, even if a newer run exists.
    latest_by_run = {}
    for key, run in sorted(by_identity.items()):
        latest_by_run[run.run_id] = run
    active = {"queued", "in_progress", "requested", "waiting", "pending"}
    for run in reversed(list(latest_by_run.values())):
        if run.status in active:
            return Decision(Action.ATTACH, "exact authority already active",
                            (run.run_id, run.attempt))
    key = max(by_identity)
    latest = by_identity[key]
    if latest.status != "completed":
        return Decision(Action.BLOCK, "unknown run status", key)
    if latest.conclusion != "success":
        if explicit_retry:
            return Decision(Action.EXECUTE, "explicit retry after non-green run", key)
        return Decision(Action.BLOCK, "latest exact run is not green", key)
    for run in reversed(list(latest_by_run.values())):
        if run.status != "completed" or run.conclusion != "success":
            break
        if run.complete(required):
            # Even an explicit retry cannot duplicate already complete proof.
            return Decision(Action.REUSE, "complete exact proof", (run.run_id, run.attempt))
    return Decision(Action.EXECUTE, "latest success lacks complete verified proof", key)


def permits_expensive_execution(decision):
    """A heavy runner must never start on REUSE, ATTACH or BLOCK."""
    return decision.action == Action.EXECUTE


def accepts_final_proof(decision, candidate, required, run, *, current_run_id):
    """Attach/reuse is not green until its exact source has full proof."""
    required = frozenset(required)
    if (not candidate.valid() or not required or run.candidate != candidate
            or run.run_id <= 0 or run.attempt <= 0 or not run.complete(required)):
        return False
    if decision.action in (Action.REUSE, Action.ATTACH):
        return (run.run_id, run.attempt) == decision.source
    if decision.action == Action.EXECUTE:
        return run.run_id == current_run_id
    return False


def verified_retained_artifact(run_id, head, attempt, origin, name, conclusion,
                               current_jobs, original_jobs, artifact):
    """Pure check of original execution timestamps and same-run artifact provenance."""
    if (type(origin) is not int or type(attempt) is not int
            or not 1 <= origin <= attempt):
        return False
    current = [j for j in current_jobs if j.get("name") == name]
    original = [j for j in original_jobs if j.get("name") == name]
    if len(current) != 1 or len(original) != 1:
        return False
    job, old = current[0], original[0]
    for item in (job, old):
        if (str(item.get("run_id")) != str(run_id) or item.get("head_sha") != head
                or item.get("conclusion") != conclusion or item.get("status") != "completed"
                or not isinstance(item.get("started_at"), str) or not item["started_at"]
                or not isinstance(item.get("completed_at"), str) or not item["completed_at"]
                or item["started_at"] > item["completed_at"]):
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


# Deliberately narrow: these are evidence readers, scheduling logic and their
# own contract tests/policy, not application builds, native execution inputs
# or functional test definitions. Extending this set requires a reviewed
# policy/contract amendment; no directory globs or workflow-YAML exception.
CI_PROOF_ONLY_PATHS = frozenset({
    "scripts/ci/native_exact_gate.py",
    "scripts/ci/exact_candidate_reuse.py",
    "quality/ci/test_native_exact_gate.py",
    "quality/ci/test_exact_candidate_reuse.py",
    "packaging/ios-inhuis-probe/fullstack/plan.py",
    "AGENTS.md",
    "docs/project/CHATGPT-CODEX-WORKRULES.md",
    "docs/project/CHANGE-RISK-AND-TEST-LEVELS.md",
    "docs/project/DEVELOPMENT-TEST-RELEASE.md",
})


def ci_proof_only_delta(comparison, source, target):
    """Return the exact eligible delta or None; a truncated compare is unsafe.

    Source and target must keep the same PR, repository, branch, base and
    workflow. GitHub's authenticated compare must prove ancestor relation and
    the complete changed-path set. Never infer eligibility from filenames
    supplied by a PR description or from a risk label.
    """
    if (not source.valid() or not target.valid() or source.head_sha == target.head_sha
            or (source.repository, source.pull_request, source.branch, source.base_sha, source.workflow)
            != (target.repository, target.pull_request, target.branch, target.base_sha, target.workflow)):
        return None
    if (comparison.get("status") != "ahead" or comparison.get("behind_by") != 0
            or type(comparison.get("ahead_by")) is not int or comparison["ahead_by"] < 1
            or (comparison.get("base_commit") or {}).get("sha") != source.head_sha
            or (comparison.get("merge_base_commit") or {}).get("sha") != source.head_sha):
        return None
    files = comparison.get("files")
    if not isinstance(files, list) or not 0 < len(files) < 300:
        return None
    paths = []
    for item in files:
        if (not isinstance(item, dict) or item.get("status") != "modified"
                or item.get("previous_filename") or item.get("filename") not in CI_PROOF_ONLY_PATHS):
            return None
        paths.append(item["filename"])
    return sorted(paths) if len(paths) == len(set(paths)) else None


def merged_source_delta(comparison, source, target):
    """Only proven whole-tree equality or existing reviewed proof-only edits.

    The API adapter separately authenticates the original merged PR, original
    execution and inclusion of its merge in the target base. Do not copy
    runtime, version, workflow, dependency or test changes across PRs.
    """
    if (not source.valid() or not target.valid()
            or source.pull_request == target.pull_request
            or source.repository != target.repository
            or source.workflow != target.workflow):
        return None
    if ((comparison.get("base_commit") or {}).get("sha") != source.head_sha
            or (comparison.get("merge_base_commit") or {}).get("sha") != source.head_sha
            or comparison.get("status") not in {"ahead", "identical"}
            or comparison.get("behind_by") != 0
            or type(comparison.get("ahead_by")) is not int
            or comparison["ahead_by"] < 0
            or (comparison["status"] == "identical") != (comparison["ahead_by"] == 0)):
        return None
    files = comparison.get("files")
    if not isinstance(files, list) or len(files) >= 300:
        return None
    if not files:
        return [] if source.contract_sha256 == target.contract_sha256 else None
    paths = []
    for item in files:
        if (not isinstance(item, dict) or item.get("status") != "modified"
                or item.get("previous_filename") or item.get("filename") not in CI_PROOF_ONLY_PATHS):
            return None
        paths.append(item["filename"])
    return sorted(paths) if len(paths) == len(set(paths)) else None

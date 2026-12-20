# Exact-candidate CI reuse — enforcement rollout
Status: Draft integration implemented; local adapter, source and workflow
contract tests are required before official GitHub verification of both
execute and reuse paths. Full coverage and existing F7 requirements remain.
CI-only, provisional test level L; no application release.

## Problem and acceptance criteria
PR 745 demonstrated a green Draft Android build (50642348523) and a second
Ready Android build (50653238141); similarly the six iOS groups ran in both
50650748327 and 50653236207. A scheduler optimization alone is insufficient:
the expensive jobs themselves must reject duplicate execution, and the final
acceptance gate must verify their proof rather than trust a skipped job.

* Use exactly the same repository, PR, branch, base SHA, tested head SHA,
  workflow and effective proof/coverage contract digest.
* Proven fully green coverage: reuse is mandatory; no second expensive job.
* Exact active authority: attach to it, never count it as green until terminal
  proof succeeds. Serialize the decision and job start to close races.
* Missing or incomplete evidence: execute required coverage; latest failed
  exact attempt blocks instead of masking the failure with an older green run.
  A deliberate targeted retry is allowed after failure, never for valid green proof.
* Changed candidate, base, workflow or coverage contract invalidates reuse.
* Final acceptance independently verifies the selected run and attempt,
  checkout, complete required checks and validated artifact evidence.
  No synthetic success, weakened coverage, or bypass of F7.

## Implementation stages
1. Implemented: establish the executable decision and acceptance contract and its regression
   tests in the existing long-running CI architecture audit (this commit).
2. Implemented: trusted GitHub evidence adapter for Android and iOS. Validate
   authentic run/job metadata, checkout and base, full coverage, artifact
   existence and verified digest, signing/version/checksum where applicable.
   Do not rely on an arbitrary PR-body marker or job name alone. Derive the
   contract identity from the effective workflow and test inputs. Bind evidence
   to the actual verified candidate when a dispatch ref differs.
3. Implemented: gate expensive jobs via a serialized candidate/authority decision; route
   reuse/attach to a lightweight proof verification job with appropriate
   permissions. Exclude the current run from the prior-run search.
4. Implemented locally; GitHub proof pending: independent executable workflow/acceptance checks, including
   forced failure for a duplicate heavy job after complete green evidence.
   Run positive, negative, retry, race, stale/expired proof and changed-base
   scenarios; prove that both native workflows honor the contract end to end.
5. Updated the existing long-running registry, iOS planner and release/test
   rules coherently, without weakening required exact-candidate coverage.
   All existing authorities and F7 remain required. Do not mark this PR Ready
   until integration and normal preflight evidence are complete.

## Operational details
The workflow-level concurrency key serializes each authority/branch/head; the
cheap decision job writes an attempt-specific context artifact. The always-run
terminal job reads that context and independently recomputes the decision,
checks GitHub run/attempt/job identity, official SHA-256 artifact digests
(including the downloaded Android APK checksum/ZIP and iOS group JSON),
and publishes its own attempt-specific receipt. Receipts point directly to
original full proof; no chains of synthetic success. Full iOS proof requires
all six actual groups, simulator launch, physical compile, backend startup,
common preflight and aggregate on the exact attempt. Partial Draft success
remains valid for Draft only. No PR-linked proof is claimed for a standalone
manual dispatch outside an open PR. For failure retry, use explicit
retry_failed or re-run all jobs; a partial attempt without its context
cannot be accepted as full proof. Expired artifacts invalidate reuse.
GitHub API errors fail closed, rather than silently scheduling duplicate work.

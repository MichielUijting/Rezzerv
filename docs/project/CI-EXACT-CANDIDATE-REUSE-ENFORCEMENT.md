# Exact-candidate CI reuse — enforcement rollout
Status: Draft implementation; the existing full-test requirements remain active
until the workflow adapters and independent final acceptance gate are wired and
verified. This change is CI-only, provisional test level L; no application release.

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
1. Establish the executable decision and acceptance contract and its regression
   tests in the existing long-running CI architecture audit (this commit).
2. Implement a trusted GitHub evidence adapter for Android and iOS. Validate
   authentic run/job metadata, checkout and base, full coverage, artifact
   existence and verified digest, signing/version/checksum where applicable.
   Do not rely on an arbitrary PR-body marker or job name alone. Derive the
   contract identity from the effective workflow and test inputs. Bind evidence
   to the actual verified candidate when a dispatch ref differs.
3. Gate expensive jobs via a serialized candidate/authority decision; route
   reuse/attach to a lightweight proof verification job with appropriate
   permissions. Exclude the current run from the prior-run search.
4. Implement independent executable workflow/acceptance checks, including
   forced failure for a duplicate heavy job after complete green evidence.
   Run positive, negative, retry, race, stale/expired proof and changed-base
   scenarios; prove that both native workflows honor the contract end to end.
5. Update the existing long-running registry, iOS planner and release/test
   rules coherently, without weakening required exact-candidate coverage.
   All existing authorities and F7 remain required. Do not mark this PR Ready
   until integration and normal preflight evidence are complete.

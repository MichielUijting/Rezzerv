"""Executable independent reuse contract, with Android and iOS scenarios."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/ci"))
from exact_candidate_reuse import (Action, Candidate, Run, decide,
                                  permits_expensive_execution, accepts_final_proof, ci_proof_only_delta)


class ExactCandidateReuseTest(unittest.TestCase):
    def setUp(self):
        self.candidate = Candidate("owner/repo", 745, "codex/task",
                                   "a"*40, "b"*40,
                                   ".github/workflows/android-inhuis-testapp.yml",
                                   "c"*64)
        self.required = frozenset({"checkout", "signed-apk", "version", "checksum"})
        self.green = Run(self.candidate, 10, 1, "completed", "success", True,
                         True, "d"*64, self.required)

    def choose(self, *runs, **kwargs):
        return decide(self.candidate, self.required, runs, **kwargs)

    def test_android_prior_success_mandates_reuse_even_with_retry(self):
        for retry in (False, True):
            d = self.choose(self.green, explicit_retry=retry)
            self.assertEqual(d.action, Action.REUSE)
            self.assertFalse(permits_expensive_execution(d))
            self.assertTrue(accepts_final_proof(d, self.candidate, self.required,
                                               self.green, current_run_id=11))

    def test_ios_all_six_groups_reuse_only_if_complete(self):
        self.candidate = replace(self.candidate,
                                 workflow=".github/workflows/ios-inhuis-feasibility.yml")
        self.required = frozenset({"native", "account", "shopping", "inventory",
                                   "kassa", "almost"})
        green = replace(self.green, candidate=self.candidate, passed_checks=self.required)
        d = self.choose(green)
        self.assertEqual(d.action, Action.REUSE)
        self.assertFalse(permits_expensive_execution(d))
        self.assertEqual(self.choose(replace(green, passed_checks=self.required-{"native"})).action,
                         Action.EXECUTE)

    def test_same_head_different_identity_cannot_reuse(self):
        for field, value in (("repository", "different/repo"), ("pull_request", 746),
                             ("branch", "other"), ("base_sha", "e"*40),
                             ("head_sha", "f"*40), ("workflow", ".github/workflows/other.yml"),
                             ("contract_sha256", "e"*64)):
            with self.subTest(field=field):
                other = replace(self.green, candidate=replace(self.candidate, **{field:value}))
                self.assertEqual(self.choose(other).action, Action.EXECUTE)

    def test_unverified_incomplete_or_expired_proof_never_green(self):
        for change in ({"authenticated":False}, {"artifact_verified":False},
                       {"proof_sha256":""}, {"proof_sha256":"0"*64},
                       {"passed_checks":self.required-{"checkout"}}):
            with self.subTest(change=change):
                invalid = replace(self.green, **change)
                self.assertEqual(self.choose(invalid).action, Action.EXECUTE)
                self.assertFalse(accepts_final_proof(self.choose(self.green), self.candidate,
                    self.required, invalid, current_run_id=11))

    def test_attach_active_and_never_treat_activity_as_green(self):
        active = replace(self.green, run_id=11, status="in_progress", conclusion="")
        d = self.choose(self.green, active, explicit_retry=True)
        self.assertEqual(d.action, Action.ATTACH)
        self.assertFalse(permits_expensive_execution(d))
        self.assertFalse(accepts_final_proof(d, self.candidate, self.required, active,
                                            current_run_id=12))
        self.assertFalse(accepts_final_proof(d, self.candidate, self.required, self.green,
                                            current_run_id=12))
        self.assertTrue(accepts_final_proof(d, self.candidate, self.required,
                        replace(active,status="completed", conclusion="success"), current_run_id=12))

    def test_active_older_run_prevents_duplicate_start(self):
        active = replace(self.green, run_id=9,status="queued",conclusion="")
        self.assertEqual(self.choose(active,self.green).action, Action.ATTACH)

    def test_latest_red_cannot_be_masked_by_prior_green(self):
        for conclusion in ("failure", "cancelled", "timed_out", "skipped"):
            red = replace(self.green, run_id=11, conclusion=conclusion)
            with self.subTest(conclusion=conclusion):
                d = self.choose(self.green, red)
                self.assertEqual(d.action, Action.BLOCK)
                self.assertFalse(permits_expensive_execution(d))
                self.assertEqual(self.choose(self.green, red, explicit_retry=True).action, Action.EXECUTE)

    def test_incomplete_green_receipt_does_not_duplicate_still_valid_origin(self):
        partial = replace(self.green, run_id=12, artifact_verified=False)
        self.assertEqual(self.choose(self.green,partial).source,(10,1))
        red = replace(self.green, run_id=11, conclusion="failure")
        self.assertEqual(self.choose(self.green,red,partial).action,Action.EXECUTE)

    def test_latest_attempt_controls_evidence(self):
        red = replace(self.green, attempt=2, conclusion="failure")
        self.assertEqual(self.choose(red, self.green).action, Action.BLOCK)
        self.assertEqual(self.choose(red, replace(self.green, attempt=3)).source, (10,3))

    def test_current_run_does_not_attach_to_itself(self):
        self.assertEqual(self.choose(self.green,current_run_id=10).action, Action.EXECUTE)

    def test_conflicting_records_fail_closed(self):
        self.assertEqual(self.choose(self.green,replace(self.green,conclusion="failure")).action,
                         Action.BLOCK)

    def test_invalid_identity_and_empty_coverage_block(self):
        self.assertEqual(decide(replace(self.candidate, head_sha="bad"),self.required,[]).action,
                         Action.BLOCK)
        self.assertEqual(decide(self.candidate,[],[]).action, Action.BLOCK)

    def test_ci_only_delta_is_narrow_and_ancestor_bound(self):
        target=replace(self.candidate,head_sha="e"*40,contract_sha256="f"*64)
        compare={"status":"ahead","behind_by":0,"ahead_by":2,
                 "base_commit":{"sha":self.candidate.head_sha},
                 "merge_base_commit":{"sha":self.candidate.head_sha},
                 "files":[{"filename":"scripts/ci/native_exact_gate.py","status":"modified"}]}
        self.assertEqual(ci_proof_only_delta(compare,self.candidate,target),
                         ["scripts/ci/native_exact_gate.py"])
        for path in ("frontend/src/main.jsx","backend/app/main.py",
                     "packaging/ios-inhuis-probe/fullstack/driver.js",
                     ".github/workflows/ios-inhuis-feasibility.yml",
                     "VERSION.txt","frontend/tests/native-ios-api-transport.contract.mjs",
                     "scripts/ci/unreviewed.py"):
            with self.subTest(path=path):
                self.assertIsNone(ci_proof_only_delta(compare|{"files":[
                    {"filename":path,"status":"modified"}]},self.candidate,target))
        for bad in ({"status":"diverged"},{"behind_by":1},{"ahead_by":0},
                    {"merge_base_commit":{"sha":"f"*40}},
                    {"files":compare["files"]*300},{"files":compare["files"]*2},
                    {"files":[{"filename":"scripts/ci/native_exact_gate.py","status":"renamed",
                               "previous_filename":"frontend/src/lib/other.js"}]}):
            self.assertIsNone(ci_proof_only_delta(compare|bad,self.candidate,target))
        for identity in ({"base_sha":"d"*40},{"branch":"other"},{"pull_request":746},
                         {"workflow":".github/workflows/ios-inhuis-feasibility.yml"}):
            self.assertIsNone(ci_proof_only_delta(compare,self.candidate,replace(target,**identity)))

    def test_fresh_execution_requires_current_exact_proof(self):
        d = self.choose()
        self.assertTrue(permits_expensive_execution(d))
        self.assertFalse(accepts_final_proof(d,self.candidate,self.required,self.green,current_run_id=11))
        self.assertTrue(accepts_final_proof(d,self.candidate,self.required,
                        replace(self.green,run_id=11),current_run_id=11))


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch
import io
import json
import zipfile
from plan import DRIVER, NATIVE, RUNNER, GROUPS, classify_delta, changed_driver_groups, previous_failures, batch_jobs, previous_jobs, shard_matrix, same_functional_runner

CODE = """async function run() {
 const shared = 1
 if (stage === 'initial') {
   await checkpoint('01-login')
 } else if (stage === 'shopping') {
   await click('shopping-input')
   await checkpoint('09-winkelen')
 } else if (stage === 'kassa-review') {
   await checkpoint('18-kassa-goedgekeurd')
 }
}
run().catch(console.error)
"""

class PlanContractTests(unittest.TestCase):
    def test_parallel_runner_planning(self):
        self.assertEqual(shard_matrix(["inventory", "kassa"])["include"],
                         [{"slot": 1, "groups": ["inventory"]},
                          {"slot": 2, "groups": ["kassa"]}])
        shards = shard_matrix(list(GROUPS))["include"]
        self.assertEqual(len(shards), 3)
        self.assertEqual(shards[0]["groups"], ["account", "almost"])
        self.assertEqual(shards[1]["groups"], ["shopping", "native"])
        self.assertEqual(shards[2]["groups"], ["inventory", "kassa"])
        self.assertEqual(classify_delta([".github/workflows/ios-inhuis-feasibility.yml"]), set())
        before = "echo shared\nrun_group() (\n  echo run\n)\n# Independent group failures\necho old"
        after = before.replace("echo old", "echo new")
        self.assertTrue(same_functional_runner(before, after))
        self.assertEqual(classify_delta([RUNNER], before_runner=before, after_runner=after), set())
        self.assertIsNone(classify_delta([RUNNER], before_runner=before,
                                        after_runner=after.replace("echo run", "echo changed")))

    def test_targeted_shopping(self):
        new = CODE.replace("shopping-input", "shopping-input-new")
        self.assertEqual(changed_driver_groups(CODE, new), {"shopping"})
        self.assertEqual(classify_delta([DRIVER], CODE, new), {"shopping"})

    def test_reviewed_app_modules_have_bounded_native_impact(self):
        self.assertEqual(classify_delta(["frontend/src/features/kassa/MobileKassa.jsx"]), {"kassa"})
        self.assertEqual(classify_delta(["frontend/src/features/onboarding/OnboardingPage.jsx"]), {"account"})
        self.assertEqual(classify_delta(["frontend/src/features/shopping/MobileShopping.jsx"]), {"shopping"})
        self.assertEqual(classify_delta(["frontend/src/features/almostOut/MobileAlmostOut.jsx"]), {"almost"})
        self.assertEqual(classify_delta(["frontend/src/features/articles/MobileArticlePage.jsx"]), {"inventory", "almost"})
        self.assertEqual(classify_delta(["backend/tests/p0_kassa_review_fixture.py"]), {"kassa"})
        self.assertEqual(classify_delta(["frontend/src/features/kassa/MobileKassa.jsx",
                                         "frontend/src/features/shopping/MobileShopping.jsx"]), {"kassa", "shopping"})
        self.assertIsNone(classify_delta(["frontend/src/features/kassa/NewUnsafePath.txt"]))
        self.assertIsNone(classify_delta(["backend/app/main.py"]))
        self.assertIsNone(classify_delta(["frontend/src/lib/authSession.js"]))

    def test_test_only_paths_have_no_native_group_impact(self):
        self.assertEqual(classify_delta(['packaging/ios-inhuis-probe/fullstack/test_safe_evidence.py']), set())
        self.assertEqual(classify_delta([DRIVER,'packaging/ios-inhuis-probe/fullstack/test_source_contracts.py'],CODE,CODE.replace('shopping-input','shopping-input-new')),{'shopping'})
        self.assertIsNone(classify_delta(['packaging/ios-inhuis-probe/fullstack/serve.py']))

    def test_shared_and_unknown_fail_closed(self):
        self.assertIsNone(changed_driver_groups(CODE, CODE.replace("shared = 1", "shared = 2")))
        self.assertIsNone(classify_delta(["frontend/src/App.jsx"]))
        self.assertIsNone(classify_delta([DRIVER,"fullstack/serve.py"], CODE, CODE))
        self.assertEqual(classify_delta([NATIVE]), {"native"})

    def test_stage_transition_change_fails_closed(self):
        self.assertIsNone(changed_driver_groups(CODE, CODE.replace("stage === 'shopping'", "stage === 'inventory'")))

    def test_previous_failure_union(self):
        jobs = [{"name":"Real Inhuis on iPhone simulator (isolated HTTPS) (account)", "conclusion":"failure"},
                {"name":"Real Inhuis on iPhone simulator (isolated HTTPS) (shopping)", "conclusion":"success"},
                {"name":"Cheap source, syntax and contract checks", "conclusion":"success"}]
        self.assertEqual(previous_failures(jobs), set(GROUPS)-{"shopping"})
        jobs += [{"name":f"independent group ({g})","conclusion":"success"} for g in GROUPS if g not in ("account","shopping")]
        self.assertEqual(previous_failures(jobs), {"account"})
        self.assertIsNone(previous_failures(None))
        self.assertIsNone(previous_failures([{"name":"Old monolithic iOS", "conclusion":"failure"}]))
        self.assertEqual(len(GROUPS), 6)


    def test_batch_artifact_exact_head_and_results(self):
        run={"id":1234,"head_sha":"a"*40}
        jobs=[{"name":"Real Inhuis on iPhone simulator (isolated HTTPS) - independent groups on one runner","conclusion":"failure"},
              {"name":"Cheap source, syntax and contract checks","conclusion":"success"},
              {"name":"simulator","conclusion":"skipped"}]
        summary={"head":run["head_sha"],"run_id":str(run["id"]),
                 "selected":["shopping","almost"],
                 "carried":[g for g in GROUPS if g not in ("shopping","almost")],
                 "results":{"shopping":{"exit_code":0},"almost":{"exit_code":1}}}
        def check(data):
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as archive:
                archive.writestr("group-results.json",json.dumps(data))
            with patch.dict("os.environ",{"GITHUB_REPOSITORY":"test/repo","GH_TOKEN":"synthetic"}), \
                 patch("plan.api",return_value={"artifacts":[{"id":1,"size_in_bytes":len(stream.getvalue())}]}), \
                 patch("plan.urlopen",return_value=io.BytesIO(stream.getvalue())):
                return batch_jobs(run,jobs)
        # Without source-run provenance a name-only carried result is unproven.
        self.assertEqual(previous_failures(check(summary)),set(GROUPS)-{"shopping"})
        self.assertIsNone(check(dict(summary,head="b"*40)))
        self.assertIsNone(check(dict(summary,carried=[])))
        self.assertIsNone(check(dict(summary,results={"shopping":{"exit_code":0},"almost":{"exit_code":0}})))

    def test_partial_shards_preserve_only_real_green_groups(self):
        from plan import partial_shard_jobs
        run = {"id": 123, "head_sha": "a"*40, "run_attempt": 1}
        jobs = [{"name": name, "conclusion": "success"} for name in (
            "Cheap source, syntax and contract checks",
            "Linux real backend repeated startup and API contract",
            "Source-fingerprinted unsigned HTTPS simulator app")]
        jobs += [{"name": "iPhone functional shard (1)", "conclusion": "failure"},
                 {"name": "iPhone functional shard (2)", "conclusion": "cancelled"}]
        data = {"head": run["head_sha"], "run_id": "123", "run_attempt": 1,
                "slot": 1, "selected": ["account", "almost"], "carried": [],
                "results": {"account": {"group":"account","exit_code":1},
                            "almost": {"group":"almost","exit_code":0}}}
        def check(value):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("group-results.json", json.dumps(value))
            with patch.dict("os.environ", {"GITHUB_REPOSITORY":"test/repo","GH_TOKEN":"synthetic"}), \
                 patch("plan.api", return_value={"artifacts":[{"name":"inhuis-ios-group-results-1",
                    "id":1,"size_in_bytes":len(stream.getvalue())}]}), \
                 patch("plan.urlopen", return_value=io.BytesIO(stream.getvalue())):
                return partial_shard_jobs(run, jobs)
        self.assertEqual(previous_failures(check(data)), set(GROUPS)-{"almost"})
        self.assertIsNone(check(dict(data, run_attempt=2)))
        self.assertIsNone(check(dict(data, head="b"*40)))
        self.assertIsNone(check(dict(data, carried=["shopping"])))

    def test_interrupted_third_shard_recovers_four_green_groups(self):
        run = {"id": 123, "head_sha": "a" * 40, "run_attempt": 1}
        jobs = [{"name": name, "conclusion": "success"} for name in (
            "Cheap source, syntax and contract checks",
            "Linux real backend repeated startup and API contract",
            "Source-fingerprinted unsigned HTTPS simulator app",
            "simulator", "Compile unsigned physical iPhone target (not installable)")]
        jobs += [{"name": "iPhone functional shard (1)", "conclusion": "success"},
                 {"name": "iPhone functional shard (2)", "conclusion": "success"},
                 {"name": "iPhone functional shard (3)", "conclusion": "cancelled"},
                 {"name": "Aggregate exact iPhone group evidence", "conclusion": "failure"}]
        blobs = {}
        records = []
        for slot, groups in ((1, ["account", "almost"]), (2, ["shopping", "native"])):
            data = {"head": run["head_sha"], "run_id": "123", "run_attempt": 1,
                    "slot": slot, "selected": groups, "carried": [],
                    "results": {g: {"group": g, "exit_code": 0} for g in groups}}
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("group-results.json", json.dumps(data))
            blobs[slot] = stream.getvalue()
            records.append({"name": f"inhuis-ios-group-results-{slot}", "id": slot,
                            "size_in_bytes": len(blobs[slot])})
        def download(request, **kwargs):
            return io.BytesIO(blobs[int(request.full_url.split("/")[-2])])
        with patch.dict("os.environ", {"GITHUB_REPOSITORY": "test/repo", "GH_TOKEN": "synthetic"}), \
             patch("plan.api", return_value={"artifacts": records}), \
             patch("plan.urlopen", side_effect=download):
            parsed = batch_jobs(run, jobs)
        self.assertEqual(previous_failures(parsed), {"inventory", "kassa"})
        self.assertEqual({j["name"] for j in parsed if j.get("proof")},
                         {"independent group (account)", "independent group (almost)",
                          "independent group (shopping)", "independent group (native)"})
        self.assertEqual(classify_delta(["packaging/ios-inhuis-probe/fullstack/plan.py",
            "frontend/tests/e2e/store-import-progress.frontend-regression.spec.js"]), set())
        self.assertIsNone(classify_delta(["frontend/src/features/storeConnections/ImportProgress.jsx"]))

    def test_latest_completed_ancestor_skips_cancelled_intermediate_head(self):
        older = {"id":88,"name":"Inhuis iOS isolated feasibility",
                 "path":".github/workflows/ios-inhuis-feasibility.yml@refs/pull/736/merge",
                 "head_sha":"a"*40,"status":"completed","created_at":"2026-11-29T22:00:00Z"}
        unrelated = {**older,"id":87,"head_sha":"f"*40,
                     "created_at":"2026-11-30T09:00:00Z"}
        expected_jobs = [{"name":"independent group ("+g+")",
                          "conclusion":"success"} for g in GROUPS]
        def fake_api(path, token):
            if "workflows/ios-inhuis-feasibility.yml/runs" in path:
                return {"workflow_runs":[unrelated, older]}
            return {"jobs":[{"name":"dummy"}]}
        def fake_git(*args):
            if args[:2]==("merge-base","--is-ancestor") and args[2]=="f"*40:
                raise __import__("subprocess").CalledProcessError(1,args)
            return ""
        with patch.dict("os.environ",{"GITHUB_REPOSITORY":"test/repo",
                 "GH_TOKEN":"dummy","GITHUB_HEAD_REF":"codex/test"}), \
             patch("plan.api",side_effect=fake_api), \
             patch("plan.git",side_effect=fake_git), \
             patch("plan.batch_jobs",return_value=expected_jobs):
            self.assertEqual(previous_jobs("b"*40), (expected_jobs,"a"*40))

    def test_previous_evidence_unknown_branch_fails_closed(self):
        with patch.dict("os.environ",{"GITHUB_REPOSITORY":"test/repo",
                 "GH_TOKEN":"dummy","GITHUB_HEAD_REF":"../../secrets"}):
            self.assertIsNone(previous_jobs("b"*40))

if __name__ == "__main__":
    unittest.main()

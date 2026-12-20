"""Integration-contract tests for GitHub evidence adapter and workflow guards."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/ci"))
import native_exact_gate as gate
from exact_candidate_reuse import Action,Candidate


def zip_bytes(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        for name,value in files.items():
            archive.writestr(name,value)
    return out.getvalue()


class FakeAPI:
    def __init__(self):
        self.repo="owner/repo"
        self.runs={}
        self.job_rows={}
        self.artifact_rows={}
        self.payloads={}
    def run(self,rid,attempt=None):
        return self.runs[rid,attempt or max(a for r,a in self.runs if r==rid)]
    def jobs(self,rid,attempt):
        return self.job_rows[rid,attempt]
    def artifacts(self,rid):
        return self.artifact_rows.get(rid,[])
    def zip(self,artifact,limit):
        data=self.payloads[artifact["id"]]
        gate.require(gate.sha(data)==gate.artifact_digest(artifact),"artifact ZIP digest mismatch")
        return zipfile.ZipFile(io.BytesIO(data))
    def collection(self,path,key):
        return [self.run(r) for r in sorted({r for r,a in self.runs})]
    def add(self,rid,name,files):
        payload=zip_bytes(files)
        aid=len(self.payloads)+100
        artifact={"id":aid,"name":name,"digest":"sha256:"+gate.sha(payload),
                  "expired":False,"workflow_run":{"id":rid}}
        self.artifact_rows.setdefault(rid,[]).append(artifact)
        self.payloads[aid]=payload
        return artifact


def job(name,steps=(),conclusion="success"):
    return {"name":name,"status":"completed","conclusion":conclusion,
            "steps":[{"name":step,"conclusion":"success"} for step in steps]}


class GateTest(unittest.TestCase):
    def setUp(self):
        self.c=Candidate("owner/repo",748,"codex/task","a"*40,"b"*40,
                         gate.ANDROID,"c"*64)
        self.api=FakeAPI()
    def add_run(self,rid,attempt=1,conclusion="success",status="completed",action="execute",candidate=None,source=None):
        c=candidate or self.c
        self.api.runs[rid,attempt]={"id":rid,"run_attempt":attempt,"head_sha":c.head_sha,
          "head_branch":c.branch,"path":c.workflow,"head_repository":{"full_name":c.repository},
          "repository":{"full_name":c.repository},"event":"workflow_dispatch",
          "status":status,"conclusion":conclusion}
        ctx={"candidate":gate.asdict(c),"run_id":rid,"attempt":attempt,"action":action,"source":source}
        self.api.add(rid,gate.context_name(attempt),{"context.json":json.dumps(ctx)})
        self.api.job_rows[rid,attempt]=[job(gate.PLAN,("Verify exact candidate and choose native action",)),
            job(gate.FINAL,("Verify original or reused native proof",))]
    def add_android(self,rid=10):
        self.add_run(rid)
        self.api.job_rows[rid,1].append(job("build-apk",gate.ANDROID_STEPS))
        apk=zip_bytes({"AndroidManifest.xml":"manifest","classes.dex":"dex"})
        artifact=self.api.add(rid,"inhuis-android-"+self.c.head_sha,
                              {"app-debug.apk":apk,"app-debug.apk.sha256":gate.sha(apk)+"  app-debug.apk\n"})
        evidence={artifact["name"]:[artifact["id"],gate.artifact_digest(artifact)]}
        proof={"candidate":gate.asdict(self.c),"run_id":rid,"attempt":1,
               "origin":[rid,1],"evidence":evidence}
        self.api.add(rid,gate.proof_name(1),{"proof.json":json.dumps(proof)})
        return artifact
    def choose(self,rid=20):
        return gate.decision(self.api,self.c,rid,1)[0]
    def test_android_original_full_proof_mandates_reuse(self):
        self.add_android()
        self.assertEqual(self.choose().action,Action.REUSE)
    def test_changed_base_no_reuse(self):
        self.add_android()
        self.c=gate.Candidate(**(gate.asdict(self.c)|{"base_sha":"d"*40}))
        self.assertEqual(self.choose().action,Action.EXECUTE)
    def test_expired_apk_forces_execution(self):
        self.add_android()["expired"]=True
        self.assertEqual(self.choose().action,Action.EXECUTE)
    def test_corrupted_apk_archive_fails_closed(self):
        a=self.add_android()
        self.api.payloads[a["id"]]=b"bad"
        with self.assertRaises(gate.EvidenceError):
            self.choose()
    def test_missing_signature_step_fails_closed(self):
        self.add_android()
        self.api.job_rows[10,1][-1]["steps"].pop()
        with self.assertRaises(gate.EvidenceError):
            self.choose()
    def test_latest_red_blocks_older_green(self):
        self.add_android()
        self.add_run(11,conclusion="failure")
        self.assertEqual(self.choose().action,Action.BLOCK)
    def test_active_is_attachment_not_success(self):
        self.add_run(10,status="in_progress",conclusion=None)
        self.assertEqual(self.choose().action,Action.ATTACH)
    def test_final_rejects_duplicate_heavy_execution(self):
        self.add_android()
        self.add_run(20,action="reuse",source=[10,1])
        needs={"reuse-plan":{"result":"success"},"build-apk":{"result":"success"}}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                with self.assertRaisesRegex(gate.EvidenceError,"duplicate expensive"):
                    gate.final(self.api,self.c,20,1,Path(temp)/"proof.json")
    def test_reuse_final_receipt_links_original(self):
        self.add_android()
        self.add_run(20,action="reuse",source=[10,1])
        needs={"reuse-plan":{"result":"success"},"build-apk":{"result":"skipped"}}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/"proof.json"
                gate.final(self.api,self.c,20,1,out)
                self.assertEqual(json.loads(out.read_text())["origin"],[10,1])
                self.api.add(20,gate.proof_name(1),{"proof.json":out.read_text()})
        self.assertEqual(self.choose(30).action,Action.REUSE)
    def test_queued_later_run_does_not_hide_green(self):
        self.add_android(30)
        self.assertEqual(self.choose(20).action,Action.REUSE)
    def test_ios_complete_current_attempt_vs_carried(self):
        self.c=gate.Candidate(**(gate.asdict(self.c)|{"workflow":gate.IOS}))
        self.add_run(10)
        names=["Cheap source, syntax and contract checks",
               "Linux real backend repeated startup and API contract",
               "Source-fingerprinted unsigned HTTPS simulator app","simulator",
               "Compile unsigned physical iPhone target (not installable)",
               *[f"iPhone functional shard ({i})" for i in (1,2,3)],
               "Aggregate exact iPhone group evidence"]
        steps={
          names[0]:("Fail early on syntax or contract violations","Check shared onboarding and platform dependency security before macOS"),
          "simulator":("Install and launch in an available iPhone simulator",),
          names[4]:("Compile for physical iPhone without code signing",),
          names[-1]:("Validate every runner and all original green attestations",)}
        self.api.job_rows[10,1]+=[job(n,steps.get(n,())) for n in names]
        summary={"schema_version":2,"head":self.c.head_sha,"run_id":"10","run_attempt":1,
                 "selected":sorted(gate.GROUPS),"carried":[],
                 "results":{g:{"exit_code":0} for g in gate.GROUPS},
                 "provenance":{g:{"head":self.c.head_sha,"run_id":"10","run_attempt":1} for g in gate.GROUPS}}
        self.api.add(10,"inhuis-ios-group-results",{"group-results.json":json.dumps(summary)})
        for name in ("inhuis-ios-simulator-","inhuis-ios-unsigned-device-"):
            self.api.add(10,name+self.c.head_sha,{"result.txt":"green"})
        evidence=gate.full_evidence(self.api,self.c,10,1)
        self.api.add(10,gate.proof_name(1),{"proof.json":json.dumps(
          {"candidate":gate.asdict(self.c),"run_id":10,"attempt":1,"origin":[10,1],"evidence":evidence})})
        self.assertEqual(self.choose().action,Action.REUSE)
        summary["carried"]=["native"]
        a=gate.artifact_for(self.api,10,"inhuis-ios-group-results")
        self.api.payloads[a["id"]]=zip_bytes({"group-results.json":json.dumps(summary)})
        a["digest"]="sha256:"+gate.sha(self.api.payloads[a["id"]])
        with self.assertRaises(gate.EvidenceError):
            self.choose()


class WiringTest(unittest.TestCase):
    def test_mandatory_direct_validation_runs_independent_contract(self):
        workflow=(ROOT/".github/workflows/incremental-ci-carry-forward-validation.yml").read_text()
        self.assertIn("types: [opened, reopened, synchronize, ready_for_review]",workflow)
        self.assertIn("          python quality/ci/validate_long_running_test_contracts.py",workflow)

    def test_both_workflows_guard_heavy_and_always_verify(self):
        for workflow,entry,heavy in ((gate.ANDROID,"build-apk",["build-apk"]),
            (gate.IOS,"preflight",["preflight","backend-startup","simulator","device-compile",
                                  "native-app","native-fullstack","aggregate-ios-proof"])):
            with self.subTest(workflow=workflow):
                s=(ROOT/workflow).read_text()
                self.assertIn("cancel-in-progress: false",s)
                self.assertIn("github.event.pull_request.head.ref || github.ref_name",s)
                self.assertIn("github.event.pull_request.head.sha || github.sha",s)
                self.assertIn(f"  {entry}:\n    needs: [impact, reuse-plan]\n"
                              "    if: needs.impact.outputs.required == 'true' && needs.reuse-plan.outputs.action == 'execute'",s)
                self.assertIn("  native-proof:\n    name: Independently verify exact native authority\n"
                              f"    needs: [impact, reuse-plan, {', '.join(heavy)}]\n    if: always()",s)
                self.assertIn(f"native_exact_gate.py plan --workflow {workflow}",s)
                self.assertIn(f"native_exact_gate.py final --workflow {workflow}",s)
                self.assertIn("inhuis-native-context-attempt-${{ github.run_attempt }}",s)
                self.assertIn("inhuis-native-proof-attempt-${{ github.run_attempt }}",s)
                self.assertIn("if-no-files-found: error",s)


if __name__=="__main__":
    unittest.main()

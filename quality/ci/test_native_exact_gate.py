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
        self.responses={}
    def get(self,path):
        if path.startswith("pulls/") and path not in self.responses:
            return {"body":""}
        return self.responses[path]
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
        artifact = self.api.add(10,"inhuis-ios-group-results",{"group-results.json":json.dumps(summary)})
        gate.find_job(self.api.jobs(10,1),gate.AGGREGATE_JOB).update(
            run_id=10,head_sha=self.c.head_sha,run_attempt=1,
            started_at="2026-12-20T12:00:00Z",completed_at="2026-12-20T12:02:00Z")
        artifact.update(workflow_run={"id":10,"head_sha":self.c.head_sha},
                        created_at="2026-12-20T12:01:00Z")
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

    def add_ios_retry(self):
        """Actual failed-job-only retry: plan and slot 1 retained, 2/3 fresh."""
        self.c=gate.Candidate(**(gate.asdict(self.c)|{"workflow":gate.IOS}))
        self.add_run(10,conclusion="failure")
        self.add_run(10,attempt=2)
        self.api.artifact_rows[10]=[a for a in self.api.artifacts(10)
                                    if a["name"]!=gate.context_name(2)]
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
        self.api.job_rows[10,2]+=[job(n,steps.get(n,())) for n in names]
        def provenance(j,attempt,day):
            j.update(run_id=10,head_sha=self.c.head_sha,run_attempt=attempt,
                     started_at=f"2026-12-{day:02d}T12:00:00Z",
                     completed_at=f"2026-12-{day:02d}T12:02:00Z")
        def mark_artifact(a,day):
            a.update(workflow_run={"id":10,"head_sha":self.c.head_sha},
                     created_at=f"2026-12-{day:02d}T12:01:00Z")
        for attempt in (1,2):
            provenance(gate.find_job(self.api.jobs(10,attempt),gate.PLAN),attempt,20)
        mark_artifact(gate.artifact_for(self.api,10,gate.context_name(1)),20)
        summary={"schema_version":2,"head":self.c.head_sha,"run_id":"10","run_attempt":2,
                 "selected":sorted(gate.GROUPS),"carried":[],"results":{},"provenance":{}}
        for slot,groups in enumerate((("account","almost"),("shopping","native"),
                                      ("inventory","kassa")),1):
            origin=1 if slot==1 else 2
            name=f"iPhone functional shard ({slot})"
            latest=gate.find_job(self.api.jobs(10,2),name)
            provenance(latest,2,19+origin)
            if origin==1:
                old=job(name)
                provenance(old,1,20)
                self.api.job_rows[10,1].append(old)
            results={g:{"group":g,"exit_code":0} for g in groups}
            shard={"head":self.c.head_sha,"run_id":"10","run_attempt":origin,
                   "slot":slot,"selected":list(groups),"carried":[],"results":results}
            a=self.api.add(10,f"inhuis-ios-group-results-{slot}",{"group-results.json":json.dumps(shard)})
            mark_artifact(a,19+origin)
            summary["results"].update(results)
            summary["provenance"].update({g:{"head":self.c.head_sha,
                      "run_id":"10","run_attempt":origin} for g in groups})
        artifact = self.api.add(10,"inhuis-ios-group-results",{"group-results.json":json.dumps(summary)})
        provenance(gate.find_job(self.api.jobs(10,2),gate.AGGREGATE_JOB),2,21)
        mark_artifact(artifact,21)
        for name in ("inhuis-ios-simulator-","inhuis-ios-unsigned-device-"):
            self.api.add(10,name+self.c.head_sha,{"result.txt":"green"})
        return summary

    def add_second_aggregate(self, rerun=True):
        """One original aggregate and a retry or a retained copy, same exact run."""
        summary = self.add_ios_retry()
        # Copy the second attempt to a third; no new native execution.
        import copy
        self.api.runs[10,3] = copy.deepcopy(self.api.runs[10,2])
        self.api.runs[10,3]["run_attempt"] = 3
        self.api.job_rows[10,3] = copy.deepcopy(self.api.jobs(10,2))
        for row in self.api.jobs(10,3):
            if "run_attempt" in row:
                row["run_attempt"] = 3
        if rerun:
            summary = dict(summary,run_attempt=3)
            gate.find_job(self.api.jobs(10,3),gate.AGGREGATE_JOB).update(
                started_at="2026-12-22T12:00:00Z",completed_at="2026-12-22T12:02:00Z")
            a=self.api.add(10,gate.AGGREGATE_NAME,{"group-results.json":json.dumps(summary)})
            a.update(workflow_run={"id":10,"head_sha":self.c.head_sha},
                     created_at="2026-12-22T12:01:00Z")
        return summary

    def test_historical_failed_aggregate_does_not_block_authenticated_retry(self):
        self.add_second_aggregate()
        self.api.runs[10,2]["conclusion"]="failure"
        old=gate.find_job(self.api.jobs(10,2),gate.AGGREGATE_JOB)
        old["conclusion"]="failure"
        old["steps"][0]["conclusion"]="failure"
        # The old artifact is still present, but not accepted as green.
        summary,artifact=gate.ios_aggregate_artifact(self.api,self.c,10,3)
        self.assertEqual(summary["run_attempt"],3)
        self.assertEqual(gate.full_evidence(self.api,self.c,10,3)[gate.AGGREGATE_NAME][0],artifact["id"])

    def add_composite_ios(self):
        self.ci_source_candidate(gate.IOS)
        def mark(rid, name, steps=(), conclusion="success"):
            row=job(name,steps,conclusion)
            row.update(run_id=rid,run_attempt=1,head_sha=self.c.head_sha,
                       started_at="2026-12-20T12:00:00Z",completed_at="2026-12-20T12:02:00Z")
            self.api.job_rows[rid,1].append(row)
            return row
        def art(rid,name,data):
            a=self.api.add(rid,name,data)
            a.update(workflow_run={"id":rid,"head_sha":self.c.head_sha},
                     created_at="2026-12-20T12:01:00Z")
            return a
        for rid in (10,11):
            self.add_run(rid,conclusion="cancelled" if rid==10 else "success")
            gate.find_job(self.api.jobs(rid,1),gate.PLAN).update(
                run_id=rid,run_attempt=1,head_sha=self.c.head_sha,
                started_at="2026-12-20T12:00:00Z",completed_at="2026-12-20T12:02:00Z")
            gate.artifact_for(self.api,rid,gate.context_name(1)).update(
                workflow_run={"id":rid,"head_sha":self.c.head_sha},created_at="2026-12-20T12:01:00Z")
            mark(rid,"Cheap source, syntax and contract checks",
                 ("Fail early on syntax or contract violations",
                  "Check shared onboarding and platform dependency security before macOS"))
            mark(rid,"Linux real backend repeated startup and API contract")
            mark(rid,"Source-fingerprinted unsigned HTTPS simulator app")
            mark(rid,gate.IOS_DEPENDENCIES_JOB,
                 (gate.IOS_DEPENDENCIES_STEP,gate.IOS_POSTGRES_STEP,gate.IOS_MACOS_STARTUP_STEP))
        origins,results={},{}
        for slot,g in enumerate(gate.IOS_GROUP_ORDER,1):
            rid=10 if slot<=2 else 11
            mark(rid,f"iPhone functional shard ({slot})",(gate.IOS_GROUP_STEP,gate.IOS_GROUP_UPLOAD))
            result={"group":g,"exit_code":0}
            data={"head":self.c.head_sha,"run_id":str(rid),"run_attempt":1,
                  "slot":slot,"selected":[g],"carried":[],"results":{g:result}}
            art(rid,f"inhuis-ios-group-results-{slot}",{"group-results.json":json.dumps(data)})
            origins[g]={"head":self.c.head_sha,"run_id":str(rid),"run_attempt":1}
            if rid==11:
                results[g]=result
        mark(10,"simulator",("Install and launch in an available iPhone simulator",))
        art(10,"inhuis-ios-simulator-"+self.c.head_sha,{"result.txt":"green"})
        mark(11,"Compile unsigned physical iPhone target (not installable)",
             ("Compile for physical iPhone without code signing",))
        art(11,"inhuis-ios-unsigned-device-"+self.c.head_sha,{"result.txt":"green"})
        mark(11,gate.AGGREGATE_JOB,(gate.AGGREGATE_STEP,))
        summary={"schema_version":3,"head":self.c.head_sha,"run_id":"11","run_attempt":1,
                 "selected":list(gate.IOS_GROUP_ORDER[2:]),"carried":list(gate.IOS_GROUP_ORDER[:2]),
                 "results":results,"provenance":origins}
        a=art(11,gate.AGGREGATE_NAME,{"group-results.json":json.dumps(summary)})
        return summary,a

    def test_composite_same_candidate_has_all_original_group_and_build_artifacts(self):
        summary,a=self.add_composite_ios()
        evidence=gate.full_evidence(self.api,self.c,11,1)
        self.assertEqual(len(evidence),9)  # six shards, two builds, green aggregate
        self.assertEqual(sum("/10/1/" in k for k in evidence),3)
        proof={"candidate":gate.asdict(self.c),"run_id":11,"attempt":1,
               "origin":[11,1],"evidence":evidence}
        self.api.add(11,gate.proof_name(1),{"proof.json":json.dumps(proof)})
        self.assertEqual(self.choose(20).action,Action.REUSE)
        gate.artifact_for(self.api,10,"inhuis-ios-group-results-1")["expired"]=True
        with self.assertRaises(gate.EvidenceError):
            self.choose(20)

    def test_composite_rejects_cross_head_missing_or_superseded_green(self):
        for case in ("foreign","missing","newer-red","bad-digest","red-dependency","missing-context"):
            with self.subTest(case=case):
                self.setUp()
                summary,a=self.add_composite_ios()
                if case=="foreign":
                    summary["provenance"]["account"]["head"]="f"*40
                elif case=="missing":
                    summary["provenance"].pop("shopping")
                elif case=="newer-red":
                    self.api.job_rows[11,1].append(job("iPhone functional shard (1)",conclusion="failure"))
                elif case=="bad-digest":
                    artifact=gate.artifact_for(self.api,10,"inhuis-ios-group-results-1")
                    self.api.payloads[artifact["id"]]=b"bad"
                elif case=="red-dependency":
                    gate.find_job(self.api.jobs(10,1),gate.IOS_DEPENDENCIES_JOB)["conclusion"]="failure"
                else:
                    gate.artifact_for(self.api,10,gate.context_name(1))["expired"]=True
                self.api.payloads[a["id"]]=zip_bytes({"group-results.json":json.dumps(summary)})
                a["digest"]="sha256:"+gate.sha(self.api.payloads[a["id"]])
                with self.assertRaises(gate.EvidenceError):
                    gate.full_evidence(self.api,self.c,11,1)

    def test_composite_draft_final_publishes_reusable_complete_receipt(self):
        self.add_composite_ios()
        needs={key:{"result":"success"} for key in ("reuse-plan","preflight",
               "backend-startup","device-compile","native-app","native-dependencies","native-fullstack",
               "aggregate-ios-proof")}
        needs["simulator"]={"result":"skipped"}
        needs["preflight"]["outputs"]={"groups":json.dumps(gate.IOS_GROUP_ORDER[2:]),
                                      "device":"true","simulator":"false"}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs),
                                         "NATIVE_DRAFT":"true","NATIVE_RETRY_FAILED":"true"}):
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/"proof.json"
                gate.final(self.api,self.c,11,1,out)
                self.assertEqual(len(json.loads(out.read_text())["evidence"]),9)
                self.api.add(11,gate.proof_name(1),{"proof.json":out.read_text()})
        self.assertEqual(self.choose(20).action,Action.REUSE)

    def test_composite_later_actual_red_cannot_be_masked_by_receipt(self):
        self.add_composite_ios()
        self.add_run(12,conclusion="failure")
        self.api.job_rows[12,1].append(job("iPhone functional shard (1)",conclusion="failure"))
        with self.assertRaisesRegex(gate.EvidenceError,"newer exact iOS execution"):
            gate.full_evidence(self.api,self.c,11,1)

    def test_composite_ci_only_delta_reverifies_old_partial_without_receipt(self):
        self.add_composite_ios()
        source=self.c
        # The old verifier could not publish a receipt for complete cross-run
        # original coverage. The updated verifier independently checks it.
        target=self.register_ci_delta(source,["scripts/ci/native_exact_gate.py",
                                              "quality/ci/test_native_exact_gate.py"])
        d,_,proofs=gate.decision(self.api,target,20,1)
        self.assertEqual(d.action,Action.REUSE)
        self.assertEqual(d.source,(11,1))
        self.assertEqual(len(proofs[d.source]["evidence"]),9)

    def test_select_latest_authenticated_aggregate_not_artifact_order(self):
        self.add_second_aggregate()
        self.api.artifact_rows[10].reverse()
        summary,a=gate.ios_aggregate_artifact(self.api,self.c,10,3)
        self.assertEqual(summary["run_attempt"],3)
        self.assertEqual(gate.full_evidence(self.api,self.c,10,3)[gate.AGGREGATE_NAME][0],a["id"])

    def test_retained_aggregate_accepted_after_only_device_or_simulator_retry(self):
        self.add_second_aggregate(rerun=False)
        summary,a=gate.ios_aggregate_artifact(self.api,self.c,10,3)
        self.assertEqual(summary["run_attempt"],2)
        self.assertEqual(gate.full_evidence(self.api,self.c,10,3)[gate.AGGREGATE_NAME][0],a["id"])

    def test_same_attempt_duplicate_aggregate_is_rejected(self):
        summary=self.add_second_aggregate()
        a=self.api.add(10,gate.AGGREGATE_NAME,{"group-results.json":json.dumps(summary)})
        a.update(workflow_run={"id":10,"head_sha":self.c.head_sha},
                 created_at="2026-12-22T12:01:00Z")
        with self.assertRaisesRegex(gate.EvidenceError,"same attempt"):
            gate.ios_aggregate_artifact(self.api,self.c,10,3)

    def test_wrong_aggregate_creation_window_or_reexecuted_job_rejected(self):
        self.add_second_aggregate(rerun=False)
        gate.find_job(self.api.jobs(10,3),gate.AGGREGATE_JOB).update(
            started_at="2026-12-22T12:00:00Z",completed_at="2026-12-22T12:02:00Z")
        with self.assertRaisesRegex(gate.EvidenceError,"does not match selected original"):
            gate.ios_aggregate_artifact(self.api,self.c,10,3)

    def test_foreign_or_untrusted_aggregate_is_not_silently_ignored(self):
        self.add_second_aggregate()
        a=next(x for x in self.api.artifacts(10) if x["name"]==gate.AGGREGATE_NAME)
        a["workflow_run"]["head_sha"]="a"*40
        with self.assertRaisesRegex(gate.EvidenceError,"unverified original iOS aggregate"):
            gate.ios_aggregate_artifact(self.api,self.c,10,3)

    def test_targeted_retry_final_and_later_ready_reuse_without_new_heavy_jobs(self):
        self.add_ios_retry()
        self.assertEqual(gate.read_context(self.api,self.c,10,2)["attempt"],1)
        self.api.job_rows[10,2].append(job(gate.IOS_DEPENDENCIES_JOB, (gate.IOS_DEPENDENCIES_STEP, gate.IOS_POSTGRES_STEP, gate.IOS_MACOS_STARTUP_STEP)))
        needs={key:{"result":"success"} for key in ("reuse-plan","preflight",
               "backend-startup","simulator","device-compile","native-app","native-dependencies","native-fullstack",
               "aggregate-ios-proof")}
        needs["preflight"]["outputs"]={"groups":json.dumps(sorted(gate.GROUPS)),
                                      "device":"true","simulator":"true"}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/"proof.json"
                gate.final(self.api,self.c,10,2,out)
                proof=json.loads(out.read_text())
                self.assertEqual(proof["origin"],[10,2])
                self.assertIn("inhuis-ios-group-results-1",proof["evidence"])
                self.api.add(10,gate.proof_name(2),{"proof.json":out.read_text()})
        self.assertEqual(self.choose().action,Action.REUSE)
        self.assertEqual(self.choose().source,(10,2))

    def test_red_macos_dependency_gate_cannot_be_original_proof(self):
        self.add_ios_retry()
        with self.assertRaisesRegex(gate.EvidenceError, "required job not green"):
            gate.full_evidence(self.api,self.c,10,2,require_macos_dependencies=True)
        dependency = job(gate.IOS_DEPENDENCIES_JOB, (gate.IOS_DEPENDENCIES_STEP,))
        self.api.job_rows[10,2].append(dependency)
        with self.assertRaisesRegex(gate.EvidenceError, "required step not green"):
            gate.full_evidence(self.api,self.c,10,2,require_macos_dependencies=True)
        dependency["steps"].append({"name": gate.IOS_POSTGRES_STEP, "conclusion": "success"})
        with self.assertRaisesRegex(gate.EvidenceError, "required step not green: Prove real backend startup"):
            gate.full_evidence(self.api,self.c,10,2,require_macos_dependencies=True)
        dependency["steps"].append({"name": gate.IOS_MACOS_STARTUP_STEP, "conclusion": "failure"})
        with self.assertRaisesRegex(gate.EvidenceError, "required step not green: Prove real backend startup"):
            gate.full_evidence(self.api,self.c,10,2)
        dependency["conclusion"] = "failure"
        with self.assertRaisesRegex(gate.EvidenceError, "required job not green"):
            gate.full_evidence(self.api,self.c,10,2)

    def test_retained_context_rejects_reexecuted_planner(self):
        self.add_ios_retry()
        gate.find_job(self.api.jobs(10,2),gate.PLAN)["started_at"]="2026-12-21T12:00:00Z"
        with self.assertRaisesRegex(gate.EvidenceError,"unverified retained planning"):
            gate.read_context(self.api,self.c,10,2)

    def test_retained_context_rejects_other_candidate(self):
        self.add_ios_retry()
        a=gate.artifact_for(self.api,10,gate.context_name(1))
        a["workflow_run"]["head_sha"]="f"*40
        with self.assertRaisesRegex(gate.EvidenceError,"unverified retained planning"):
            gate.read_context(self.api,self.c,10,2)

    def test_retained_shard_rejects_reexecution_or_red_original(self):
        self.add_ios_retry()
        j=gate.find_job(self.api.jobs(10,2),"iPhone functional shard (1)")
        j["started_at"]="2026-12-21T12:00:00Z"
        with self.assertRaisesRegex(gate.EvidenceError,"unverified original iOS shard"):
            gate.full_evidence(self.api,self.c,10,2)
        j["started_at"]="2026-12-20T12:00:00Z"
        gate.find_job(self.api.jobs(10,1),"iPhone functional shard (1)")["conclusion"]="failure"
        with self.assertRaisesRegex(gate.EvidenceError,"unverified original iOS shard"):
            gate.full_evidence(self.api,self.c,10,2)

    def test_retained_shard_rejects_missing_expired_or_foreign_artifact(self):
        self.add_ios_retry()
        a=gate.artifact_for(self.api,10,"inhuis-ios-group-results-1")
        a["expired"]=True
        with self.assertRaisesRegex(gate.EvidenceError,"missing original iOS shard"):
            gate.full_evidence(self.api,self.c,10,2)
        a["expired"]=False
        a["workflow_run"]["head_sha"]="f"*40
        with self.assertRaisesRegex(gate.EvidenceError,"unverified original iOS shard"):
            gate.full_evidence(self.api,self.c,10,2)

    def register_ci_delta(self, source, paths=None):
        target=gate.Candidate(**(gate.asdict(source)|{"head_sha":"e"*40,"contract_sha256":"d"*64}))
        self.api.responses[f"git/commits/{source.head_sha}"]={
            "sha":source.head_sha,"tree":{"sha":"a"*40}}
        self.api.responses[f"compare/{source.head_sha}...{target.head_sha}"]={
            "status":"ahead","ahead_by":2,"behind_by":0,
            "base_commit":{"sha":source.head_sha},"merge_base_commit":{"sha":source.head_sha},
            "files":[{"filename":name,"status":"modified"} for name in
                     (paths or ["scripts/ci/native_exact_gate.py","AGENTS.md"])]}
        self.c=target
        return target

    def ci_source_candidate(self, workflow=gate.ANDROID):
        self.c=gate.Candidate(**(gate.asdict(self.c)|{"workflow":workflow,
            "contract_sha256":gate.sha(("native-exact-v1\n"+"a"*40+"\n"+workflow).encode())}))
        return self.c

    def merged_fixture(self):
        source = self.ci_source_candidate()
        self.add_android()
        target = gate.Candidate(**(gate.asdict(source) | {"pull_request": 760,
                    "branch": "codex/new", "base_sha": "f"*40, "head_sha": "e"*40,
                    "contract_sha256": "d"*64}))
        merge = "9"*40
        self.api.responses[f"pulls/{source.pull_request}"] = {
            "number": source.pull_request, "state": "closed", "merged": True,
            "merge_commit_sha": merge,
            "head": {"sha": source.head_sha, "ref": source.branch,
                     "repo": {"full_name": source.repository}},
            "base": {"repo": {"full_name": source.repository}}}
        self.api.responses[f"pulls/{target.pull_request}"] = {
            "body": "NATIVE_MERGED_SOURCE_ANDROID: 10"}
        self.api.responses[f"git/commits/{source.head_sha}"] = {
            "sha": source.head_sha, "tree": {"sha": "a"*40}}
        def compare(head, files):
            return {"status": "ahead", "ahead_by": 2, "behind_by": 0,
                    "base_commit": {"sha": head}, "merge_base_commit": {"sha": head},
                    "files": files}
        self.api.responses[f"compare/{merge}...{target.base_sha}"] = compare(merge, [])
        self.api.responses[f"compare/{source.head_sha}...{target.head_sha}"] = compare(
            source.head_sha, [{"filename": "AGENTS.md", "status": "modified"}])
        self.c = target
        return source, target

    def test_merged_source_independent_receipt_and_exact_reuse(self):
        source, target = self.merged_fixture()
        proof = gate.merged_prior_proof(self.api, target, 20)
        self.assertEqual(proof["reuse_scope"], "merged-source")
        self.assertEqual(proof["origin"], [10, 1])
        self.assertEqual(self.choose().action, Action.REUSE)
        self.add_run(20, action="reuse", source=[10, 1])
        needs = {"reuse-plan": {"result": "success"}, "build-apk": {"result": "skipped"}}
        with patch.dict(gate.os.environ, {"NATIVE_NEEDS": json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                out = Path(temp)/"proof.json"
                gate.final(self.api, target, 20, 1, out)
                self.api.add(20, gate.proof_name(1), {"proof.json":out.read_text()})
        self.assertEqual(self.choose(30).action, Action.REUSE)
        self.assertEqual(self.choose(30).source, (20, 1))

    def test_merged_source_rejects_runtime_version_and_workflow_changes(self):
        source, target = self.merged_fixture()
        delta = self.api.responses[f"compare/{source.head_sha}...{target.head_sha}"]
        for path in ("version.json", "frontend/src/App.jsx", gate.ANDROID,
                     "packaging/ios-inhuis-probe/fullstack/driver.js"):
            with self.subTest(path=path):
                delta["files"] = [{"filename":path, "status":"modified"}]
                with self.assertRaises(gate.EvidenceError):
                    gate.merged_prior_proof(self.api, target, 20)

    def test_merged_source_rejects_open_pr_and_red_or_expired_evidence(self):
        source, target = self.merged_fixture()
        pr = self.api.responses[f"pulls/{source.pull_request}"]
        pr["merged"] = False
        with self.assertRaises(gate.EvidenceError):
            gate.merged_prior_proof(self.api, target, 20)
        pr["merged"] = True
        self.api.runs[10,1]["conclusion"] = "failure"
        with self.assertRaises(gate.EvidenceError):
            gate.merged_prior_proof(self.api, target, 20)
        self.api.runs[10,1]["conclusion"] = "success"
        gate.artifact_for(self.api, 10, "inhuis-android-"+source.head_sha)["expired"] = True
        with self.assertRaises(gate.EvidenceError):
            gate.merged_prior_proof(self.api, target, 20)

    def test_atomic_group_artifacts_all_required(self):
        summary = self.add_ios_retry()
        # Replace v2 shards by v3, keeping original plan/build proof and two attempts.
        self.api.artifact_rows[10] = [a for a in self.api.artifacts(10)
              if not a["name"].startswith("inhuis-ios-group-results")]
        for attempt in (1, 2):
            self.api.job_rows[10,attempt] = [j for j in self.api.jobs(10,attempt)
                  if not j["name"].startswith("iPhone functional shard")]
        summary.update(schema_version=3, results={}, provenance={})
        for slot, group in enumerate(gate.IOS_GROUP_ORDER, 1):
            origin = 1 if slot == 1 else 2
            name = f"iPhone functional shard ({slot})"
            day = 19 + origin
            result = {group: {"group":group,"exit_code":0}}
            for attempt in ([1,2] if origin==1 else [2]):
                row = job(name)
                row.update(run_id=10,head_sha=self.c.head_sha,run_attempt=attempt,
                           started_at=f"2026-12-{day}T12:00:00Z",
                           completed_at=f"2026-12-{day}T12:02:00Z")
                self.api.job_rows[10,attempt].append(row)
            shard = {"head":self.c.head_sha,"run_id":"10","run_attempt":origin,
                      "slot":slot,"selected":[group],"carried":[],"results":result}
            a = self.api.add(10,f"inhuis-ios-group-results-{slot}",
                             {"group-results.json":json.dumps(shard)})
            a.update(workflow_run={"id":10,"head_sha":self.c.head_sha},
                     created_at=f"2026-12-{day}T12:01:00Z")
            summary["results"].update(result)
            summary["provenance"][group] = {"head":self.c.head_sha,"run_id":"10","run_attempt":origin}
        a = self.api.add(10,gate.AGGREGATE_NAME,{"group-results.json":json.dumps(summary)})
        a.update(workflow_run={"id":10,"head_sha":self.c.head_sha},
                 created_at="2026-12-21T12:01:00Z")
        proof = gate.full_evidence(self.api,self.c,10,2)
        self.assertEqual(len([k for k in proof if k.startswith("inhuis-ios-group-results-")]),6)
        gate.artifact_for(self.api,10,"inhuis-ios-group-results-6")["expired"]=True
        with self.assertRaises(gate.EvidenceError):
            gate.full_evidence(self.api,self.c,10,2)

    def test_ci_delta_android_original_proof_survives_and_ready_reuses_receipt(self):
        source=self.ci_source_candidate()
        self.add_android()
        target=self.register_ci_delta(source)
        d,records,proofs=gate.decision(self.api,target,20,1)
        self.assertEqual(d.action,Action.REUSE)
        self.assertEqual(d.source,(10,1))
        self.assertEqual(proofs[d.source]["source_candidate"],gate.asdict(source))
        self.assertEqual(records,[])
        self.add_run(20,action="reuse",source=[10,1])
        needs={"reuse-plan":{"result":"success"},"build-apk":{"result":"skipped"}}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/"proof.json"
                gate.final(self.api,target,20,1,out)
                receipt=json.loads(out.read_text())
                self.assertEqual(receipt["candidate"],gate.asdict(target))
                self.assertEqual(receipt["origin"],[10,1])
                self.api.add(20,gate.proof_name(1),{"proof.json":out.read_text()})
        self.assertEqual(self.choose(30).action,Action.REUSE)
        self.assertEqual(self.choose(30).source,(20,1))

    def test_ci_delta_recovers_ios_failed_verifier_after_all_six_groups_green(self):
        source=self.ci_source_candidate(gate.IOS)
        self.add_ios_retry()
        self.api.runs[10,2]["conclusion"]="failure"
        final=gate.find_job(self.api.jobs(10,2),gate.FINAL)
        final["conclusion"]="failure"
        final["steps"][0]["conclusion"]="failure"
        target=self.register_ci_delta(source)
        d,_,proofs=gate.decision(self.api,target,20,1)
        self.assertEqual(d.action,Action.REUSE)
        self.assertEqual(d.source,(10,2))
        self.assertIn("inhuis-ios-group-results-1",proofs[d.source]["evidence"])
        self.assertEqual(self.api.run(10)["conclusion"],"failure")
        self.add_run(20,action="reuse",source=[10,2])
        needs={key:{"result":"skipped"} for key in ("preflight","backend-startup",
            "simulator","device-compile","native-app","native-dependencies","native-fullstack","aggregate-ios-proof")}
        needs["reuse-plan"]={"result":"success"}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/"proof.json"
                gate.final(self.api,target,20,1,out)
                self.api.add(20,gate.proof_name(1),{"proof.json":out.read_text()})
        self.assertEqual(self.choose(30).action,Action.REUSE)
        # Missing original data invalidates even a later green receipt.
        gate.artifact_for(self.api,10,"inhuis-ios-group-results-1")["expired"]=True
        with self.assertRaises(gate.EvidenceError):
            self.choose(30)

    def test_ci_delta_recovers_multiple_aggregate_attempts_after_verifier_failure(self):
        source=self.ci_source_candidate(gate.IOS)
        self.add_second_aggregate()
        self.api.runs[10,3]["conclusion"]="failure"
        final=gate.find_job(self.api.jobs(10,3),gate.FINAL)
        final["conclusion"]="failure"
        final["steps"][0]["conclusion"]="failure"
        target=self.register_ci_delta(source,["scripts/ci/native_exact_gate.py",
                                              "quality/ci/test_native_exact_gate.py"])
        d,_,proofs=gate.decision(self.api,target,20,1)
        self.assertEqual(d.action,Action.REUSE)
        self.assertEqual(d.source,(10,3))
        self.assertEqual(len([a for a in self.api.artifacts(10)
                             if a["name"]==gate.AGGREGATE_NAME]),2)
        self.assertEqual(len(proofs[d.source]["evidence"]),6)
        self.assertEqual(self.api.run(10)["conclusion"],"failure")
        self.add_run(20,action="reuse",source=[10,3])
        needs={key:{"result":"skipped"} for key in ("preflight","backend-startup",
            "simulator","device-compile","native-app","native-dependencies","native-fullstack","aggregate-ios-proof")}
        needs["reuse-plan"]={"result":"success"}
        with patch.dict(gate.os.environ,{"NATIVE_NEEDS":json.dumps(needs)}):
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/"proof.json"
                gate.final(self.api,target,20,1,out)
                receipt=json.loads(out.read_text())
                self.assertEqual(receipt["origin"],[10,3])
                self.api.add(20,gate.proof_name(1),{"proof.json":out.read_text()})
        self.assertEqual(self.choose(30).action,Action.REUSE)

    def test_ci_delta_refuses_runtime_change_or_other_workflow_change(self):
        source=self.ci_source_candidate()
        self.add_android()
        target=self.register_ci_delta(source,["frontend/src/main.jsx"])
        self.assertEqual(gate.decision(self.api,target,20,1)[0].action,Action.EXECUTE)
        self.register_ci_delta(source,[".github/workflows/android-inhuis-testapp.yml"])
        self.assertEqual(self.choose().action,Action.EXECUTE)

    def test_ci_delta_source_missing_artifact_blocks_instead_of_claiming_green(self):
        source=self.ci_source_candidate()
        a=self.add_android()
        self.register_ci_delta(source)
        a["expired"]=True
        with self.assertRaises(gate.EvidenceError):
            self.choose()

    def test_ci_delta_refuses_red_functional_shard_even_if_aggregate_green(self):
        source=self.ci_source_candidate(gate.IOS)
        self.add_ios_retry()
        self.api.runs[10,2]["conclusion"]="failure"
        final=gate.find_job(self.api.jobs(10,2),gate.FINAL)
        final["conclusion"]="failure"
        final["steps"][0]["conclusion"]="failure"
        gate.find_job(self.api.jobs(10,2),"iPhone functional shard (3)")["conclusion"]="failure"
        self.register_ci_delta(source)
        with self.assertRaisesRegex(gate.EvidenceError,"non-verifier failure"):
            self.choose()

    def test_current_exact_failure_cannot_be_masked_by_ci_equivalent_ancestor(self):
        source=self.ci_source_candidate()
        self.add_android()
        self.register_ci_delta(source)
        self.add_run(20,conclusion="failure")
        self.assertEqual(self.choose(30).action,Action.BLOCK)

    def test_ci_reverification_only_marker_never_starts_heavy_without_proof(self):
        target=self.c
        self.api.responses[f"pulls/{target.pull_request}"]={
            "body":"NATIVE_CI_REVERIFY_ONLY_SHA: "+target.head_sha}
        self.assertEqual(self.choose().action,Action.BLOCK)

    def test_explicit_retry_of_failed_light_verification_keeps_ancestor_proof(self):
        source=self.ci_source_candidate()
        self.add_android()
        self.register_ci_delta(source)
        self.add_run(20,conclusion="failure",action="reuse",source=[10,1])
        self.assertEqual(self.choose(30).action,Action.BLOCK)
        with patch.dict(gate.os.environ,{"NATIVE_RETRY_FAILED":"true"}):
            self.assertEqual(self.choose(30).action,Action.REUSE)
            self.assertEqual(self.choose(30).source,(10,1))

    def test_ci_delta_requires_original_base_identity(self):
        source=self.ci_source_candidate()
        self.add_android()
        self.register_ci_delta(source)
        self.c=gate.Candidate(**(gate.asdict(self.c)|{"base_sha":"f"*40}))
        with self.assertRaisesRegex(gate.EvidenceError,"authenticated context"):
            self.choose()

    def test_ci_only_repair_does_not_invalidate_draft_group_inputs(self):
        sys.path.insert(0,str(ROOT/"packaging/ios-inhuis-probe/fullstack"))
        try:
            from plan import classify_delta
            self.assertEqual(classify_delta([
                "scripts/ci/native_exact_gate.py","scripts/ci/exact_candidate_reuse.py",
                "quality/ci/test_native_exact_gate.py",
                "docs/project/CHANGE-RISK-AND-TEST-LEVELS.md",
                "packaging/ios-inhuis-probe/fullstack/plan.py"]),set())
            self.assertIsNone(classify_delta(["frontend/src/main.jsx"]))
        finally:
            sys.path.pop(0)

    def test_retained_shard_rejects_conflicting_attempt(self):
        summary=self.add_ios_retry()
        summary["provenance"]["native"]["run_attempt"]=1
        a=gate.artifact_for(self.api,10,"inhuis-ios-group-results")
        self.api.payloads[a["id"]]=zip_bytes({"group-results.json":json.dumps(summary)})
        a["digest"]="sha256:"+gate.sha(self.api.payloads[a["id"]])
        with self.assertRaisesRegex(gate.EvidenceError,"contradicts aggregate"):
            gate.full_evidence(self.api,self.c,10,2)


class WiringTest(unittest.TestCase):
    def test_mandatory_direct_validation_runs_independent_contract(self):
        workflow=(ROOT/".github/workflows/incremental-ci-carry-forward-validation.yml").read_text()
        self.assertIn("types: [opened, reopened, synchronize, ready_for_review]",workflow)
        self.assertIn("          python quality/ci/validate_long_running_test_contracts.py",workflow)

    def test_both_workflows_guard_heavy_and_always_verify(self):
        for workflow,entry,heavy in ((gate.ANDROID,"build-apk",["build-apk"]),
            (gate.IOS,"preflight",["preflight","backend-startup","simulator","device-compile",
                                  "native-app","native-dependencies","native-fullstack","aggregate-ios-proof"])):
            with self.subTest(workflow=workflow):
                s=(ROOT/workflow).read_text()
                self.assertIn("cancel-in-progress: false",s)
                self.assertIn("github.event.pull_request.head.ref || github.ref_name",s)
                self.assertIn("github.event.pull_request.head.sha || github.sha",s)
                predicate = "needs.reuse-plan.outputs.action == 'execute'"
                if workflow == gate.IOS:
                    predicate = "(" + predicate + " || needs.reuse-plan.outputs.action == 'deferred')"
                self.assertIn(f"  {entry}:\n    needs: [impact, reuse-plan]\n"
                              f"    if: needs.impact.outputs.required == 'true' && {predicate}\n",s)
                self.assertIn("  native-proof:\n    name: Independently verify exact native authority\n"
                              f"    needs: [impact, reuse-plan, {', '.join(heavy)}]\n    if: always()",s)
                self.assertIn(f"native_exact_gate.py plan --workflow {workflow}",s)
                self.assertIn(f"native_exact_gate.py final --workflow {workflow}",s)
                self.assertIn("inhuis-native-context-attempt-${{ github.run_attempt }}",s)
                self.assertIn("inhuis-native-proof-attempt-${{ github.run_attempt }}",s)
                self.assertIn("if-no-files-found: error",s)


if __name__=="__main__":
    unittest.main()

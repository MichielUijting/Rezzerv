#!/usr/bin/env python3
"""Pure fail-closed self-tests for incremental CI carry-forward planning."""
from __future__ import annotations

from frontend_regression_plan import classify_incremental_files, failed_spec_summary, isolated_shared_spec, pr253_spec_paths, safe_failed_spec_repair
from shared_fullstack_plan import select_authority_plan, cumulative_group_proof
from unittest.mock import patch
from types import SimpleNamespace
import os
import json
import re
import urllib.request
import urllib.error
from email.message import Message
from pathlib import Path
import draft_incremental_context as context
import shared_fullstack_plan as shared
from draft_incremental_context import encode_context, parse_context, source_matches, is_iterative_dispatch, PREFIX


def test_fully_carried_shared_runs():
    """PR764: a green plan-only hop must not hide an older actual authority."""
    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "quality/ci/f7_pr_fast_regression_gate.json").read_text())
    base, old, newer, head = (ch * 40 for ch in "abcd")
    for cluster in cfg["clusters"]:
        workflow = cluster["workflow_file"]
        keys = json.loads((root / cluster["manifest"]).read_text())["authorities"]
        source = (root / workflow).read_text()
        job_names = re.findall(r"(?m)^    name: (.+)$", source)
        selector = re.findall(r"(?m)^      - name: (Select .* with incremental carry-forward)$", source)[0]
        assert len(job_names) == 2, workflow
        step = {"name": selector, "status": "completed", "conclusion": "success",
                "started_at": "2026-12-27T22:37:54Z", "completed_at": "2026-12-27T22:37:56Z"}
        plan = {"id": 20, "name": job_names[0], "status": "completed", "conclusion": "success",
                "steps": [step]}
        runner = {"id": 21, "name": job_names[1], "status": "completed",
                  "conclusion": "skipped", "steps": []}
        carried = {"id": 2, "event": "workflow_dispatch", "status": "completed",
                   "conclusion": "success", "head_sha": newer, "actor": {"login": context.BOT},
                   "display_title": PREFIX + encode_context(764, base, old, newer, 123)}
        lines = ["DRAFT_INCREMENTAL_CONTEXT_VERIFIED=764",
                 "SHARED_FULLSTACK_PLAN_REASON=synchronize_incremental_prior_green",
                 *(key.upper() + "=false" for key in keys), "ANY=false"]
        log = "\n".join("2026-12-27T22:37:56.100Z " + row for row in lines + lines[2:])
        with patch.object(context, "jobs_for_run", return_value=[plan, runner]), \
             patch.object(context, "_job_log", return_value=log):
            assert context.shared_authority_results("owner/repo", carried, "token", workflow, keys) == {
                key: "skipped" for key in keys}, workflow

        # A skip is never a success. The only reusable proof must be original
        # actual authority steps at the earlier SHA, with unchanged dependencies.
        original = dict(carried, id=1, head_sha=old)
        gate = next(line.strip().removeprefix("- name: ") for line in source.splitlines()
                    if line.strip().startswith("- name: Enforce ") and "shared-stack gate" in line)
        genuine = {"id": 10, "steps": [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name, _ in context.shared_steps(workflow, keys).values()] +
            [{"name": gate, "status": "completed", "conclusion": "success"}]}
        with patch.object(context, "jobs_for_run", side_effect=lambda repo, run, token:
                          [plan, runner] if run["id"] == 2 else [genuine]), \
             patch.object(context, "_job_log", return_value=log), \
             patch.object(shared, "_run", return_value=SimpleNamespace(
                 returncode=0, stdout=newer+"\n"+old+"\n")), \
             patch.object(shared, "_changed_files", return_value=["docs/note.md"]):
            with patch.object(shared, "source_runs", side_effect=[[carried], [original]]):
                proof, forced = cumulative_group_proof("owner/repo", workflow, base, newer,
                    head, "764", "task", "token", keys)
                assert proof == {key: {"sha": old, "run_id": 1} for key in keys} and not forced
            with patch.object(shared, "source_runs", side_effect=[[carried], []]):
                proof, _ = cumulative_group_proof("owner/repo", workflow, base, newer,
                    head, "764", "task", "token", keys)
                assert not proof
            with patch.object(shared, "source_runs", side_effect=[[carried], [original]]), \
                 patch.object(shared, "_changed_files", return_value=["scripts/ci/unknown_probe.py"]):
                proof, forced = cumulative_group_proof("owner/repo", workflow, base, newer,
                    head, "764", "task", "token", keys)
                assert not proof and forced == set(keys)
            # A mapped change forces the impacted group even through a valid
            # plan-only hop; an invalid newer hop must block all older proof.
            affected = next(iter(keys))
            changed_path = next(path for path in keys[affected]["paths"]
                                if path.endswith(".fullstack.spec.js"))
            with patch.object(shared, "source_runs", side_effect=[[carried], [original]]), \
                 patch.object(shared, "_changed_files", return_value=[changed_path]):
                proof, forced = cumulative_group_proof("owner/repo", workflow, base, newer,
                    head, "764", "task", "token", keys)
                assert affected in forced and affected not in proof
            with patch.object(shared, "source_runs", side_effect=[[carried], [original]]) as sources, \
                 patch.object(context, "_job_log", return_value="missing evidence"):
                proof, forced = cumulative_group_proof("owner/repo", workflow, base, newer,
                    head, "764", "task", "token", keys)
                assert not proof and forced == set(keys) and sources.call_count == 1

        bad_logs = [log.replace("ANY=false", "ANY=true"),
                    log.replace("DRAFT_INCREMENTAL_CONTEXT_VERIFIED=764", "DRAFT_INCREMENTAL_CONTEXT_VERIFIED=765"),
                    log.replace("SHARED_FULLSTACK_PLAN_REASON=synchronize_incremental_prior_green", ""),
                    log.replace(next(iter(keys)).upper()+"=false", ""),
                    log + "\n2026-12-27T22:37:56.200Z ANY=true",
                    log.replace("22:37:56.100Z", "22:37:53.100Z"),
                    "2026-12-27T22:37:56.100Z grep -Fx 'ANY=false' plan.log"]
        for bad in bad_logs:
            with patch.object(context, "jobs_for_run", return_value=[plan, runner]), \
                 patch.object(context, "_job_log", return_value=bad):
                assert not context.shared_authority_results("owner/repo", carried, "token", workflow, keys)
        for bad_run in (dict(carried, conclusion="failure"), dict(carried, status="in_progress"),
                        dict(carried, actor={"login": "human"}), dict(carried, display_title="Manual"),
                        dict(carried, head_sha=head)):
            with patch.object(context, "jobs_for_run", return_value=[plan, runner]), \
                 patch.object(context, "_job_log", return_value=log):
                assert not context.shared_authority_results("owner/repo", bad_run, "token", workflow, keys)
        for bad_jobs in ([plan], [dict(plan, conclusion="failure"), runner],
                         [plan, dict(runner, conclusion="cancelled")],
                         [plan, dict(runner, steps=[step])], [plan, dict(runner, steps=None)],
                         [plan, runner, runner],
                         [dict(plan, steps=[dict(step, conclusion="skipped")]), runner]):
            with patch.object(context, "jobs_for_run", return_value=bad_jobs), \
                 patch.object(context, "_job_log", return_value=log):
                assert not context.shared_authority_results("owner/repo", carried, "token", workflow, keys)
        with patch.object(context, "jobs_for_run", return_value=[plan, runner]), \
             patch.object(context, "_job_log", side_effect=OSError("unavailable")):
            assert not context.shared_authority_results("owner/repo", carried, "token", workflow, keys)


def main() -> int:
    test_fully_carried_shared_runs()
    workflow_patterns = ["frontend/src/**", "frontend/tests/e2e/**", "frontend/tests/*.contract.mjs", "frontend/package.json"]
    assert classify_incremental_files(
        ["frontend/tests/mobile-ui-conformity.contract.mjs"],
        workflow_patterns,
    )[0] == "contracts"
    assert classify_incremental_files(["docs/readme.md"], workflow_patterns)[0] == "reuse"
    assert classify_incremental_files(["frontend/src/App.jsx"], workflow_patterns)[0] == "full"
    assert classify_incremental_files(["frontend/tests/not-a-contract.txt"], workflow_patterns)[0] == "full"

    # Real dependency maps: unrelated fullstack entrypoint is not PR253.
    kassa_spec = "frontend/tests/e2e/f6-kassa-review-controlled-5xx.fullstack.spec.js"
    pr253_spec = "frontend/tests/e2e/store-import-progress.frontend-regression.spec.js"
    assert isolated_shared_spec(kassa_spec)
    assert not isolated_shared_spec(pr253_spec)
    assert not isolated_shared_spec("frontend/tests/e2e/unknown.fullstack.spec.js")
    assert pr253_spec in pr253_spec_paths()
    assert classify_incremental_files([kassa_spec], workflow_patterns)[0] == "reuse"
    assert classify_incremental_files([pr253_spec], workflow_patterns)[0] == "full"
    assert safe_failed_spec_repair([pr253_spec], [pr253_spec.removeprefix("frontend/")])
    assert not safe_failed_spec_repair(["frontend/src/App.jsx"], [pr253_spec.removeprefix("frontend/")])
    assert not safe_failed_spec_repair([kassa_spec], [kassa_spec.removeprefix("frontend/")])
    with patch("frontend_regression_plan.pr253_spec_paths", return_value=None):
        assert not isolated_shared_spec(kassa_spec)
        assert classify_incremental_files([kassa_spec], workflow_patterns)[0] == "full"

    # Python redirect handling with real Request objects and synthetic signed URL.
    # No live credential is ever sent to the storage host.
    handler = context.EvidenceLogRedirect()
    request = urllib.request.Request("https://api.github.com/repos/owner/repo/actions/jobs/42/logs",
                                    headers={"Authorization": "Bearer synthetic", "Cookie": "fake"})
    request.add_unredirected_header("Proxy-Authorization", "synthetic")
    redirected = handler.redirect_request(request, None, 302, "Found", Message(),
                                          "https://example.blob.core.windows.net/signed?sig=fake")
    assert not {"authorization", "cookie", "proxy-authorization"} & {
        name.lower() for name, _ in redirected.header_items()}
    try:
        handler.redirect_request(request, None, 302, "Found", Message(), "http://example.test/log")
    except ValueError:
        pass
    else:
        raise AssertionError("insecure log redirect accepted")
    opener = SimpleNamespace(open=lambda req, **kwargs: (_ for _ in ()).throw(
        urllib.error.HTTPError(req.full_url, 401, "synthetic", {}, None)))
    with patch.object(urllib.request, "build_opener", return_value=opener), patch("builtins.print") as log:
        try:
            context._job_log("owner/repo", 42, "synthetic")
        except urllib.error.HTTPError:
            pass
        else:
            raise AssertionError("HTTP failure did not fail closed")
        log.assert_called_with("DRAFT_INCREMENTAL_JOB_LOG_FALLBACK=42:HTTP_401")

    authorities = {
        "alpha": {"paths": ["frontend/src/alpha/**", "scripts/ci/shared_fullstack_plan.py"]},
        "beta": {"paths": ["backend/beta/**", "scripts/ci/shared_fullstack_plan.py"]},
    }
    complete = ["frontend/src/alpha/a.jsx", "backend/beta/service.py"]
    plan, carried, unmapped = select_authority_plan(
        authorities,
        complete,
        ["frontend/src/alpha/a.jsx"],
        prior_green=True,
    )
    assert plan == {"alpha": True, "beta": False}
    assert carried == ["beta"]
    assert unmapped == []

    plan, carried, unmapped = select_authority_plan(
        authorities,
        complete,
        ["docs/note.md"],
        prior_green=True,
    )
    assert plan == {"alpha": False, "beta": False}
    assert set(carried) == {"alpha", "beta"}
    assert unmapped == []

    plan, carried, unmapped = select_authority_plan(
        authorities,
        complete,
        ["frontend/src/unmapped/file.jsx"],
        prior_green=True,
    )
    assert plan == {"alpha": True, "beta": True}
    assert carried == []
    assert unmapped == ["frontend/src/unmapped/file.jsx"]

    plan, carried, unmapped = select_authority_plan(
        authorities,
        complete,
        ["docs/note.md"],
        prior_green=False,
    )
    assert plan == {"alpha": True, "beta": True}
    assert carried == []
    assert unmapped == []

    plan, carried, unmapped = select_authority_plan(
        authorities,
        ["frontend/src/unmapped/file.jsx"],
        ["frontend/src/unmapped/file.jsx"],
        prior_green=True,
    )
    assert plan == {"alpha": True, "beta": True}
    assert carried == []
    assert unmapped == ["frontend/src/unmapped/file.jsx"]

    # Only actually proven authority groups may be carried forward.
    plan, carried, _ = select_authority_plan(authorities, complete, ["docs/note.md"],
                                           prior_green=True, proven_authorities={"alpha"})
    assert plan == {"alpha": False, "beta": True} and carried == ["alpha"]
    a, b, c = "a"*40, "b"*40, "c"*40
    ctx = encode_context(123, a, b, c, 1234)
    assert parse_context(ctx)["before"] == b
    assert not encode_context(123, a, c, c, 1234)
    run = {"event": "workflow_dispatch", "display_title": PREFIX + ctx,
           "head_sha": c, "head_branch": "task", "head_repository": {"full_name": "owner/repo"},
           "actor": {"login": "github-actions[bot]"}, "status": "completed"}
    identity = dict(repo="owner/repo", pr="123", base=a, branch="task", sha=c)
    assert is_iterative_dispatch(run) and source_matches(run, **identity)
    for field, value in (("pr","124"), ("base",b), ("branch","other"), ("sha",b), ("repo","other/repo")):
        assert not source_matches(run, **dict(identity, **{field:value}))
    assert not source_matches(dict(run, actor={"login":"human"}), **identity)
    assert not source_matches(dict(run, display_title="Manual"), **identity)
    # The five real shared-workflow output guards map every group exactly.
    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "quality/ci/f7_pr_fast_regression_gate.json").read_text())
    for cluster in cfg["clusters"]:
        keys = json.loads((root / cluster["manifest"]).read_text())["authorities"]
        workflow = cluster["workflow_file"]
        names = context.shared_steps(workflow, keys)
        assert set(names) == set(keys), cluster
        aliases = context.shared_outcome_keys(workflow, names)
        assert set(aliases) == set(keys), cluster
        if "p0_platform_authority" in keys:
            assert aliases["p0_platform_authority"] == "platform"
        # Replay the red-workflow boundary, including GitHub's continue-on-error
        # success conclusion for the failed step. The final gate's actual log
        # is the authority, not the step conclusion or overall run color.
        failed = "p0_platform_authority" if "p0_platform_authority" in keys else list(keys)[-1]
        outcomes = {key: ("failure" if key == failed else "success") for key in keys}
        gate_name = next(line.strip().removeprefix("- name: ") for line in
                         (root / workflow).read_text().splitlines()
                         if line.strip().startswith("- name: Enforce ") and "shared-stack gate" in line)
        gate_step = {"name": gate_name, "status": "completed", "conclusion": "failure",
                     "started_at": "2026-12-09T12:00:00Z", "completed_at": "2026-12-09T12:00:02Z"}
        job = {"id": 42, "steps": [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name, _ in names.values()] + [gate_step]}
        log = "\n".join(f"2026-12-09T12:00:01.100Z run_{aliases[key]}=true outcome_{aliases[key]}={outcome}"
                        for key, outcome in outcomes.items())
        red_run = dict(run, id=43, conclusion="failure")
        with patch.object(context, "jobs_for_run", return_value=[job]), \
             patch.object(context, "_job_log", return_value=log):
            actual = context.shared_authority_results("owner/repo", red_run, "token", workflow, keys)
            assert actual == outcomes, (workflow, actual)
            # Exercise the actual selection and evidence plumbing, not only
            # the log parser. A repair on the failed group's mapped path
            # retains every unaffected actual green group.
            delta = [next(path for path in keys[failed]["paths"]
                          if path.endswith(".fullstack.spec.js"))]
            with patch.object(shared, "_run", return_value=SimpleNamespace(returncode=0, stdout=c+"\n")), \
                 patch.object(shared, "source_runs", return_value=[red_run]), \
                 patch.object(shared, "_changed_files", return_value=delta):
                proven, forced = cumulative_group_proof("owner/repo", workflow, a, c, "d"*40, "123", "task", "token", keys)
            assert set(proven) == set(keys) - {failed}, (workflow, proven)
            assert forced == {failed}, (workflow, forced)
            plan, _, _ = select_authority_plan(keys, ["backend/unmapped-pr746-probe.py"],
                delta, prior_green=True, proven_authorities=set(proven), forced_authorities=forced)
            assert {key for key, selected in plan.items() if selected} == {failed}, (workflow, plan)
        with patch.object(context, "jobs_for_run", return_value=[job]), \
             patch.object(context, "_job_log", return_value="\n".join(log.splitlines()[:-1])):
            assert not context.shared_authority_results("owner/repo", red_run, "token", workflow, keys)


    # An unmarked legacy bot run still requires an exact API PR/base association.
    legacy = dict(run, display_title="Earlier full run", pull_requests=[{"number":123,"base":{"sha":a}}])
    assert source_matches(legacy, **identity)
    assert not source_matches(dict(legacy, pull_requests=[]), **identity)

    # Live context: successful verification and negative manual/stale/foreign cases.
    live_pr = {"state":"open","draft":True,"number":123,
        "head":{"sha":c,"ref":"task","repo":{"full_name":"owner/repo"}},
        "base":{"sha":a,"ref":"main","repo":{"full_name":"owner/repo"}}}
    current = dict(run, id=900, status="in_progress")
    origin = dict(run, name="Draft CI targeted router", event="pull_request",
                  pull_requests=[{"number":123,"base":{"sha":a}}])
    env = {"GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_REF_NAME":"task",
           "GITHUB_SHA":c,"GITHUB_RUN_ID":"900"}
    event = {"inputs":{"router_context":ctx}}
    with patch.dict(os.environ, env), patch.object(context.subprocess, "run",
            return_value=SimpleNamespace(stdout=c+"\n")):
        with patch.object(context, "api", side_effect=[current,origin,live_pr]):
            assert context.verified_event("owner/repo",event,"token")["before"] == b
        for bad in (dict(live_pr,draft=False),dict(live_pr,state="closed"),
                    dict(live_pr,head=dict(live_pr["head"],sha=b))):
            with patch.object(context, "api", side_effect=[current,origin,bad]):
                assert context.verified_event("owner/repo",event,"token") is None
        with patch.object(context,"api",return_value=dict(current,actor={"login":"human"})):
            assert context.verified_event("owner/repo",event,"token") is None
        assert context.verified_event("owner/repo",{"inputs":{}},"token") is None

    # Prior green group can survive a later skipped group; a newer failure wins.
    old, newer, head = "1"*40, "2"*40, "3"*40
    with patch.object(shared, "_run", return_value=SimpleNamespace(returncode=0,stdout=newer+"\n"+old+"\n")), \
         patch.object(shared, "source_runs", side_effect=[[{"id":2}],[{"id":1}]]), \
         patch.object(shared, "shared_authority_results", side_effect=[
             {"alpha":"skipped","beta":"failure"}, {"alpha":"success","beta":"success"}]), \
         patch.object(shared, "_changed_files", return_value=["docs/note.md"]):
        proven, forced = cumulative_group_proof("owner/repo","workflow",a,newer,head,"123","task","token",authorities)
    assert proven == {"alpha":{"sha":old,"run_id":1}} and forced == {"beta"}
    with patch.object(shared, "_run", return_value=SimpleNamespace(returncode=0,stdout=newer+"\n")), \
         patch.object(shared, "source_runs", return_value=[{"id":2,"conclusion":"success"}]), \
         patch.object(shared, "shared_authority_results", return_value={"alpha":"success","beta":"success"}), \
         patch.object(shared, "_changed_files", return_value=["frontend/package.json"]):
        proven_version, forced_version = cumulative_group_proof("owner/repo","workflow",a,newer,head,"123","task","token",authorities,canonical_version_only=True)
        assert set(proven_version) == {"alpha","beta"} and not forced_version
        proven_unsafe, forced_unsafe = cumulative_group_proof("owner/repo","workflow",a,newer,head,"123","task","token",authorities)
        assert not proven_unsafe and forced_unsafe == {"alpha","beta"}
    plan, carried, _ = select_authority_plan(authorities, complete, ["docs/note.md"],
                                           prior_green=True, proven_authorities=set(proven),
                                           forced_authorities=forced)
    assert plan == {"alpha":False,"beta":True}
    # A previous unknown path still selects all relevant groups, but actual
    # later green proof of untouched groups may be reused on a mapped repair.
    plan, _, _ = select_authority_plan(authorities, complete+["backend/unknown.py"],
                                       ["frontend/src/alpha/a.jsx"], prior_green=True,
                                       proven_authorities={"beta"})
    assert plan == {"alpha":True,"beta":False}

    gate = {"started_at":"2026-12-09T12:00:00Z","completed_at":"2026-12-09T12:00:02Z"}
    outcome_log = ("2026-12-09T11:59:59Z run_p0=true outcome_p0=failure\n"
                   "2026-12-09T12:00:01.100Z run_p0=true outcome_p0=success\n"
                   "2026-12-09T12:00:01.200Z run_f6=true outcome_f6=failure\n")
    assert context.enforcement_outcomes(outcome_log,gate,{"p0","f6"}) == {"p0":"success","f6":"failure"}
    assert context.enforcement_outcomes(outcome_log.replace("run_p0=true outcome_p0=success","run_p0=true outcome_p0=skipped"),gate,{"p0","f6"}) == {"p0":"unknown","f6":"failure"}
    assert context.enforcement_outcomes(outcome_log.replace("run_p0=true outcome_p0=success","run_p0=false outcome_p0=skipped"),gate,{"p0","f6"}) == {"p0":"skipped","f6":"failure"}
    assert not context.enforcement_outcomes(outcome_log,gate,{"p0","f6","third"})
    assert not context.enforcement_outcomes(outcome_log+"2026-12-09T12:00:01.500Z run_f6=true outcome_f6=success\n",
                                            gate,{"p0","f6"})
    summary = ("2026-12-09T12:00:00Z   [chromium] › tests/e2e/passed.spec.js:1:1 › pass\n"
               "2026-12-09T12:00:01Z   2 failed\n"
               "2026-12-09T12:00:01Z     [chromium] › tests/e2e/bad.spec.js:12:3 › first\n"
               "2026-12-09T12:00:01Z     [chromium] › tests/e2e/bad.spec.js:14:3 › second\n"
               "2026-12-09T12:00:01Z   35 passed\n")
    assert failed_spec_summary(summary) == ["tests/e2e/bad.spec.js"]
    assert not failed_spec_summary(summary.replace("2 failed","3 failed"))
    assert not failed_spec_summary(summary+"1 did not run\n")
    assert not failed_spec_summary("tests/e2e/passed.spec.js:1:1")
    # Real PR745 run 48188539182 / job 147910105850: line reporter emits
    # cursor movement and erase-line sequences before the failure total.
    real_summary = (
        "2026-12-08T23:50:09.7132906Z \x1b[1A\x1b[2K  2 failed\n"
        "2026-12-08T23:50:09.7134194Z     [chromium] › tests/e2e/article-management-workqueue.frontend-regression.spec.js:125:1 › Frontteam ziet geen Superuser-matchtaak of Matchen-knop\n"
        "2026-12-08T23:50:09.7135427Z     [chromium] › tests/e2e/article-management-workqueue.frontend-regression.spec.js:197:1 › Frontteam mag Catalogus exporteren zonder Superuser-matchrecht\n"
        "2026-12-08T23:50:09.7136138Z   198 passed (6.1m)\n")
    assert failed_spec_summary(real_summary) == ["tests/e2e/article-management-workqueue.frontend-regression.spec.js"]
    assert not failed_spec_summary(real_summary.replace("2 failed", "3 failed"))
    # PR745 run 48297102433 / job 148279384045: a contract failure
    # before Playwright starts is not an authoritative failed spec list.
    assert not failed_spec_summary(
        "2026-12-09T12:05:56.9623653Z AssertionError [ERR_ASSERTION]: Feedback must use AppFeedbackProvider\n"
        "2026-12-09T12:05:56.9627258Z at file:///repo/frontend/tests/app-feedback-source-audit.contract.mjs:168:10\n")

    print("INCREMENTAL_CI_CARRY_FORWARD_SELF_TEST_GREEN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

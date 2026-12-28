"""Verified context bridge for Draft-router dispatches; never final proof."""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from datetime import datetime, timedelta

PREFIX = "Draft incremental "
SHA = re.compile(r"[0-9a-f]{40}")
BOT = "github-actions[bot]"
ROOT = Path(__file__).resolve().parents[2]


def is_iterative_dispatch(run):
    return (run.get("event") == "workflow_dispatch"
            and str(run.get("display_title") or "").startswith(PREFIX))


def encode_context(pr, base, before, head, router_run):
    raw = ":".join(map(str, (pr, base, before, head, router_run)))
    return raw if parse_context(raw) else ""


def parse_context(value):
    parts = str(value or "").split(":")
    if len(parts) != 5:
        return None
    pr, base, before, head, run = parts
    if not (pr.isdecimal() and int(pr) > 0 and run.isdecimal() and int(run) > 0
            and all(SHA.fullmatch(x) and x != "0"*40 for x in (base, before, head))
            and before != head and base != head):
        return None
    return {"pr": pr, "base": base, "before": before, "head": head, "router_run": run}


def api(repo, endpoint, token):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/{endpoint}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def repo_is(run, repo):
    return (run.get("head_repository") or {}).get("full_name") == repo


def pr_context(run, pr, base):
    return any(str(x.get("number")) == str(pr)
               and (x.get("base") or {}).get("sha") == base
               for x in run.get("pull_requests") or [])


def source_matches(run, *, repo, pr, base, branch, sha, include_unfinished=False):
    if (run.get("head_sha") != sha or run.get("head_branch") != branch
            or not repo_is(run, repo)
            or (not include_unfinished and run.get("status") != "completed")):
        return False
    if run.get("event") == "pull_request":
        return pr_context(run, pr, base)
    if run.get("event") != "workflow_dispatch" or (run.get("actor") or {}).get("login") != BOT:
        return False
    if not is_iterative_dispatch(run):
        # Earlier bot dispatches have no new title marker. Accept only if the
        # Actions API itself supplies the exact PR/base association.
        return pr_context(run, pr, base)
    context = parse_context(run["display_title"][len(PREFIX):])
    return bool(context and context["pr"] == str(pr)
                and context["base"] == base and context["head"] == sha
                and (not run.get("pull_requests") or pr_context(run, pr, base)))


def verified_event(repo, event, token):
    """Return original PR-shaped comparison context, or None for a full run."""
    try:
        if os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or not token:
            return None
        raw = (event.get("inputs") or {}).get("router_context")
        ctx = parse_context(raw)
        if not ctx:
            return None
        branch = os.environ["GITHUB_REF_NAME"]
        head = os.environ["GITHUB_SHA"]
        if head != ctx["head"] or branch == "main":
            return None
        checked = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.strip()
        if checked != head:
            return None
        run = api(repo, "actions/runs/" + os.environ["GITHUB_RUN_ID"], token)
        if not (run.get("event") == "workflow_dispatch"
                and run.get("head_sha") == head and run.get("head_branch") == branch
                and repo_is(run, repo) and (run.get("actor") or {}).get("login") == BOT
                and run.get("display_title") == PREFIX + raw):
            return None
        origin = api(repo, "actions/runs/" + ctx["router_run"], token)
        if not (origin.get("name") == "Draft CI targeted router"
                and origin.get("event") == "pull_request"
                and origin.get("head_sha") == head and origin.get("head_branch") == branch
                and repo_is(origin, repo) and pr_context(origin, ctx["pr"], ctx["base"])):
            return None
        pr = api(repo, "pulls/" + ctx["pr"], token)
        if not (pr.get("state") == "open" and pr.get("draft") is True
                and str(pr.get("number")) == ctx["pr"]
                and pr["head"]["sha"] == head and pr["head"]["ref"] == branch
                and pr["head"]["repo"]["full_name"] == repo
                and pr["base"]["sha"] == ctx["base"] and pr["base"]["ref"] == "main"
                and pr["base"]["repo"]["full_name"] == repo):
            return None
        print("DRAFT_INCREMENTAL_CONTEXT_VERIFIED=" + ctx["pr"])
        return {"action": "synchronize", "before": ctx["before"], "after": head,
                "pull_request": pr, "number": int(ctx["pr"])}
    except Exception as exc:
        print("DRAFT_INCREMENTAL_CONTEXT_FALLBACK=" + type(exc).__name__)
        return None


def source_runs(repo, workflow_file, sha, pr, base, branch, token, *, include_unfinished=False):
    try:
        workflow = urllib.parse.quote(Path(workflow_file).name, safe="")
        query = urllib.parse.urlencode({"head_sha": sha, "per_page": 50})
        payload = api(repo, f"actions/workflows/{workflow}/runs?{query}", token)
        available = payload.get("workflow_runs", [])
        if payload.get("total_count") != len(available):
            return None
        rows = [r for r in available
                if source_matches(r, repo=repo, pr=pr, base=base, branch=branch, sha=sha,
                                  include_unfinished=include_unfinished)]
        return sorted(rows, key=lambda x: (x.get("created_at") or "", x.get("id") or 0),
                      reverse=True)
    except Exception as exc:
        print("DRAFT_INCREMENTAL_SOURCE_FALLBACK=" + type(exc).__name__)
        return None


def jobs_for_run(repo, run, token):
    try:
        attempt = int(run["run_attempt"])
        payload = api(repo, f"actions/runs/{int(run['id'])}/attempts/{attempt}/jobs?per_page=100", token)
        jobs = payload.get("jobs") or []
        if payload.get("total_count") != len(jobs) or any(
            j.get("run_id") != run["id"] or j.get("head_sha") != run["head_sha"]
            or j.get("run_attempt") != attempt for j in jobs
        ):
            return []
        return jobs
    except Exception as exc:
        print(f"DRAFT_INCREMENTAL_JOBS_FALLBACK={evidence_error(exc)}")
        return []


def step_success(jobs, name):
    steps = [s for j in jobs for s in j.get("steps") or [] if s.get("name") == name]
    return len(steps) == 1 and steps[0].get("status") == "completed" and steps[0].get("conclusion") == "success"


def full_frontend_source(repo, runs, token):
    # A green targeted or carry-only run is not proof of the whole suite.
    for run in runs:
        if run.get("conclusion") == "success" and step_success(
            jobs_for_run(repo, run, token), "Run complete frontend regression set"
        ):
            return run
    return None


def shared_steps(workflow_file, authorities):
    """Derive group names and IDs from the existing workflow's output guards."""
    source = (ROOT / workflow_file).read_text(encoding="utf-8")
    found = {}
    pattern = (r"(?m)^      - name: (.+)\n        id: ([a-z0-9_]+)\n"
               r"        if: needs\.plan\.outputs\.([a-z0-9_]+) == 'true'$")
    for match in re.finditer(pattern, source):
        name, step_id, key = match.groups()
        if key in authorities:
            if key in found or any(step_id == v[1] for v in found.values()):
                return {}
            found[key] = (name, step_id)
    return found if set(found) == set(authorities) else {}


def shared_outcome_keys(workflow_file, names):
    """Resolve enforcement log aliases from the existing YAML step bindings.

    Step IDs and log aliases need not be identical (Core P0 platform uses
    platform_authority as its step ID but platform in its outcome log).
    """
    source = (ROOT / workflow_file).read_text(encoding="utf-8")
    gates = list(re.finditer(r"(?m)^      - name: Enforce [^\n]*shared-stack gate\s*$", source))
    if len(gates) != 1:
        return {}
    gate = source[gates[0].end():]
    gate = re.split(r"(?m)^      - name: ", gate, maxsplit=1)[0]
    outcome_bindings = re.findall(
        r"(?m)^          ([A-Z0-9_]+)_OUTCOME: \$\{\{ steps\.([a-z0-9_]+)\.outcome \}\}$", gate)
    run_bindings = re.findall(
        r"(?m)^          RUN_([A-Z0-9_]+): \$\{\{ needs\.plan\.outputs\.([a-z0-9_]+) \}\}$", gate)
    if len(outcome_bindings) != len(names) or len(run_bindings) != len(names):
        return {}
    aliases = {}
    for key, (_, step_id) in names.items():
        matches = [alias for alias, step in outcome_bindings if step == step_id]
        if len(matches) != 1:
            return {}
        alias = matches[0]
        if run_bindings.count((alias, key)) != 1:
            return {}
        log_alias = alias.lower()
        expected = f'echo "run_{log_alias}=$RUN_{alias} outcome_{log_alias}=${alias}_OUTCOME"'
        if gate.count(expected) != 1 or log_alias in aliases.values():
            return {}
        aliases[key] = log_alias
    return aliases


class EvidenceLogRedirect(urllib.request.HTTPRedirectHandler):
    """Signed storage URLs need no GitHub credentials; never forward them."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != "https" or not target.hostname or target.username or target.password:
            raise ValueError("unsafe_evidence_log_redirect")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            origin = urllib.parse.urlsplit(req.full_url)
            if (origin.scheme, origin.netloc) != (target.scheme, target.netloc):
                for key in list(redirected.headers) + list(redirected.unredirected_hdrs):
                    if key.lower() in {"authorization", "proxy-authorization", "cookie"}:
                        redirected.remove_header(key)
        return redirected


def evidence_error(exc):
    # Never print a signed storage URL, authorization header or exception body.
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP_{exc.code}"
    return type(exc).__name__


def _job_log(repo, job_id, token):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/jobs/{int(job_id)}/logs",
        headers={"Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"},
    )
    # unredirected header is defense in depth; the handler also strips cookies
    # and credentials on every cross-origin hop and rejects non-HTTPS targets.
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    opener = urllib.request.build_opener(EvidenceLogRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            return response.read().decode("utf-8", errors="replace")
    except Exception as exc:
        print(f"DRAFT_INCREMENTAL_JOB_LOG_FALLBACK={int(job_id)}:{evidence_error(exc)}")
        raise


def _timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def enforcement_outcomes(log, step, expected_ids):
    """Use only the existing enforcement step's actual outcome messages.

    continue-on-error makes Jobs API conclusions unsafe for a red shared
    runner. The existing final enforcement reports steps.<id>.outcome
    independently. Missing/duplicate/inconsistent records are not evidence.
    """
    try:
        start = _timestamp(step["started_at"])
        end = _timestamp(step["completed_at"]) + timedelta(seconds=1)
    except (KeyError, TypeError, ValueError):
        return {}
    pattern = re.compile(r"run_([a-z0-9_]+)=(true|false) outcome_\1=(success|failure|skipped|cancelled)")
    observed = {}
    for line in log.splitlines():
        stamp, _, body = line.partition(" ")
        match = pattern.fullmatch(body.strip())
        if not match:
            continue
        try:
            if not start <= _timestamp(stamp) < end:
                continue
        except ValueError:
            continue
        key, selected, outcome = match.groups()
        if key not in expected_ids or key in observed:
            return {}
        if selected == "false" and outcome != "skipped":
            return {}
        observed[key] = ("unknown" if outcome in {"skipped", "cancelled"} else outcome) if selected == "true" else "skipped"
    return observed if set(observed) == set(expected_ids) else {}


def skipped_shared_contract(workflow_file):
    """Resolve the actual plan/runner jobs and their all-or-nothing guard."""
    try:
        jobs_source = (ROOT / workflow_file).read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    except (OSError, IndexError):
        return None
    blocks = re.split(r"(?m)^  ([a-z0-9_-]+):[ \t]*\n", jobs_source)
    if len(blocks) != 5 or blocks[0].strip() or blocks[1] != "plan":
        return None
    plan, runner = blocks[2], blocks[4]
    plan_names = re.findall(r"(?m)^    name: (.+)$", plan)
    runner_names = re.findall(r"(?m)^    name: (.+)$", runner)
    selectors = re.findall(r"(?m)^      - name: (Select .* with incremental carry-forward)$", plan)
    if (len(plan_names) != 1 or len(runner_names) != 1 or len(selectors) != 1
            or "      any: ${{ steps.plan.outputs.any }}" not in plan.splitlines()
            or "    needs: plan" not in runner.splitlines()
            or "    if: needs.plan.outputs.any == 'true'" not in runner.splitlines()):
        return None
    return plan_names[0], runner_names[0], selectors[0]


def all_skipped_plan_log(log, step, authorities, pr):
    """Require actual, timed planner output; grep command echoes are not evidence."""
    try:
        start = _timestamp(step["started_at"])
        end = _timestamp(step["completed_at"]) + timedelta(seconds=1)
        if end <= start:
            return False
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    flags = {key.upper() for key in authorities} | {"ANY"}
    expected = flags | {"DRAFT_INCREMENTAL_CONTEXT_VERIFIED", "SHARED_FULLSTACK_PLAN_REASON"}
    observed = {key: [] for key in expected}
    for line in log.splitlines():
        stamp, sep, payload = line.partition(" ")
        key, equals, value = payload.partition("=")
        if not sep or not equals or key not in expected:
            continue
        try:
            if not start <= _timestamp(stamp) < end:
                continue
        except (ValueError, TypeError, AttributeError):
            continue
        observed[key].append(value)
    # The existing shell echo/grep guards repeat flag values. All observations
    # must agree; context and decision must each have one actual output.
    return (all(observed[key] and set(observed[key]) == {"false"} for key in flags)
            and observed["DRAFT_INCREMENTAL_CONTEXT_VERIFIED"] == [str(pr)]
            and observed["SHARED_FULLSTACK_PLAN_REASON"] in [
                ["synchronize_incremental_prior_green"], ["canonical_version_only_carry_forward"]])


def verified_all_skipped_shared_run(repo, run, token, workflow_file, authorities, jobs):
    """A verified no-execution hop is transparent, never green group evidence.

    Only the original authenticated Draft-router context, successful planner,
    actual all-false output and entirely unstarted shared runner qualify.
    The caller must still walk ancestors and independently verify real tests
    and the complete source-to-candidate dependency delta.
    """
    ctx = parse_context(str(run.get("display_title") or "")[len(PREFIX):])
    if (run.get("conclusion") != "success" or not is_iterative_dispatch(run)
            or (run.get("actor") or {}).get("login") != BOT
            or not ctx or ctx["head"] != run.get("head_sha")):
        return False
    contract = skipped_shared_contract(workflow_file)
    if not contract or len(jobs) != 2:
        return False
    plan_name, runner_name, selector_name = contract
    planners = [job for job in jobs if job.get("name") == plan_name]
    runners = [job for job in jobs if job.get("name") == runner_name]
    if len(planners) != 1 or len(runners) != 1:
        return False
    planner, runner = planners[0], runners[0]
    if (planner.get("status") != "completed" or planner.get("conclusion") != "success"
            or runner.get("status") != "completed" or runner.get("conclusion") != "skipped"
            or runner.get("steps") != []):
        return False
    steps = planner.get("steps") or []
    selectors = [step for step in steps if step.get("name") == selector_name]
    if (len(selectors) != 1 or any(step.get("status") != "completed"
                                  or step.get("conclusion") != "success" for step in steps)):
        return False
    try:
        return all_skipped_plan_log(_job_log(repo, planner["id"], token),
                                    selectors[0], authorities, ctx["pr"])
    except Exception:
        return False


def shared_authority_results(repo, run, token, workflow_file, authorities):
    if run.get("status") != "completed" or run.get("conclusion") not in {"success", "failure"}:
        return {}
    jobs = jobs_for_run(repo, run, token)
    names = shared_steps(workflow_file, authorities)
    if not names or not jobs:
        return {}
    enforcement = [(j, step) for j in jobs for step in j.get("steps") or []
                   if str(step.get("name") or "").startswith("Enforce ")
                   and "shared-stack gate" in step["name"]]
    if not enforcement and verified_all_skipped_shared_run(
            repo, run, token, workflow_file, authorities, jobs):
        print(f"DRAFT_INCREMENTAL_GROUPS_UNEXECUTED={run['id']}:verified_all_skipped_plan")
        return {key: "skipped" for key in authorities}
    if len(enforcement) != 1:
        return {}
    job, gate = enforcement[0]
    if gate.get("status") != "completed":
        return {}
    allowed_failed = {name for name, _ in names.values()} | {gate["name"]}
    if any(step.get("conclusion") in {"failure", "cancelled", "timed_out"}
           and step.get("name") not in allowed_failed
           for j in jobs for step in j.get("steps") or []):
        return {}
    if run["conclusion"] == "success" and gate.get("conclusion") == "success":
        result = {}
        for key, (name, _) in names.items():
            steps = [step for step in job.get("steps") or [] if step.get("name") == name]
            if len(steps) != 1 or steps[0].get("status") != "completed":
                return {}
            outcome = steps[0].get("conclusion")
            if outcome not in {"success", "skipped"}:
                return {}
            result[key] = outcome
        return result
    if run["conclusion"] != "failure" or gate.get("conclusion") != "failure":
        return {}
    aliases = shared_outcome_keys(workflow_file, names)
    if set(aliases) != set(names):
        return {}
    try:
        outcomes = enforcement_outcomes(_job_log(repo, job["id"], token), gate,
                                        set(aliases.values()))
    except Exception:
        return {}
    if not outcomes or "failure" not in outcomes.values():
        print(f"DRAFT_INCREMENTAL_GROUP_FALLBACK={run['id']}:missing_or_invalid_enforcement_outcomes")
        return {}
    result = {}
    for key, (name, step_id) in names.items():
        outcome = outcomes[aliases[key]]
        steps = [step for step in job.get("steps") or [] if step.get("name") == name]
        if len(steps) != 1 or steps[0].get("status") != "completed":
            return {}
        if outcome == "success" and steps[0].get("conclusion") != "success":
            return {}
        result[key] = outcome
    return result


def shared_green_authorities(repo, run, token, workflow_file, authorities):
    return {key for key, outcome in shared_authority_results(
        repo, run, token, workflow_file, authorities
    ).items() if outcome == "success"}

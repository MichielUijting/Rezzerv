"""Fail-closed aggregator of exact-candidate isolated iPhone group evidence.

Each macOS runner writes exactly one signed-by-context status payload. Only the
preflight's proven source-run references may supply green carried groups.
No database, session, credential or receipt content enters this artifact.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

GROUPS = ("account", "shopping", "inventory", "kassa", "almost", "native")
HEX_SHA = re.compile(r"[0-9a-f]{40}\Z")


def invalid(message):
    raise ValueError("IOS_AGGREGATE_FAIL_CLOSED: " + message)


def get_json_env(name):
    value = json.loads(os.environ[name])
    return value


def validate_proof(proof):
    if not isinstance(proof, dict) or set(proof) != {"head", "run_id", "run_attempt"}:
        invalid("missing source-run provenance")
    if (not isinstance(proof["head"], str) or not HEX_SHA.fullmatch(proof["head"])
            or not isinstance(proof["run_id"], str) or not proof["run_id"].isdigit()
            or type(proof["run_attempt"]) is not int or proof["run_attempt"] < 1):
        invalid("invalid source-run provenance")
    return proof


def aggregate(root, selected, carried, proofs, matrix, head, run_id, attempt,
              statuses, verify_origin=None):
    if not HEX_SHA.fullmatch(head) or not run_id.isdigit() or attempt < 1:
        invalid("invalid exact candidate")
    if (not isinstance(selected, list) or not isinstance(carried, list)
            or len(selected) != len(set(selected)) or len(carried) != len(set(carried))
            or set(selected) | set(carried) != set(GROUPS) or set(selected) & set(carried)):
        invalid("group selection does not cover exactly six groups")
    if not isinstance(matrix, dict) or set(matrix) != {"include"}:
        invalid("malformed runner matrix")
    slots = matrix["include"]
    if not isinstance(slots, list) or len(slots) > len(GROUPS) or (selected and not slots):
        invalid("matrix runner count")
    if not isinstance(proofs, dict) or set(proofs) != set(carried):
        invalid("carry proof does not match carried groups")
    for group in carried:
        validate_proof(proofs[group])
    selected_in_shards = []
    slots_seen = set()
    for shard in slots:
        if not isinstance(shard, dict) or set(shard) != {"slot", "groups"}:
            invalid("malformed shard")
        if type(shard["slot"]) is not int or shard["slot"] < 1 or shard["slot"] > len(GROUPS):
            invalid("invalid shard identifier")
        if shard["slot"] in slots_seen:
            invalid("duplicate shard identifier")
        slots_seen.add(shard["slot"])
        if (not isinstance(shard["groups"], list) or len(shard["groups"]) != 1
                or shard["groups"] != [GROUPS[shard["slot"] - 1]]):
            invalid("empty shard")
        selected_in_shards.extend(shard["groups"])
    if (len(selected_in_shards) != len(set(selected_in_shards))
            or set(selected_in_shards) != set(selected)):
        invalid("shard allocation is incomplete or duplicated")
    if not selected and slots:
        invalid("unexpected runners for carried-only proof")
    summary = {
        "schema_version": 3, "head": head, "run_id": run_id,
        "run_attempt": attempt, "selected": selected, "carried": carried,
        "results": {}, "provenance": {}, "runner_timings": {},
    }
    observed = set()
    for shard in slots:
        slot = shard["slot"]
        file = root / f"inhuis-ios-group-results-{slot}" / "group-results.json"
        if not file.is_file() or file.stat().st_size > 65536:
            invalid(f"missing or oversized runner result {slot}")
        data = json.loads(file.read_text())
        if (data.get("head") != head or data.get("run_id") != run_id
                or type(data.get("run_attempt")) is not int or not 1 <= data["run_attempt"] <= attempt
                or data.get("slot") != slot
                or data.get("selected") != shard["groups"] or data.get("carried") != []):
            invalid(f"wrong run, attempt or selected groups on runner {slot}")
        if not isinstance(data.get("results"), dict) or set(data["results"]) != set(shard["groups"]):
            invalid(f"missing or duplicate result on runner {slot}")
        origin = data["run_attempt"]
        if origin != attempt:
            conclusion = "failure" if any(isinstance(r, dict) and r.get("exit_code") != 0
                                          for r in data["results"].values()) else "success"
            if verify_origin is None or not verify_origin(origin, slot, conclusion):
                invalid(f"unverified prior attempt on runner {slot}")
        summary["runner_timings"][str(slot)] = {
            "shared_setup_seconds": data.get("shared_setup_seconds"),
            "batch_seconds": data.get("batch_seconds"),
            "timings": data.get("timings"),
        }
        for group, result in data["results"].items():
            if group in observed:
                invalid("duplicate functional group result")
            observed.add(group)
            if (not isinstance(result, dict)
                    or type(result.get("exit_code")) is not int
                    or result.get("exit_code") < 0
                    or (result.get("group", group) != group)):
                invalid("invalid functional group status")
            summary["results"][group] = result
            if result["exit_code"] == 0:
                summary["provenance"][group] = {
                    "head": head, "run_id": run_id, "run_attempt": origin,
                }
    if observed != set(selected):
        invalid("incomplete exact-group results")
    for group in carried:
        summary["provenance"][group] = proofs[group]
    if set(summary["provenance"]) != set(GROUPS) - {
            group for group in selected if summary["results"][group]["exit_code"] != 0}:
        invalid("unaccounted provenance")
    failed = any(result["exit_code"] != 0 for result in summary["results"].values())
    if selected:
        if statuses["backend"] != "success" or statuses["app"] != "success":
            invalid("required backend validation or native app not green")
        if statuses["functional"] != ("failure" if failed else "success"):
            invalid("matrix job status contradicts group results")
    else:
        if statuses["functional"] != "skipped":
            invalid("unexpected functional job for carried-only result")
    return summary, failed


def main():
    root = Path(os.environ["IOS_CI_RESULT_ROOT"])
    destination = Path(os.environ["IOS_CI_AGGREGATE_OUTPUT"])
    selected = get_json_env("IOS_CI_SELECTED")
    carried = get_json_env("IOS_CI_CARRIED")
    proofs = get_json_env("IOS_CI_CARRY_PROOFS")
    matrix = get_json_env("IOS_CI_MATRIX")
    from plan import api, verified_shard_origin
    run_id = os.environ["GITHUB_RUN_ID"]
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    head = os.environ["IOS_CI_HEAD_SHA"]
    def verify_origin(origin, slot, conclusion):
        repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]
        jobs = api(f"/repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", token)
        records = api(f"/repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100", token)
        if jobs.get("total_count", len(jobs["jobs"])) >= 100 or records.get("total_count", len(records["artifacts"])) >= 100:
            return False
        return verified_shard_origin(run_id, head, attempt, origin, slot, conclusion,
                                     jobs["jobs"], records["artifacts"], token)
    summary, failed = aggregate(
        root, selected, carried, proofs, matrix, os.environ["IOS_CI_HEAD_SHA"],
        os.environ["GITHUB_RUN_ID"], int(os.environ["GITHUB_RUN_ATTEMPT"]),
        {"backend": os.environ["IOS_CI_BACKEND_STATUS"],
         "app": os.environ["IOS_CI_APP_STATUS"],
         "functional": os.environ["IOS_CI_FUNCTIONAL_STATUS"]},
        verify_origin=verify_origin,
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print("INHUIS_IOS_AGGREGATE_GROUP_STATUS",
          json.dumps({"selected": selected, "carried": carried,
                      "failed": [g for g, r in summary["results"].items() if r["exit_code"]]}))
    if failed:
        raise SystemExit(1)
    print("INHUIS_IOS_EXACT_CANDIDATE_PROOF_GREEN")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError) as error:
        # Print only our fixed validation reasons, not arbitrary JSON/file
        # exception text, paths or artifact contents.
        message = str(error)
        reason = message if type(error) is ValueError and message.startswith("IOS_AGGREGATE_FAIL_CLOSED: ") else type(error).__name__
        print("INHUIS_IOS_AGGREGATE_REJECTED", reason)
        sys.exit(1)

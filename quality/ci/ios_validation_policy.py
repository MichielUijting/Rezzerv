"""Explicit temporary iOS deferral: scheduling policy, never native evidence.

Only a reviewed repository change in a dedicated requalification PR may
restore required mode. Android and original native proof readers are untouched.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "quality/ci/long_running_test_contracts.json"
DEFERRED = "IOS_NATIVE_DEFERRED_UNPROVEN"
HEAVY = ("backend-startup", "simulator", "device-compile", "native-app",
         "native-dependencies", "native-fullstack", "aggregate-ios-proof")


def mode(path=POLICY):
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data["ios_native_validation"]
    if (data.get("schema_version") != 1
            or set(value) != {"mode", "decision", "status", "reactivation"}
            or value["mode"] not in ("deferred", "required")
            or not isinstance(value["decision"], str) or not value["decision"].strip()
            or value["status"] != DEFERRED
            or value["reactivation"] != "dedicated_po_approved_requalification_pr"):
        raise ValueError("Invalid iOS validation policy; cannot defer or execute")
    return value["mode"]


def verify_deferred(needs, selected, checkout, candidate):
    if (selected != "deferred" or not candidate or checkout != candidate
            or needs["impact"]["result"] != "success"
            or needs["impact"]["outputs"]["required"] != "true"
            or needs["reuse-plan"]["result"] != "success"
            or needs["reuse-plan"]["outputs"]["action"] != "deferred"
            or needs["preflight"]["result"] != "success"
            or needs["preflight"]["outputs"]["execution"] != "deferred"
            or any(needs[job]["result"] != "skipped" for job in HEAVY)):
        raise ValueError("Incomplete, inconsistent or non-exact iOS deferral")
    return DEFERRED


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan", "verify-deferred", "require-ios-release"])
    args = parser.parse_args()
    selected = mode()
    if args.command == "plan":
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"mode={selected}\n")
            if selected == "deferred":
                out.write("action=deferred\n")
        if selected == "deferred":
            print(DEFERRED)
    elif args.command == "verify-deferred":
        checkout = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        status = verify_deferred(json.loads(os.environ["NATIVE_NEEDS"]), selected,
                                 checkout, os.environ["NATIVE_HEAD"])
        print(status)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(f"## {status}\nCandidate: `{checkout}`\n\n"
                          "Cheap source/security preflight succeeded. Heavy iOS execution "
                          "is postponed by PO decision. No simulator, physical compile, "
                          "six-group runtime or reusable native proof is claimed. "
                          "TestFlight/signing/release remains prohibited until dedicated "
                          "requalification and separate PO approval.\n")
    elif selected != "required":
        raise SystemExit(DEFERRED + ": iOS release is prohibited")
    else:
        print("iOS policy requires full exact native proof; this is not release approval")


if __name__ == "__main__":
    main()

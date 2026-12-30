"""Fail closed if long-running native CI loses required safeguards."""
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
POLICY = Path("quality/ci/long_running_test_contracts.json")

def audit_exact_candidate_reuse(root=ROOT):
    """The decision contract is mandatory, including during the rollout."""
    errors = []
    for name in ("test_exact_candidate_reuse.py", "test_native_exact_gate.py", "test_ios_validation_policy.py"):
        test = root / "quality/ci" / name
        if not test.is_file():
            errors.append("Exact-candidate reuse contract test missing: " + name)
            continue
        try:
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover",
                 "-s", str(test.parent), "-p", test.name],
                cwd=root, capture_output=True, text=True, timeout=15, check=False)
            if result.returncode:
                errors.append("Exact-candidate reuse contract failed: " + result.stderr[-1200:])
            if not re.search(r"Ran [1-9][0-9]* tests? in ", result.stderr):
                errors.append("Exact-candidate reuse contract ran no tests")
        except (OSError, subprocess.TimeoutExpired):
            errors.append("Exact-candidate reuse contract failed to run")
    return errors


def audit(root=ROOT):
    errors = audit_exact_candidate_reuse(root)
    try:
        data = json.loads((root / POLICY).read_text())
        if data.get("schema_version") != 1 or not data["long_running_tests"]:
            raise ValueError("invalid policy")
        profiles = data["long_running_tests"]
    except (OSError, ValueError, KeyError, TypeError):
        return ["Long-running architecture registry missing or invalid"]
    tracked = set()
    for entry in profiles:
        path = entry["workflow"]
        if path in tracked:
            errors.append("Duplicate architecture entry: " + path)
            continue
        tracked.add(path)
        try:
            workflow = (root/path).read_text()
            driver = (root/"packaging/ios-inhuis-probe/fullstack/driver.js").read_text()
            server = (root/"packaging/ios-inhuis-probe/fullstack/serve.py").read_text()
            runner = (root/"packaging/ios-inhuis-probe/fullstack/run.sh").read_text()
            runtime = (root/"packaging/ios-inhuis-probe/fullstack/backend_runtime.sh").read_text()
            linux = (root/"packaging/ios-inhuis-probe/fullstack/linux_backend_startup.sh").read_text()
            planner = (root/"packaging/ios-inhuis-probe/fullstack/plan.py").read_text()
            wheels = (root/"packaging/ios-inhuis-probe/fullstack/backend_wheels.sh").read_text()
            postgres = (root/"packaging/ios-inhuis-probe/fullstack/postgres_runtime.sh").read_text()
        except OSError:
            errors.append("Registered suite has missing runner or workflow: "+path)
            continue
        groups = entry["groups"]
        full = [item for g in ("account","shopping","inventory","kassa","almost")
                for item in groups.get(g, ())]
        if len(full) != 21 or len(set(full)) != 21 or groups.get("native") != ["00-native-ready"]:
            errors.append("Incorrect iOS checkpoint coverage")
        for name in (*full,"00-native-ready"):
            if name not in server or name not in runner or "checkpoint('"+name+"')" not in driver:
                errors.append("Missing native checkpoint: "+name)
        assertions = {
          "Linux preflight": "runs-on: ubuntu-latest" in workflow and "needs: preflight" in workflow,
          "syntax checks": "node --check packaging/ios-inhuis-probe/fullstack/driver.js" in workflow,
          "independent groups": "run_group()" in runner and "batch_failed=0" in runner and "group-result.json" in runner,
          "shared migrated test database": "inhuis_ios_template" in runtime and "createdb -U" in runtime and "dropdb -U" in runtime and "prepare_ci_template" in runner,
          "Linux real backend gate": "needs: [preflight, backend-startup, native-app, native-dependencies]" in workflow and "linux_backend_startup.sh" in workflow and "start_ci_backend" in linux and "maintenance_operations" in linux and "linux_api_contract.py" in linux,
          "clean app group isolation": "simctl uninstall" in runner and "get_app_container" in runner,
          "group selection": "IOS_CI_GROUPS_JSON: ${{ toJSON(matrix.groups) }}" in workflow and "fromJSON(needs.preflight.outputs.matrix)" in workflow,
          "shared setup evidence": "shared_setup_seconds" in runner and "inhuis-ios-group-results-" in workflow,
          "fail-closed Draft": "return list(GROUPS), True, True" in planner,
          "failed groups included": "selected.update(failed)" in planner,
          "full final test": 'return list(GROUPS), True, True, "final or manual:' in planner,
          "fingerprint toolchain": "xcodebuild -version" in workflow and "show-sdk-version" in workflow,
          "fingerprint build recipe": 'shasum -a 256 "$GITHUB_WORKSPACE/$path"' in workflow and 'fullstack/*|packaging/ios-inhuis-probe/probe.test.mjs' in workflow,
          "artifact caching": "actions/cache@v4" in workflow and "actions/download-artifact@v4" in workflow,
          "bundle identity": "CFBundleIdentifier" in workflow and "CFBundleShortVersionString" in workflow,
          "disposable database": "mktemp -d" in runner and "initdb -D" in runner,
          "complete group gate": "completed != STEPS" in server and "/__ios_probe/finish" in driver,
          "timings": "group-timing.json" in runner and "functional_start=$SECONDS" in runner,
          "bounded parallel atomic group jobs": (
              re.search(r"(?m)^      max-parallel: 3$", workflow) is not None
              and workflow.count("max-parallel:") == 1
              and "fail-fast: false" in workflow and "fromJSON(needs.preflight.outputs.matrix)" in workflow
              and "def shard_matrix(groups)" in planner),
          "one exact-run verified public frontend build": (
              workflow.count("name: Build frontend once when source/toolchain fingerprint changed") == 1
              and workflow.count("name: inhuis-ios-shared-frontend") == 2
              and 0 <= workflow.find("frontend_dist.py publish") < workflow.find("native-fullstack:")
              and workflow.find("native-fullstack:") < workflow.find("frontend_dist.py restore") < workflow.find("Run selected independent groups")
              and "ios-frontend-dist-v2-" in workflow
              and "frontend_dist.py fingerprint" in workflow
              and (root/"packaging/ios-inhuis-probe/fullstack/test_frontend_dist.py").is_file()),
          "single macOS source guard before functional runners": (
              workflow.count("name: Verify CI isolation guard and script syntax") == 1
              and workflow.find("native-dependencies:") < workflow.find("name: Verify CI isolation guard and script syntax") < workflow.find("native-fullstack:")
              and "python -m unittest discover -s packaging/ios-inhuis-probe/fullstack" in workflow),
          "no empty functional runner": '"include": [' in planner and "if group in chosen" in planner and '"groups": [group]' in planner,
          "single fail-closed macOS dependency gate": (
              "native-dependencies:" in workflow
              and workflow.count("backend_wheels.sh build") == 1
              and workflow.count("backend_wheels.sh install") == 1
              and workflow.count("name: inhuis-ios-backend-wheels") == 2
              and "--only-binary=pikepdf,numba,llvmlite" in wheels
              and "--no-index --only-binary=:all:" in wheels
              and 'cmp - "$wheelhouse/identity.txt"' in wheels
              and "cmp - SHA256SUMS" in wheels
              and "pip check" in wheels and "numba.njit" in wheels
              and 'pikepdf.Pdf.open' in wheels
              and "native-app, native-dependencies, native-fullstack, aggregate-ios-proof" in workflow),
          "real macOS backend fail-first before all functional runners": (
              "IOS_CI_MACOS_BACKEND_ONLY: 'true'" in workflow
              and 0 <= workflow.find("Prove real backend startup") < workflow.find("native-fullstack:")
              and "run_macos_startup_smoke" in runner and "run_macos_startup_smoke" in runtime
              and "Fail early on missing downloaded artifacts" in workflow
              and "--max-time 5" in runtime and "SECONDS - started < 240" in runtime),
          "one verified pinned native PostgreSQL runtime": (
              workflow.count("postgres_runtime.sh prepare") == 1
              and workflow.count("postgres_runtime.sh install") == 1
              and workflow.count("name: inhuis-ios-postgresql-17") == 2
              and "brew install postgresql" not in workflow
              and "brew --prefix postgresql" not in runner
              and "IOS_CI_POSTGRES_BIN" in runner
              and "shasum -a 256 -c -" in postgres
              and "lipo" in postgres and "SHOW server_version_num" in postgres
              and "170012" in postgres
              and "INHUIS_IOS_POSTGRES_RUNTIME_GREEN" in postgres
              and "Prepare and smoke-test pinned PostgreSQL 17 runtime" in workflow),
          "independent technical validations": "native-app:" in workflow and "needs: preflight" in workflow,
          "cumulative original evidence": "def cumulative_evidence(" in planner and "partial_shard_jobs(run, jobs)" in planner and "proof_impact(" in planner and "not_executed" in planner and "retention-days: 90" in workflow,
          "exact evidence aggregator": "aggregate-ios-proof:" in workflow and "aggregate.py" in workflow and "carry_proofs" in planner,
          "runner-specific result identity": "inhuis-ios-group-results-${{ matrix.slot }}" in workflow and "IOS_CI_RUNNER_SLOT" in runner,
          "explicit alternate native runner pool": "macos-26-intel" in workflow and "inputs.runner_pool" in workflow and 'lipo "$app/App" -verify_arch "$(uname -m)"' in {line.strip() for line in workflow.splitlines()} and "runner.arch" in workflow,
          "no workflow hash in native build inputs": 'shasum -a 256 "$GITHUB_WORKSPACE/.github/workflows/ios-inhuis-feasibility.yml"' not in workflow,
          "error diagnostics": "native-stall.png" in runner and "native-driver-error.json" in server,
          "real authentication": "await authenticated(" in driver and "HTTPConnection" in server,
        }
        if (entry.get("max_parallel_functional_runners") != 3
                or not entry.get("shared_public_frontend_artifact")
                or not entry.get("single_macos_source_guard")
                or entry.get("atomic_functional_group_count") != 6
                or not entry.get("exact_head_run_attempt_and_group_aggregation")
                or not entry.get("source_lineage_provenance_for_carried_groups")
                or not entry.get("fresh_group_database_app_and_session")
                or not entry.get("final_all_independent_groups")
                or not entry.get("mandatory_exact_green_reuse")
                or not entry.get("independent_native_proof_gate")):
            errors.append("Required atomic six-group architecture contract missing")
        for name, valid in assertions.items():
            if not valid:
                errors.append("Required architecture missing: "+name)
        # Execute real contract assertions, not only workflow text checks.
        contract_path = entry.get("required_cheap_source_contract")
        expected_contract = "packaging/ios-inhuis-probe/fullstack/test_source_contracts.py"
        if contract_path != expected_contract or not (root / expected_contract).is_file():
            errors.append("Missing mandatory executable source/sequence contract")
        else:
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover",
                     "-s", str(root / "packaging/ios-inhuis-probe/fullstack"),
                     "-p", "test_source_contracts.py"],
                    cwd=root, capture_output=True, text=True, timeout=15, check=False)
                if result.returncode:
                    errors.append("Executable source/sequence contract failed: "+
                                  result.stderr[-1200:])
            except (OSError, subprocess.TimeoutExpired):
                errors.append("Executable source/sequence contract failed to run")
    # New or edited long-running composite suites cannot evade explicit registry.
    # Unchanged legacy workflow authorities are not reclassified.
    try:
        modified = subprocess.check_output(["git","diff","--name-only","HEAD^","HEAD"],
            cwd=root, text=True, stderr=subprocess.DEVNULL).splitlines()
    except (OSError, subprocess.CalledProcessError):
        modified = []
    for path in modified:
        if path in tracked or not re.fullmatch(r"\.github/workflows/[-\w.]+\.ya?ml", path):
            continue
        file = root/path
        if not file.is_file():
            continue
        body = file.read_text()
        durations = [int(s) for s in re.findall(r"(?m)^\s+timeout-minutes:\s*(\d+)", body)]
        if durations and max(durations) >= 45 and re.search(
            r"(?m)^\s+(?:native-fullstack|fullstack|e2e-functional|integration-suite):", body):
            errors.append("Unregistered new/modified long-running workflow: "+path)
    return errors

if __name__ == "__main__":
    problems = audit()
    for item in problems:
        print("LONG_RUNNING_CI_ARCHITECTURE_ERROR", item)
    if problems:
        sys.exit(1)
    print("LONG_RUNNING_CI_ARCHITECTURE_GREEN")

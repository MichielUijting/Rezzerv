import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from diagnose_postgres_concurrency import assert_diagnostic_runtime, BRANCH
from observe_native_runtime import load_rows, max_gap_ms, observe_existing_outputs, process_totals, summarize

class NativeObserverTests(unittest.TestCase):
    def test_numeric_process_aggregation_never_leaks_other_processes(self):
        raw = "101 120.5 10000 /Applications/Xcode with spaces.app/usr/bin/xcodebuild\n"
        raw += "102 65.5 5000 /path/swift-frontend\n"
        raw += "103 1.0 999 /private/important-secret-process\n"
        raw += "104 5.0 2000 /path/Simulator\n"
        totals = process_totals(raw)
        self.assertEqual(totals["compile_count"], 2)
        self.assertEqual(totals["compile_cpu_percent"], 186.0)
        self.assertEqual(totals["compile_rss_kib"], 15000)
        self.assertEqual(totals["simulator_count"], 1)
        self.assertNotIn("secret", str(totals))
        self.assertEqual(totals["parsed_process_rows"], 4)
        with self.assertRaises(ValueError):
            process_totals("101 NaN 12 xcodebuild")
        self.assertEqual(process_totals("101 0.1 12 /some/other/process")["compile_count"], 0)

    def test_gap_covers_start_and_end(self):
        self.assertEqual(max_gap_ms([1100, 1300], 1000, 1800), 500)
        self.assertEqual(max_gap_ms([], 1000, 1800), 800)
        self.assertIsNone(max_gap_ms([], None, 1000))

    def evidence(self):
        rows = []
        for t in (1000, 11000, 21000):
            rows.extend([{"event": "host_sample", "unix_ms": t},
                         {"event": "process_sample", "unix_ms": t, "compile_count": 1},
                         {"event": "activity_sample", "unix_ms": t},
                         {"event": "direct", "unix_ms": t, "transport": "tcp", "ok": True},
                         {"event": "direct", "unix_ms": t, "transport": "socket", "ok": True}])
        phases = [{"event":"phase","phase":"native_toolchain_start","unix_ms":1000},
                  {"event":"phase","phase":"package_resolution_start","unix_ms":1000},
                  {"event":"phase","phase":"xcode_test_start","unix_ms":1000},
                  {"event":"phase","phase":"xcode_test_end","unix_ms":21500},
                  {"event":"phase","phase":"group_cleanup","unix_ms":22000,"test_exit_code":0}]
        return rows, phases, [{"event":"observer_ready"}]

    def test_complete_sampling(self):
        rows, phases, engine = self.evidence()
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertTrue(result["coverage_ok"])
        self.assertEqual(result["compile_process_samples"], 3)
        self.assertEqual(result["samples"]["tcp"], 3)
        self.assertTrue(result["xcode_test_started"])
        self.assertTrue(result["xcode_test_finished"])
        self.assertEqual(result["native_group_body_status"], "passed")
        self.assertEqual(result["monitor_status"], "passed")

    def test_coverage_fails_on_observer_gap_or_loss(self):
        rows, phases, engine = self.evidence()
        phases[-1]["unix_ms"] = 100000
        self.assertFalse(summarize(rows, phases, engine, False, {}, False)["coverage_ok"])
        rows, phases, engine = self.evidence()
        self.assertFalse(summarize(rows, phases, engine, True, {}, False)["coverage_ok"])
        self.assertFalse(summarize(rows, phases, engine, False, {}, True)["coverage_ok"])

    def test_connection_error_retained_without_claiming_missing_measurement(self):
        rows, phases, engine = self.evidence()
        next(r for r in rows if r["event"] == "direct")["ok"] = False
        engine.append({"event":"engine_error"})
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertTrue(result["coverage_ok"])
        self.assertEqual(result["errors"]["direct"], 1)
        self.assertEqual(result["errors"]["engine"], 1)

    def test_no_compile_observation_is_not_green_coverage(self):
        rows, phases, engine = self.evidence()
        for row in rows:
            if row["event"] == "process_sample":
                row["compile_count"] = 0
        self.assertFalse(summarize(rows, phases, engine, False, {}, False)["coverage_ok"])

    def test_original_green_body_and_monitor_coverage_failure_are_separate(self):
        rows, phases, engine = self.evidence()
        rows = [r for r in rows if r["event"] != "process_sample"]
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertEqual(result["native_group_body_status"], "passed")
        self.assertEqual(result["native_group_body_exit_code"], 0)
        self.assertEqual(result["monitor_status"], "blocked")
        self.assertFalse(result["coverage_ok"])
        self.assertTrue(result["diagnostic_only"])
        self.assertIn("compiler_process_not_observed", result["coverage_failures"])
        self.assertIn("process_samples_missing", result["coverage_failures"])

    def test_body_failure_or_missing_exit_never_report_green(self):
        rows, phases, engine = self.evidence()
        phases[-1]["test_exit_code"] = 1
        self.assertEqual(summarize(rows, phases, engine, False, {}, False)["native_group_body_status"], "failed")
        del phases[-1]["test_exit_code"]
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertEqual(result["native_group_body_status"], "unproven")
        self.assertIn("missing_original_group_exit", result["coverage_failures"])

    def test_legacy_process_observations_replay_without_erasing_gaps(self):
        rows, phases, engine = self.evidence()
        rows = [r for r in rows if r["event"] != "process_sample"]
        for r in rows:
            if r["event"] == "host_sample":
                r["compile_count"] = 0
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertEqual(result["samples"]["process"], 3)
        self.assertEqual(result["native_group_body_status"], "passed")
        self.assertEqual(result["monitor_status"], "blocked")
        self.assertIn("compiler_process_not_observed", result["coverage_failures"])

    def test_missing_end_marker_is_not_a_pass(self):
        rows, phases, engine = self.evidence()
        phases = [r for r in phases if r["phase"] != "xcode_test_end"]
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertFalse(result["coverage_ok"])
        self.assertEqual(result["native_group_body_status"], "unproven")

    def test_real_group_cleanup_preserves_all_exit_axes(self):
        # Execute actual cleanup function against owned temp paths and mocked
        # process/observer operations, without starting an app/DB/simulator.
        shell = Path(__file__).with_name("run.sh").read_text()
        start = shell.index("    group_cleanup() {")
        end = shell.index("    trap group_cleanup EXIT", start)
        cleanup = shell[start:end]
        for body, observer, backend, present, diagnostic, expected in (
            (0, 1, 0, True, True, 1),
            (1, 0, 0, True, True, 1),
            (0, 0, 0, True, True, 0),
            (0, 0, 1, True, True, 1),
            (0, 0, 0, False, True, 1),
            (0, 0, 0, False, False, 0),
        ):
            with self.subTest(body=body, observer=observer, backend=backend,
                              present=present, diagnostic=diagnostic):
                with TemporaryDirectory() as root:
                    env = dict(os.environ, IOS_CI_TMP=root, IOS_CI_EVIDENCE=root,
                               IOS_CI_GROUP="native", IOS_CI_DEVICE="synthetic",
                               IOS_CI_NATIVE_DIAGNOSTIC=str(diagnostic).lower(),
                               MOCK_OBSERVER=str(observer), MOCK_BACKEND=str(backend),
                               MOCK_BODY=str(body), MOCK_PRESENT="yes" if present else "no")
                    driver = """set -euo pipefail
diag_stop() { return "$MOCK_OBSERVER"; }
stop_ci_backend() { return "$MOCK_BACKEND"; }
xcrun() { :; }
python() { :; }
diag_pid=""
if [[ "$MOCK_PRESENT" == yes ]]; then diag_pid=synthetic; fi
backend_pid=synthetic
proxy_pid=""
probe=synthetic
database_ready_seconds=0
backend_ready_seconds=0
fixtures_ready_seconds=0
https_ready_seconds=0
functional_start=0
active_phase=functional_and_verify
phase_started=0
"""
                    result = subprocess.run(["bash", "-c", driver + cleanup +
                                             '\ntrap group_cleanup EXIT\nexit "$MOCK_BODY"'],
                                            env=env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, expected, result.stderr)
                    group = json.loads((Path(root) / "group-result.json").read_text())
                    self.assertEqual(group["exit_code"], expected)
                    outcome = Path(root) / "native-diagnostic-outcome.json"
                    if diagnostic:
                        self.assertEqual(json.loads(outcome.read_text()), {
                            "diagnostic_only": True, "native_group_body_exit_code": body,
                            "observer_exit_code": observer if present else 2,
                            "backend_cleanup_exit_code": backend, "overall_exit_code": expected,
                        })
                    else:
                        self.assertFalse(outcome.exists())

    def test_existing_output_files_observed_once_without_reading_contents(self):
        with TemporaryDirectory() as root:
            evidence = Path(root)
            output = evidence / "phases.jsonl"
            seen = set()
            observe_existing_outputs(evidence, seen, output)
            self.assertFalse(output.exists())
            (evidence / "native-package-resolution.txt").write_text("private package output")
            observe_existing_outputs(evidence, seen, output)
            (evidence / "native-xcuitest-output.txt").write_text("private test output")
            observe_existing_outputs(evidence, seen, output)
            observe_existing_outputs(evidence, seen, output)
            rows = load_rows(output)
            self.assertEqual([row["phase"] for row in rows], ["package_resolution_start", "xcode_test_start"])
            self.assertTrue(all(row["source"] == "existing_output_file_observed" for row in rows))
            self.assertNotIn("private", output.read_text())

    def test_missing_xcode_invocation_is_not_green_coverage(self):
        rows, phases, engine = self.evidence()
        phases = [row for row in phases if row["phase"] != "xcode_test_start"]
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertFalse(result["coverage_ok"])
        self.assertFalse(result["xcode_test_started"])

    def test_native_scope_guard_denies_any_other_group(self):
        with TemporaryDirectory() as root:
            socket = Path(root) / "inhuis-ios-runtime.example"
            group = socket / "group-native"
            (socket / "pgdata").mkdir(parents=True)
            (socket / "pgdata/postmaster.pid").touch()
            group.mkdir()
            env = {"GITHUB_ACTIONS":"true","RUNNER_OS":"macOS","GITHUB_REF":"refs/heads/"+BRANCH,
                   "IOS_CI_POSTGRES_DIAGNOSTIC":"true","IOS_CI_NATIVE_DIAGNOSTIC":"true",
                   "IOS_CI_GROUP":"native","IOS_CI_GROUPS_JSON":'["native"]',
                   "REZZERV_ENV":"test","REZZERV_DATASTORE_POLICY":"postgresql-only",
                   "RUNNER_TEMP":root,"IOS_CI_TMP":str(group),"IOS_CI_PG_ADMIN_HOST":str(socket),
                   "DATABASE_URL":"postgresql://rezzerv_app:placeholder@127.0.0.1:15432/inhuis_ios_ci"}
            with patch.dict(os.environ, env, clear=True), patch("diagnose_postgres_concurrency.platform.machine", return_value="x86_64"):
                self.assertEqual(assert_diagnostic_runtime()[0], socket)
                os.environ["IOS_CI_GROUPS_JSON"] = '["native","shopping"]'
                with self.assertRaises(RuntimeError):
                    assert_diagnostic_runtime()

if __name__ == "__main__":
    unittest.main()

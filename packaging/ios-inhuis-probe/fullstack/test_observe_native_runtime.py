import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from diagnose_postgres_concurrency import assert_diagnostic_runtime, BRANCH
from observe_native_runtime import load_rows, max_gap_ms, observe_existing_outputs, process_totals, summarize

class NativeObserverTests(unittest.TestCase):
    def test_numeric_process_aggregation_never_leaks_other_processes(self):
        raw = "/Applications/Xcode.app/usr/bin/xcodebuild 120.5 10000\n"
        raw += "/path/swift-frontend 65.5 5000\n"
        raw += "/private/important-secret-process 1.0 999\n"
        raw += "/path/Simulator 5.0 2000\n"
        totals = process_totals(raw)
        self.assertEqual(totals["compile_count"], 2)
        self.assertEqual(totals["compile_cpu_percent"], 186.0)
        self.assertEqual(totals["compile_rss_kib"], 15000)
        self.assertEqual(totals["simulator_count"], 1)
        self.assertNotIn("secret", str(totals))
        self.assertEqual(process_totals("xcodebuild NaN 12")["compile_count"], 0)

    def test_gap_covers_start_and_end(self):
        self.assertEqual(max_gap_ms([1100, 1300], 1000, 1800), 500)
        self.assertEqual(max_gap_ms([], 1000, 1800), 800)
        self.assertIsNone(max_gap_ms([], None, 1000))

    def evidence(self):
        rows = []
        for t in (1000, 11000, 21000):
            rows.extend([{"event": "host_sample", "unix_ms": t, "compile_count": 1},
                         {"event": "activity_sample", "unix_ms": t},
                         {"event": "direct", "unix_ms": t, "transport": "tcp", "ok": True},
                         {"event": "direct", "unix_ms": t, "transport": "socket", "ok": True}])
        phases = [{"event":"phase","phase":"native_toolchain_start","unix_ms":1000},
                  {"event":"phase","phase":"package_resolution_start","unix_ms":1000},
                  {"event":"phase","phase":"xcode_test_start","unix_ms":1000},
                  {"event":"phase","phase":"group_cleanup","unix_ms":22000}]
        return rows, phases, [{"event":"observer_ready"}]

    def test_complete_sampling(self):
        rows, phases, engine = self.evidence()
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertTrue(result["coverage_ok"])
        self.assertEqual(result["compile_process_samples"], 3)
        self.assertEqual(result["samples"]["tcp"], 3)
        self.assertTrue(result["xcode_test_started"])
        self.assertFalse(result["xcode_test_finished"])

    def test_coverage_fails_on_observer_gap_or_loss(self):
        rows, phases, engine = self.evidence()
        phases[-1]["unix_ms"] = 100000
        self.assertFalse(summarize(rows, phases, engine, False, {}, False)["coverage_ok"])
        rows, phases, engine = self.evidence()
        self.assertFalse(summarize(rows, phases, engine, True, {}, False)["coverage_ok"])
        self.assertFalse(summarize(rows, phases, engine, False, {}, True)["coverage_ok"])

    def test_connection_error_retained_without_claiming_missing_measurement(self):
        rows, phases, engine = self.evidence()
        rows[2]["ok"] = False
        engine.append({"event":"engine_error"})
        result = summarize(rows, phases, engine, False, {}, False)
        self.assertTrue(result["coverage_ok"])
        self.assertEqual(result["errors"]["direct"], 1)
        self.assertEqual(result["errors"]["engine"], 1)

    def test_no_compile_observation_is_not_green_coverage(self):
        rows, phases, engine = self.evidence()
        for row in rows:
            if row["event"] == "host_sample":
                row["compile_count"] = 0
        self.assertFalse(summarize(rows, phases, engine, False, {}, False)["coverage_ok"])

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

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import admit_native_host as gate


def sample(phase="runner_entry", load=13.78, cpu=4, lag=0.1, **overrides):
    return {"load_1": load, "logical_cpus": cpu,
            **dict.fromkeys(gate.limits(phase), 0.1),
            "scheduler_overrun_seconds": lag, **overrides}


class HostAdmissionContract(unittest.TestCase):
    def test_baseline_like_samples_admitted(self):
        self.assertEqual(gate.assess([sample() for _ in range(3)], "runner_entry"),
                         ("runner_capacity_admitted", []))

    def test_load_is_not_evidence_of_actual_slow_operation(self):
        # Actual admission history, with synthetic adequate measurements for
        # fields the old gate did not collect. Not a historical readiness claim.
        for loads, lags in [
            ([101.05, 93.04, 85.91], [.001, 0, .001]),
            ([84.32, 77.64, 71.51], [.001, .059, .045]),
            ([126.66, 196.46, 371.91], [.1, .1, .1]),
        ]:
            rows = [sample(load=load, lag=lag) for load, lag in zip(loads, lags)]
            self.assertEqual(gate.assess(rows, "runner_entry"), ("runner_capacity_admitted", []))

    def test_each_sustained_slow_operation_blocks_even_with_low_load(self):
        for phase in gate.PHASES:
            for metric, (soft, _) in gate.limits(phase).items():
                with self.subTest(phase=phase, metric=metric):
                    rows = [sample(phase, **{metric: soft + .1}),
                            sample(phase), sample(phase, **{metric: soft + .1})]
                    self.assertEqual(gate.assess(rows, phase), ("runner_capacity_unfit", [metric]))

    def test_single_moderate_spike_is_recorded_but_not_sustained(self):
        rows = [sample(lag=2.1), sample(), sample()]
        self.assertEqual(gate.assess(rows, "runner_entry"), ("runner_capacity_admitted", []))

    def test_single_extreme_spike_blocks(self):
        for metric, (_, hard) in gate.limits("before_xcode").items():
            rows = [sample("before_xcode"), sample("before_xcode", **{metric: hard}),
                    sample("before_xcode")]
            self.assertEqual(gate.assess(rows, "before_xcode"), ("runner_capacity_unfit", [metric]))

    def test_real_archived_postgres_elapsed_windows(self):
        # From artifact 18069801119 (healthy backend-only run) and 18073253587.
        # Apply ONLY the DB criterion, not a fictional complete host verdict.
        for metric, baseline, impaired in (
            ("postgres_tcp_seconds", [.015, .014, .014], [2.998, .272, 3.846]),
            ("postgres_socket_seconds", [.005, .006, .006], [3.257, .024, 3.382]),
        ):
            threshold = gate.RUNTIME_LIMITS[metric]
            self.assertFalse(gate.assess_metric(baseline, threshold))
            self.assertTrue(gate.assess_metric(impaired, threshold))
            self.assertFalse(gate.assess_metric([.05, .06, 5.971], threshold))

    def test_missing_and_invalid_measurements_fail_closed(self):
        self.assertEqual(gate.assess([sample()], "runner_entry"),
                         ("missing_performance_observations", []))
        for value in (float("nan"), float("inf"), -1, "private", True, None):
            rows = [sample(), sample(scratch_seconds=value), sample()]
            self.assertEqual(gate.assess(rows, "runner_entry"), ("invalid_performance_observation", []))
        for row in (sample(cpu=0), {**sample(), "unexpected": 1}, {"load_1": 8}):
            self.assertEqual(gate.assess([sample(), row, sample()], "runner_entry"),
                             ("invalid_performance_observation", []))
        self.assertEqual(gate.assess([sample() for _ in range(3)], "before_driver"),
                         ("invalid_performance_observation", []))

    def test_real_entry_probe_operations_and_cleanup(self):
        # No macOS claim: exercise real local scratch, CPU and loopback on Linux.
        with tempfile.TemporaryDirectory() as tmp, patch.object(gate, "INTERVAL_SECONDS", .01):
            root = Path(tmp)
            with patch.object(gate, "runtime_probes", side_effect=AssertionError):
                record = gate.collect_sample("runner_entry", root)
            self.assertIsNone(record["failed_probe"])
            self.assertEqual(set(record["measurements"]), {"logical_cpus", "load_1", *gate.ENTRY_LIMITS})
            self.assertFalse(list(root.iterdir()))
            # Source CI must not assert the Linux host's performance; actual
            # Intel admission is based on the separate three-sample check.
            self.assertTrue(all(gate.valid_number(v) for v in record["measurements"].values()))

    def test_runtime_requires_every_probe_and_failure_keeps_partial(self):
        for phase in ("before_driver", "before_xcode"):
            with tempfile.TemporaryDirectory() as tmp, patch.object(gate, "INTERVAL_SECONDS", .01):
                probes = {metric: Mock(return_value=.01) for metric in gate.RUNTIME_LIMITS}
                with patch.object(gate, "runtime_probes", return_value=probes):
                    record = gate.collect_sample(phase, Path(tmp))
                    self.assertIsNone(record["failed_probe"])
                    for probe in probes.values():
                        probe.assert_called_once_with()
                    probes["proxy_https_seconds"].side_effect = RuntimeError("private")
                    record = gate.collect_sample(phase, Path(tmp))
                    self.assertEqual(record["failed_probe"], "proxy_https_seconds")
                    self.assertNotIn("private", json.dumps(record))
                    self.assertNotIn("simulator_seconds", record["measurements"])

    def test_http_and_verified_https_require_contract_no_redirect(self):
        for https, field, value, port, path in (
            (False, "datastore", "postgresql", 18000, "/api/health"),
            (True, "ready", True, 18443, "/__ios_probe/health"),
        ):
            conn = Mock()
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({field: value}).encode()
            with patch.object(gate.http.client, "HTTPSConnection" if https else "HTTPConnection",
                              return_value=conn) as connect, patch.object(gate.ssl, "create_default_context") as ctx:
                gate.health_probe(https, Path("synthetic-ca.crt"))
                self.assertEqual(connect.call_args.args, ("127.0.0.1", port))
                if https:
                    ctx.assert_called_once_with(cafile="synthetic-ca.crt")
                    self.assertIs(connect.call_args.kwargs["context"], ctx.return_value)
                conn.request.assert_called_once_with("GET", path)
                for status, content in ((302, b""), (200, b"{}"), (200, b"x"*16385), (200, b"not-json")):
                    response.status, response.read.return_value = status, content
                    with self.assertRaises((ValueError, KeyError)):
                        gate.health_probe(https, Path("synthetic-ca.crt"))
                self.assertEqual(conn.close.call_count, 5)

    def test_simulator_read_only_and_command_failure(self):
        device = "12345678-1234-1234-1234-123456789abc"
        with patch.object(gate.subprocess, "run") as run:
            run.return_value.stdout = b"/private/not-logged"
            gate.simulator_probe(device)
            run.assert_called_once_with(["xcrun", "simctl", "getenv", device, "HOME"],
                                        capture_output=True, timeout=8, check=True)
            run.return_value.stdout = b""
            with self.assertRaises(ValueError):
                gate.simulator_probe(device)
            with self.assertRaises(ValueError):
                gate.simulator_probe("booted")

    def test_postgres_read_only_query_and_both_transport_paths(self):
        db, pg_socket = object(), object()
        with patch("diagnose_postgres_concurrency.db_connect") as connect:
            conn = connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.return_value = (1,)
            for transport in ("tcp", "socket"):
                gate.postgres_probe(db, pg_socket, transport)
                connect.assert_called_with(db, pg_socket, transport, "inhuis_diag_readiness_" + transport)
                conn.execute.assert_called_with("SELECT 1")
            conn.execute.return_value.fetchone.return_value = (0,)
            with self.assertRaises(ValueError):
                gate.postgres_probe(db, pg_socket, "tcp")

    def test_failed_or_timed_out_sample_never_retried_and_no_raw_error(self):
        for side_effect, expected in (
            ([(sample(), "scratch_seconds")], "scratch_seconds"),
            (subprocess.TimeoutExpired("private", 25), "sample_deadline"),
            (ValueError("private"), "measurement_unavailable"),
        ):
            with tempfile.TemporaryDirectory() as tmp, patch.object(gate, "guard", return_value=Path(tmp)), \
                    patch.object(gate, "isolated_sample", side_effect=side_effect) as probe, patch("builtins.print"):
                self.assertEqual(gate.main("runner_entry"), 1)
                probe.assert_called_once()
                path = Path(tmp) / "inhuis-ios-postgres-diagnostic/runner-admission.jsonl"
                raw = path.read_text()
                self.assertNotIn("private", raw)
                self.assertEqual(json.loads(raw)["failed_probe"], expected)
                self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_no_local_or_other_branch_execution(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(RuntimeError):
                gate.main("runner_entry")

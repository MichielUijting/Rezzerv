import unittest
from unittest.mock import patch
from admit_native_host import assess, main


def sample(load, cpu=4, lag=0.1):
    return {"load_1": load, "logical_cpus": cpu, "scheduler_overrun_seconds": lag}


class HostAdmissionContract(unittest.TestCase):
    def test_baseline_like_samples_admitted(self):
        self.assertEqual(assess([sample(13.78), sample(14), sample(12)]), "runner_capacity_admitted")

    def test_observed_failed_runner_rejected(self):
        self.assertEqual(assess([sample(126.66), sample(196.46), sample(371.91)]), "runner_capacity_unfit")

    def test_intermediate_overload_not_passed(self):
        self.assertEqual(assess([sample(12), sample(32), sample(8)]), "runner_capacity_unfit")

    def test_scheduler_stall_not_passed(self):
        self.assertEqual(assess([sample(8), sample(8, lag=2.1), sample(8)]), "runner_capacity_unfit")

    def test_missing_and_invalid_measurements_fail_closed(self):
        self.assertEqual(assess([sample(8)]), "missing_capacity_observations")
        for value in (float("nan"), -1, "private"):
            self.assertEqual(assess([sample(8), sample(value), sample(8)]), "invalid_capacity_observation")
        self.assertEqual(assess([sample(8), sample(8,cpu=0), sample(8)]), "invalid_capacity_observation")

    def test_no_local_or_other_branch_execution(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(RuntimeError):
                main("runner_entry")

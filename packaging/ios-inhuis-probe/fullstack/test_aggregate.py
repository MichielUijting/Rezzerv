"""Cheap exact-candidate tests for the three-shard iPhone proof aggregator."""
import json
from pathlib import Path
import tempfile
import unittest

from aggregate import aggregate, GROUPS

HEAD = "a" * 40
STATUS_GREEN = {"backend": "success", "app": "success", "functional": "success"}
STATUS_RED = {"backend": "success", "app": "success", "functional": "failure"}


class AggregateContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.matrix = {"include": [{"slot": 1, "groups": ["inventory"]},
                                   {"slot": 2, "groups": ["kassa"]}]}
        self.selected = ["inventory", "kassa"]
        self.carried = [g for g in GROUPS if g not in self.selected]
        self.proofs = {g: {"head": "b" * 40, "run_id": "123", "run_attempt": 1}
                       for g in self.carried}
        for shard in self.matrix["include"]:
            self.write(shard)

    def write(self, shard, exit_code=0, head=HEAD):
        slot = shard["slot"]
        file = self.root / f"inhuis-ios-group-results-{slot}" / "group-results.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({
            "head": head, "run_id": "999", "run_attempt": 1,
            "slot": slot, "selected": shard["groups"], "carried": [],
            "results": {g: {"group": g, "exit_code": exit_code, "total_seconds": 2}
                        for g in shard["groups"]},
            "shared_setup_seconds": 5, "batch_seconds": 10, "timings": {},
        }))
        return file

    def check(self, statuses=STATUS_GREEN, **overrides):
        params = dict(root=self.root, selected=self.selected, carried=self.carried,
                      proofs=self.proofs, matrix=self.matrix, head=HEAD,
                      run_id="999", attempt=1, statuses=statuses)
        params.update(overrides)
        return aggregate(**params)

    def test_exact_two_failed_groups_parallel_and_four_green_carried(self):
        summary, failed = self.check()
        self.assertFalse(failed)
        self.assertEqual(len(summary["results"]), 2)
        self.assertEqual(set(summary["provenance"]), set(GROUPS))
        self.assertEqual(summary["provenance"]["account"]["head"], "b" * 40)
        self.assertEqual(summary["provenance"]["kassa"]["head"], HEAD)

    def test_failing_group_keeps_evidence_and_cannot_turn_green(self):
        self.write(self.matrix["include"][1], exit_code=1)
        summary, failed = self.check(statuses=STATUS_RED)
        self.assertTrue(failed)
        self.assertEqual(summary["results"]["kassa"]["exit_code"], 1)
        self.assertNotIn("kassa", summary["provenance"])
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.check(statuses=STATUS_GREEN)

    def test_wrong_head_attempt_missing_or_duplicate_group_fail_closed(self):
        file = self.write(self.matrix["include"][1], head="c" * 40)
        with self.assertRaisesRegex(ValueError, "wrong run"):
            self.check()
        file.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.check()
        self.write(self.matrix["include"][1])
        matrix = {"include": [{"slot": 1, "groups": ["inventory"]},
                              {"slot": 2, "groups": ["inventory", "kassa"]}]}
        with self.assertRaisesRegex(ValueError, "duplicated"):
            self.check(matrix=matrix)
        with self.assertRaisesRegex(ValueError, "unverified prior attempt"):
            self.check(attempt=2)

    def test_mixed_attempts_keep_original_provenance(self):
        file = self.write(self.matrix["include"][1])
        data = json.loads(file.read_text())
        data["run_attempt"] = 5
        file.write_text(json.dumps(data))
        summary, failed = self.check(attempt=5, verify_origin=lambda a, s, c: (a, s, c) == (1, 1, "success"))
        self.assertFalse(failed)
        self.assertEqual(summary["provenance"]["inventory"]["run_attempt"], 1)
        self.assertEqual(summary["provenance"]["kassa"]["run_attempt"], 5)
        with self.assertRaisesRegex(ValueError, "unverified prior attempt"):
            self.check(attempt=5, verify_origin=lambda *args: False)
        with self.assertRaisesRegex(ValueError, "wrong run"):
            self.check(attempt=4, verify_origin=lambda *args: True)

    def test_unproven_carry_and_safety_gate_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "carry proof"):
            self.check(proofs={})
        with self.assertRaisesRegex(ValueError, "source-run"):
            self.check(proofs={**self.proofs, "account": {"head": "invalid"}})
        with self.assertRaisesRegex(ValueError, "backend validation"):
            self.check(statuses={**STATUS_GREEN, "backend": "failure"})

    def test_full_final_coverage_only_with_all_six(self):
        groups = list(GROUPS)
        matrix = {"include": [
            {"slot": 1, "groups": ["account", "almost"]},
            {"slot": 2, "groups": ["shopping", "native"]},
            {"slot": 3, "groups": ["inventory", "kassa"]},
        ]}
        for shard in matrix["include"]:
            self.write(shard)
        summary, failed = self.check(selected=groups, carried=[], proofs={}, matrix=matrix)
        self.assertFalse(failed)
        self.assertEqual(set(summary["results"]), set(GROUPS))


if __name__ == "__main__":
    unittest.main()

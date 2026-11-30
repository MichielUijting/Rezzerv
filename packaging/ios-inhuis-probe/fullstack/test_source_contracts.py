"""Cheap parsed source, ordering and proof-coverage contracts before Mac CI."""
import ast
import json
from pathlib import Path
import re
import unittest

from diagnostics import OPERATIONS
from plan import GROUPS, STAGE_GROUP

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "packaging/ios-inhuis-probe/fullstack"
MANIFEST = ROOT / "quality/ci/long_running_test_contracts.json"


def server_group_steps(source):
    """Evaluate the known, side-effect-free list/slice AST; never import the live server."""
    module = ast.parse(source)
    assignments = {target.id: node.value for node in module.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    full = ast.literal_eval(assignments["FULL_STEPS"])
    group_dict = assignments["GROUP_STEPS"]
    if not isinstance(group_dict, ast.Dict):
        raise AssertionError("Group map must remain statically auditable")
    result = {}
    for key_node, value in zip(group_dict.keys, group_dict.values):
        key = ast.literal_eval(key_node)
        if isinstance(value, ast.Name) and value.id == "FULL_STEPS":
            result[key] = list(full)
        elif isinstance(value, ast.Subscript) and isinstance(value.value, ast.Name) and value.value.id == "FULL_STEPS" and isinstance(value.slice, ast.Slice):
            lower = ast.literal_eval(value.slice.lower) if value.slice.lower else None
            upper = ast.literal_eval(value.slice.upper) if value.slice.upper else None
            result[key] = full[lower:upper]
        else:
            result[key] = ast.literal_eval(value)
    return result


class SourceArchitectureContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = (PROBE / "driver.js").read_text(encoding="utf-8")
        cls.server = (PROBE / "serve.py").read_text(encoding="utf-8")
        cls.groups = json.loads(MANIFEST.read_text(encoding="utf-8"))["long_running_tests"][0]["groups"]

    def test_every_stage_is_classified_and_traced(self):
        stages = set(re.findall(r"(?:if|else if)\s*\(stage === '([^']+)'\)", self.driver))
        self.assertGreaterEqual(len(stages), 30)
        self.assertEqual(stages, set(STAGE_GROUP))
        trace_names = set(re.findall(r'"([a-z][a-z0-9-]+)"', self.server.split("stages = {", 1)[1].split("}", 1)[0]))
        self.assertTrue(stages <= trace_names, sorted(stages - trace_names))

    def test_group_registry_matches_server_slices_and_every_driver_checkpoint(self):
        actual = server_group_steps(self.server)
        self.assertEqual(set(actual), {"full", *GROUPS})
        self.assertEqual(actual["full"], [s for g in GROUPS if g != "native" for s in self.groups[g]])
        for group in GROUPS:
            with self.subTest(group=group):
                self.assertEqual(actual[group], self.groups[group])
        checkpoints = set(re.findall(r"\bcheckpoint\('([^']+)'\)", self.driver))
        expected = {step for steps in self.groups.values() for step in steps}
        self.assertEqual(checkpoints, expected)

    def test_every_direct_phase_marker_has_a_safe_diagnostic_name(self):
        labels = set(re.findall(r"\bmark\('([^']+)'\)", self.driver))
        self.assertGreaterEqual(len(labels), 8)
        self.assertTrue(labels <= OPERATIONS, sorted(labels - OPERATIONS))

    def test_high_risk_ui_selectors_are_grounded_in_real_components(self):
        article = (ROOT / "frontend/src/features/articles/MobileArticlePage.jsx").read_text(encoding="utf-8")
        kassa = (ROOT / "frontend/src/features/kassa/MobileKassa.jsx").read_text(encoding="utf-8")
        for prop in ("increaseTestId", "decreaseTestId", "valueTestId"):
            expected = {"increaseTestId": "mobile-article-stock-plus",
                        "decreaseTestId": "mobile-article-stock-minus",
                        "valueTestId": "mobile-article-stock-value"}[prop]
            self.assertIn(prop + '="' + expected + '"', article)
            self.assertIn("'" + expected + "'", self.driver)
        for expected in ("mobile-kassa-list", "mobile-kassa-detail", "mobile-kassa-receipt-"):
            self.assertIn(expected, kassa)
            self.assertIn(expected, self.driver)
        self.assertIn("receipt_lines", kassa)
        self.assertIn("receipt_lines", self.driver)


if __name__ == "__main__":
    unittest.main()

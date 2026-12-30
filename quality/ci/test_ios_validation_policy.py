"""Contract tests for the explicit deferral path, not iOS functional proof."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ios_validation_policy", ROOT / "quality/ci/ios_validation_policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def needs():
    result = {job: {"result": "skipped"} for job in policy.HEAVY}
    result.update({
        "impact": {"result": "success", "outputs": {"required": "true"}},
        "reuse-plan": {"result": "success", "outputs": {"action": "deferred"}},
        "preflight": {"result": "success", "outputs": {"execution": "deferred"}},
    })
    return result


class IosValidationPolicyTest(unittest.TestCase):
    def test_strict_policy_modes_and_malformed_policy(self):
        data = json.loads(policy.POLICY.read_text())
        self.assertIn(policy.mode(), ("required", "deferred"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"
            for mode in ("required", "deferred"):
                data["ios_native_validation"]["mode"] = mode
                path.write_text(json.dumps(data))
                self.assertEqual(policy.mode(path), mode)
            data["ios_native_validation"]["mode"] = "skip"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                policy.mode(path)
            del data["ios_native_validation"]
            path.write_text(json.dumps(data))
            with self.assertRaises(KeyError):
                policy.mode(path)

    def test_exact_deferred_success_is_explicitly_unproven(self):
        self.assertEqual(policy.verify_deferred(needs(), "deferred", "a"*40, "a"*40),
                         "IOS_NATIVE_DEFERRED_UNPROVEN")

    def test_different_sha_or_required_policy_cannot_defer(self):
        for mode, checkout, candidate in (
            ("required", "a"*40, "a"*40), ("deferred", "b"*40, "a"*40),
            ("deferred", "", ""),
        ):
            with self.subTest(mode=mode, checkout=checkout):
                with self.assertRaises(ValueError):
                    policy.verify_deferred(needs(), mode, checkout, candidate)

    def test_all_preconditions_and_heavy_skip_are_required(self):
        for job in needs():
            for bad in ("failure", "cancelled", "success" if job in policy.HEAVY else "skipped"):
                value = needs()
                value[job]["result"] = bad
                with self.subTest(job=job, bad=bad):
                    with self.assertRaises(ValueError):
                        policy.verify_deferred(value, "deferred", "a"*40, "a"*40)
        for job, output in (("impact", "required"), ("reuse-plan", "action"), ("preflight", "execution")):
            value = needs()
            value[job]["outputs"][output] = "unknown"
            with self.assertRaises(ValueError):
                policy.verify_deferred(value, "deferred", "a"*40, "a"*40)

    def test_workflow_obeys_policy_without_minting_native_proof(self):
        source = (ROOT / ".github/workflows/ios-inhuis-feasibility.yml").read_text()
        import re
        chunks = re.split(r"(?m)^  ([\w-]+):\n", source.split("\njobs:\n", 1)[1])
        jobs = dict(zip(chunks[1::2], chunks[2::2]))
        self.assertIn("|| needs.reuse-plan.outputs.action == 'deferred'", jobs["preflight"])
        self.assertIn("python -m unittest discover -s packaging/ios-inhuis-probe/fullstack", jobs["preflight"])
        self.assertIn("npm audit --audit-level=high", jobs["preflight"])
        self.assertIn("if: needs.reuse-plan.outputs.action == 'execute'\n        id: plan", jobs["preflight"])
        self.assertIn("python quality/ci/ios_validation_policy.py plan", jobs["reuse-plan"])
        self.assertIn("if: steps.policy.outputs.mode == 'required'\n        id: native", jobs["reuse-plan"])
        self.assertIn("if: steps.policy.outputs.mode == 'required'\n        with:\n          name: inhuis-native-context", jobs["reuse-plan"])
        for job in policy.HEAVY:
            with self.subTest(job=job):
                condition = re.search(r"(?m)^    if: (.*)$", jobs[job]).group(1)
                self.assertIn("needs.preflight.outputs.execution == 'execute'", condition)
        for job, body in jobs.items():
            if "runs-on: " in body and "macos-26" in body:
                self.assertIn(job, policy.HEAVY)
        final = jobs["native-proof"]
        self.assertIn("if: needs.impact.outputs.required == 'true' && needs.reuse-plan.outputs.action == 'deferred'", final)
        self.assertIn("python quality/ci/ios_validation_policy.py verify-deferred", final)
        self.assertIn("name: Verify original or reused native proof\n        if: needs.impact.outputs.required == 'true' && needs.reuse-plan.outputs.action != 'deferred'", final)
        self.assertIn("id: proof-file\n        if: needs.impact.outputs.required == 'true' && needs.reuse-plan.outputs.action != 'deferred'", final)
        self.assertIn("if: steps.proof-file.outputs.complete == 'true'", final)


if __name__ == "__main__":
    unittest.main()

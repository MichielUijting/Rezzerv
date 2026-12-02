"""Low-cost evidence contracts for failed and successful native test groups."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent

class PhaseTimingAndMutationTests(unittest.TestCase):
    def test_timing_written_for_failed_groups_not_only_success(self):
        runner = (ROOT / "run.sh").read_text(encoding="utf-8")
        cleanup = runner.split("group_cleanup() {", 1)[1].split("trap group_cleanup EXIT", 1)[0]
        self.assertIn("group-timing.json", cleanup)
        for field in ("database_seconds", "backend_seconds", "fixtures_seconds", "https_seconds",
                      "simulator_install_seconds", "functional_and_verify_seconds"):
            self.assertIn(field, cleanup)
        self.assertIn("postgres_init_seconds", runner)
        self.assertIn("simulator_prep_end_seconds", runner)

    def test_mutation_status_never_logs_identifying_payload(self):
        server = (ROOT / "serve.py").read_text(encoding="utf-8")
        self.assertIn("INHUIS_IOS_API_RESULT", server)
        self.assertIn("scope={scope} status={response.status}", server)
        self.assertIn("scope = \"inventory_write\"", server)
        self.assertIn("scope = \"kassa_write\"", server)

if __name__ == "__main__":
    unittest.main()

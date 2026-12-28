import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from screenshot_capture import capture, preflight, PNG_SIGNATURE, CAPTURE_TIMEOUT


class ScreenshotCaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.image = root / "screen.png"
        self.evidence = root / "timing.jsonl"

    def outcomes(self):
        return [json.loads(line)["outcome"] for line in self.evidence.read_text().splitlines()]

    def success(self, cmd, **kwargs):
        self.assertEqual(kwargs["timeout"], CAPTURE_TIMEOUT)
        self.assertEqual(cmd[:5], ["xcrun", "simctl", "io", "device", "screenshot"])
        Path(cmd[-1]).write_bytes(PNG_SIGNATURE + b"fixture")

    @patch("screenshot_capture.subprocess.run")
    def test_exact_capture_and_valid_image(self, run):
        run.side_effect = self.success
        self.assertTrue(capture("device", self.image, self.evidence, "01-login"))
        self.assertTrue(self.image.exists())
        self.assertEqual(self.outcomes(), ["ok"])

    @patch("screenshot_capture.subprocess.run")
    def test_stale_image_cannot_mask_timeout(self, run):
        self.image.write_bytes(PNG_SIGNATURE + b"stale")
        run.side_effect = subprocess.TimeoutExpired("simctl", CAPTURE_TIMEOUT)
        self.assertFalse(capture("device", self.image, self.evidence, "01-login"))
        self.assertFalse(self.image.exists())
        self.assertEqual(self.outcomes(), ["timeout"])

    @patch("screenshot_capture.subprocess.run")
    def test_invalid_image_fails_closed(self, run):
        run.side_effect = lambda cmd, **kw: Path(cmd[-1]).write_bytes(b"partial")
        self.assertFalse(capture("device", self.image, self.evidence, "01-login"))
        self.assertFalse(self.image.exists())
        self.assertEqual(self.outcomes(), ["invalid_image"])

    @patch("screenshot_capture.time.sleep")
    @patch("screenshot_capture.subprocess.run")
    def test_preflight_recovers_before_driver_without_evidence_image(self, run, sleep):
        run.side_effect = [subprocess.TimeoutExpired("simctl", 15),
                           subprocess.CalledProcessError(2, "simctl"), None]
        effects = iter(run.side_effect)
        def attempt(cmd, **kwargs):
            result = next(effects)
            if isinstance(result, Exception):
                raise result
            return self.success(cmd, **kwargs)
        run.side_effect = attempt
        self.assertTrue(preflight("device", self.image, self.evidence))
        self.assertEqual(run.call_count, 3)
        self.assertEqual(self.outcomes(), ["timeout", "command_failed", "ok"])
        self.assertFalse(self.image.exists())

    @patch("screenshot_capture.time.sleep")
    @patch("screenshot_capture.subprocess.run")
    def test_persistent_screenshot_failure_stops_preflight(self, run, sleep):
        run.side_effect = subprocess.TimeoutExpired("simctl", 15)
        self.assertFalse(preflight("device", self.image, self.evidence))
        self.assertEqual(run.call_count, 3)
        self.assertFalse(self.image.exists())

if __name__ == "__main__":
    unittest.main()

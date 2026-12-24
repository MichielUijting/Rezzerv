import unittest
from startup_diagnostics import summarize

class StartupDiagnosticsTest(unittest.TestCase):
    def test_structural_traceback_without_credentials(self):
        raw = '  File "/tmp/backend/app/main.py", line 18, in <module>\n    secret = "private"\nRuntimeError: password=private\n'
        result = summarize(raw)
        self.assertIn("backend/app/main.py:18", result)
        self.assertIn("RuntimeError", result)
        self.assertNotIn("private", result)
    def test_missing_dependency(self):
        self.assertIn("missing module: paddle", summarize("ModuleNotFoundError: No module named 'paddle'"))
    def test_no_traceback(self):
        self.assertNotIn("sensitive", summarize("INFO: sensitive"))

    def test_watchdog_frames_and_bounded_safe_stage_markers(self):
        raw = (
            "INHUIS_IOS_BACKEND_STARTUP_STAGE=import\n"
            "Timeout (0:01:00)!\n"
            'Thread 0x1234 (most recent call first):\n'
            '  File "/tmp/backend/app/session_entrypoint.py", line 14, in <module>\n'
            "INHUIS_IOS_BACKEND_STARTUP_STAGE=private-secret\n"
            "password=private-secret\n"
        )
        result = summarize(raw)
        self.assertIn("INHUIS_IOS_BACKEND_STARTUP_STAGE=import", result)
        self.assertIn("startup watchdog: Python stack after 60 seconds", result)
        self.assertIn("backend/app/session_entrypoint.py:14", result)
        self.assertNotIn("private-secret", result)

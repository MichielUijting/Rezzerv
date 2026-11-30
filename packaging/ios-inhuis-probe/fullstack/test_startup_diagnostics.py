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

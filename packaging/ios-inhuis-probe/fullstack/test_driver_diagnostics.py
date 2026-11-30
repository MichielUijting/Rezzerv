import unittest
from diagnostics import safe_driver_error

class DriverDiagnosticTest(unittest.TestCase):
    def test_known_operation(self):
        result = safe_driver_error({"step":"09-winkelen","operation":"shopping quantity UI","kind":"Error","line":258}, ["09-winkelen"])
        self.assertEqual(result, {"step":"09-winkelen","operation":"shopping quantity UI","kind":"Error","line":258})

    def test_untrusted_payload_is_not_logged(self):
        result = safe_driver_error({"step":"private@example.invalid","operation":"secret token","kind":"private","line":-1,"password":"secret"}, ["09-winkelen"])
        self.assertEqual(result, {"step":"driver","operation":"unclassified operation","kind":"Unknown","line":0})

    def test_malformed_types(self):
        result = safe_driver_error({"step":[],"operation":{},"kind":[],"line":True}, [])
        self.assertEqual(result, {"step":"driver","operation":"unclassified operation","kind":"Unknown","line":0})

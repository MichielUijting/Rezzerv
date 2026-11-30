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

    def test_geometry_only_contains_bounded_numeric_measurements(self):
        result = safe_driver_error({"step":"09-winkelen", "operation":"safe area bottom navigation",
            "geometry":{"innerHeight":844,"actionBottom":830.123,"allowedBottom":811,
                        "visualHeight":"private","offsetTop":True,"scale":float("inf"),
                        "unknown":42,"bottomInset":-10001}}, ["09-winkelen"])
        self.assertEqual(result["operation"], "safe area bottom navigation")
        self.assertEqual(result["geometry"], {"innerHeight":844,"actionBottom":830.12,"allowedBottom":811})

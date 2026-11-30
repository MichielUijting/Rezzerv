import unittest
from diagnostics import safe_driver_error

class NewDiagnosticEvidenceTests(unittest.TestCase):
    def test_kassa_operation_and_safe_http_status(self):
        result=safe_driver_error({"step":"16-kassa-bonnen","operation":"Kassa line PATCH","kind":"Error","line":19,"lastApi":{"scope":"kassa","status":200},"cookies":"PRIVATE"},["16-kassa-bonnen"])
        self.assertEqual(result["operation"],"Kassa line PATCH")
        self.assertEqual(result["last_api"],{"scope":"kassa","status":200})
        self.assertNotIn("cookies",result)
    def test_stock_expected_observed_bounded(self):
        result=safe_driver_error({"step":"13-artikeldetail","operation":"increment stock persisted","lastApi":{"scope":"inventory","status":200},"stockProbe":{"expected":4,"observed":3},"path":"/private"},["13-artikeldetail"])
        self.assertEqual(result["stock_probe"],{"expected":4,"observed":3})
        self.assertNotIn("path",result)

    def test_dynamic_fixture_selector_is_named_but_identifier_redacted(self):
        from diagnostics import DYNAMIC_PREFIXES
        for prefix in DYNAMIC_PREFIXES:
            result = safe_driver_error({"step":"16-kassa-bonnen",
                "operation":prefix+"private-fixture-123", "kind":"Error"}, ["16-kassa-bonnen"])
            self.assertEqual(result["operation"], prefix+"[id]")
            self.assertNotIn("private-fixture-123", str(result))
        unsafe = safe_driver_error({"step":"16-kassa-bonnen",
            "operation":"mobile-kassa-receipt-private@example.org", "kind":"Error"}, ["16-kassa-bonnen"])
        self.assertEqual(unsafe["operation"], "unclassified operation")

    def test_all_critical_later_phase_operations_are_classified(self):
        from diagnostics import OPERATIONS
        for label in ("Kassa line PATCH", "Kassa added line", "group completion confirmation",
                      "Almost-out thresholds persisted", "Almost-out correction saved",
                      "Understandable inventory failure on network outage"):
            with self.subTest(label=label):
                self.assertIn(label, OPERATIONS)

import socket
import unittest
from policy import allowed_api, install_python_egress_guard

class PolicyTest(unittest.TestCase):
    def test_auth_and_read(self):
        self.assertTrue(allowed_api("POST", "/api/auth/register"))
        self.assertTrue(allowed_api("POST", "/api/auth/login"))
        self.assertTrue(allowed_api("GET", "/api/session"))
        self.assertTrue(allowed_api("GET", "/api/voorraad/mobile-page?page=1"))
        self.assertTrue(allowed_api("GET", "/api/receipts/retailers/history-progress"))
        self.assertTrue(allowed_api("PUT", "/api/onboarding/stores/selection", b'{"selected":[]}'))

    def test_scoped_functional_writes(self):
        self.assertTrue(allowed_api("POST", "/api/shopping-list/items"))
        self.assertTrue(allowed_api("PUT", "/api/shopping-list/items/synthetic-id"))
        self.assertTrue(allowed_api("DELETE", "/api/shopping-list/items/synthetic-id"))
        self.assertTrue(allowed_api("POST", "/api/shopping-list/complete"))
        self.assertTrue(allowed_api("POST", "/api/household-articles/canonical-day-bananas/inventory-events",
            b'{"inventory_id":"p0-unpacking-day-article-inventory","article_name":"Bananen","event_type":"adjustment","note":"Exact aantal aangepast via mobiel artikeldetail.","quantity":3.75}'))
        self.assertTrue(allowed_api("PUT", "/api/household/almost-out-settings"))
        self.assertTrue(allowed_api("POST", "/api/purchase-import-batches/p0-unpacking-day-article-batch/process"))
        review = "/api/purchase-import-lines/p0-unpacking-day-article-line/review"
        self.assertTrue(allowed_api("POST", review, b'{"review_decision":"selected"}'))
        self.assertFalse(allowed_api("POST", review, b'{"review_decision":"approved"}'))
        self.assertFalse(allowed_api("POST", "/api/purchase-import-lines/other/review", b'{"review_decision":"selected"}'))
        self.assertFalse(allowed_api("POST", "/api/purchase-import-batches/other/process"))
        self.assertFalse(allowed_api("DELETE", "/api/shopping-list/items/../../other"))
        self.assertFalse(allowed_api("POST", "/api/shopping-list/complete?external=1"))
        self.assertFalse(allowed_api("POST", "/api/household-articles/other/inventory-events",
            b'{"inventory_id":"p0-unpacking-day-article-inventory","quantity":3}'))
        self.assertFalse(allowed_api("POST", "/api/household-articles/canonical-day-bananas/inventory-events",
            b'{"inventory_id":"other","article_name":"Bananen","event_type":"adjustment","quantity":3.75}'))

    def test_canonical_unpacking_batch_reads_are_exact_fixture_only(self):
        for suffix, payload, wrong in (
            ("articles/inventory-handling/batch",
             b'{"household_article_ids":["canonical-day-bananas"]}',
             b'{"household_article_ids":["other"]}'),
            ("purchase-import-lines/inventory-handling-overrides/batch",
             b'{"purchase_import_line_ids":["p0-unpacking-day-article-line"]}',
             b'{"purchase_import_line_ids":["other"]}'),
        ):
            path = "/api/households/p0-unpacking-household/" + suffix
            self.assertTrue(allowed_api("POST", path, payload))
            self.assertFalse(allowed_api("POST", path, wrong))
            self.assertFalse(allowed_api("POST", path, b'{}'))
            self.assertFalse(allowed_api("POST", path, payload[:-1] + b',"extra":true}'))
            self.assertFalse(allowed_api("POST", path.replace("p0-unpacking-household", "other"), payload))
            self.assertFalse(allowed_api("POST", path + "?extra=1", payload))
            self.assertFalse(allowed_api("PUT", path, payload))

    def test_canonical_kassa_mutations(self):
        self.assertTrue(allowed_api("POST", "/api/receipts/f3-kassa-receipt-l4-review-uncertain/approve"))
        self.assertTrue(allowed_api("POST", "/api/receipts/f3-kassa-receipt-l4-review-financial/approve"))
        self.assertTrue(allowed_api("PATCH",
            "/api/receipts/f3-kassa-receipt-l4-review-uncertain/lines/f3-kassa-line-l4-review-uncertain-3",
            b'{"article_name":"Test - iOS gecontroleerd","is_validated":true}'))
        self.assertTrue(allowed_api("POST", "/api/receipts/f3-kassa-receipt-l4-review-financial/lines",
            b'{"article_name":"Inhuis iOS synthetische kassaregel","quantity":1,"unit":"stuks","unit_price":0,"line_total":0,"is_validated":true}'))
        self.assertFalse(allowed_api("POST", "/api/receipts/other/approve"))
        self.assertFalse(allowed_api("PATCH", "/api/receipts/f3-kassa-receipt-l4-review-financial/lines/id",
            b'{"article_name":"Test - iOS gecontroleerd","is_validated":true}'))

    def test_canonical_almost_out_changes(self):
        self.assertTrue(allowed_api("POST",
            "/api/household-articles/p0-almost-out-recalculation-article/inventory-events",
            b'{"inventory_id":"p0-almost-out-recalculation-inventory","article_name":"P0 Historische Herberekening","quantity":4,"event_type":"adjustment","note":"Exact aantal aangepast via mobiel artikeldetail."}'))
        self.assertFalse(allowed_api("POST",
            "/api/household-articles/p0-almost-out-recalculation-article/inventory-events",
            b'{"inventory_id":"unexpected","quantity":4}'))

    def test_almost_out_transfer_only_synthetic_household(self):
        path = "/api/households/p0-almost-out-recalculation-household/almost-out/"
        body = b'{"article_ids":["p0-almost-out-recalculation-article"]}'
        self.assertTrue(allowed_api("POST", path + "mark-in-shopping", body))
        self.assertFalse(allowed_api("POST", path + "mark-in-shopping", b'{"article_ids":["other"]}'))
        self.assertFalse(allowed_api("POST", path.replace("p0-almost-out-recalculation-household", "other") + "mark-in-shopping", body))
        self.assertTrue(allowed_api("POST", path + "restore"))
        self.assertFalse(allowed_api("POST", path + "restore", body))
        self.assertFalse(allowed_api("POST", path + "restore?other=1"))

    def test_retailer_writes_and_launch_denied(self):
        for method, path, body in [
            ("POST", "/api/receipts/retailers/ah/connect", b""),
            ("GET", "/api/receipts/retailers/ah/connect", b""),
            ("GET", "/api/receipts/retailers/lidl/history/begin", b""),
            ("POST", "/api/receipts/retailers/import-queue", b""),
            ("POST", "/api/store-connections", b""),
            ("PUT", "/api/onboarding/stores/selection", b'{"selected":["ah"]}'),
            ("GET", "/api/retailer/oauth/launch", b""),
            ("GET", "/api/receipts/retailers/%61h/connect", b""),
            ("GET", "https://example.com/api/session", b""),
            ("DELETE", "/api/auth/logout", b""),
        ]:
            with self.subTest(method=method, path=path):
                self.assertFalse(allowed_api(method, path, body))

    def test_python_egress_blocked_before_dns(self):
        install_python_egress_guard()
        with self.assertRaises(PermissionError):
            socket.getaddrinfo("external.invalid", 443)
        self.assertTrue(socket.getaddrinfo("127.0.0.1", 18443))

if __name__ == "__main__":
    unittest.main()

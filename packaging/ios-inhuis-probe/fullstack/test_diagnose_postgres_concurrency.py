import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from diagnose_postgres_concurrency import (
    api_call, assert_diagnostic_runtime, direct_probe, endpoint_paths, error_metadata, simultaneously,
)

class ProbeContract(unittest.TestCase):
    def test_denies_non_ci(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                assert_diagnostic_runtime()

    def test_sqlstate_and_reason_without_raw_text(self):
        exc = RuntimeError("password authentication failed for secret-user secret-password")
        exc.sqlstate = "28P01"
        self.assertEqual(error_metadata(exc), {
            "sqlstate": "28P01", "category": "authentication_failed"})

    def test_connection_error_no_sqlstate(self):
        self.assertEqual(error_metadata(RuntimeError("connection refused: secret-path")), {
            "sqlstate": None, "category": "connection_refused"})

    def test_unknown_error_redacted(self):
        exc = RuntimeError("secret DSN")
        exc.sqlstate = "unexpected large secret"
        self.assertEqual(error_metadata(exc), {"sqlstate": None, "category": "unclassified"})

    def test_real_paths(self):
        routes = endpoint_paths("fixture-id")
        self.assertEqual(routes["article"], "/api/household-articles/fixture-id?include_analysis=false")
        self.assertTrue(routes["inventory"].startswith("/api/dev/inventory-preview?household_article_id=fixture-id&include_gpc=false&_ts="))
        self.assertEqual(routes["onboarding"], "/api/onboarding")
        with self.assertRaises(ValueError):
            endpoint_paths("../foreign")

    def test_http_status_and_cookie_redaction(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "diagnostic.jsonl"
            response = Mock(status=200)
            response.read.return_value = b'{"value":"secret-body"}'
            response.getheaders.return_value = [("set-cookie", "session=secret-cookie; Secure")]
            client = Mock()
            client.getresponse.return_value = response
            with patch("diagnose_postgres_concurrency.http.client.HTTPConnection", return_value=client) as factory:
                ok, data, cookie = api_call(path, "article", endpoint_paths("fixture-id")["article"], "session=original-secret")
            self.assertTrue(ok)
            self.assertEqual(cookie, "session=secret-cookie")
            self.assertEqual(data["value"], "secret-body")
            factory.assert_called_once_with("127.0.0.1", 18000, timeout=45)
            self.assertNotIn("secret", path.read_text())
            self.assertEqual(json.loads(path.read_text().splitlines()[-1])["status"], 200)

    def test_direct_connection_failure_is_recorded_not_retried(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "diagnostic.jsonl"
            with patch("diagnose_postgres_concurrency.db_connect", side_effect=RuntimeError("connection refused: secret-path")) as conn:
                self.assertFalse(direct_probe(path, None, None, "tcp", "sequential"))
            conn.assert_called_once()
            self.assertNotIn("secret", path.read_text())
            self.assertEqual(json.loads(path.read_text().splitlines()[-1])["category"], "connection_refused")

    def test_parallel_overlap_and_independent_result(self):
        entered = threading.Barrier(3, timeout=2)
        def work(value):
            entered.wait()
            return value
        self.assertEqual(simultaneously([lambda: work(1), lambda: work(2), lambda: work(3)]), [1,2,3])

if __name__ == "__main__":
    unittest.main()

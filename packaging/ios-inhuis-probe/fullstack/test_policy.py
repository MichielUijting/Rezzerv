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

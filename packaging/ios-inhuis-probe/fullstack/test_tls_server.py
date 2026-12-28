"""Real sockets and CA checks, not a mock of the TLS concurrency failure."""
import contextlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from tls_server import WorkerTLSHTTPServer


class TLSConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "fixture.json").write_text("{}")
        # Use the actual Handler; only its fixture/workspace is synthetic.
        with patch.dict(os.environ, {"GITHUB_WORKSPACE": str(root), "IOS_CI_TMP": str(root),
                                     "IOS_CI_EVIDENCE": str(root), "IOS_CI_DEVICE": "fixture",
                                     "IOS_CI_GROUP": "account"}):
            spec = importlib.util.spec_from_file_location("tls_test_actual_handler", Path(__file__).with_name("serve.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        self.handler = module.Handler
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-keyout", str(root/"key.pem"), "-out", str(root/"cert.pem"),
                        "-days", "1", "-subj", "/CN=127.0.0.1",
                        "-addext", "subjectAltName=IP:127.0.0.1"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(root/"cert.pem", root/"key.pem")
        self.trust = ssl.create_default_context(cafile=str(root/"cert.pem"))
        self.accepting = threading.Event()
        handshake_entered = self.accepting

        class ObservedServer(WorkerTLSHTTPServer):
            def process_request_thread(self, request, client_address):
                handshake_entered.set()
                super().process_request_thread(request, client_address)

        self.server = ObservedServer(("127.0.0.1", 0), self.handler, context)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.finish)

    def finish(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, method="GET", target="/__ios_probe/health", context=None,
                host="127.0.0.1:18443"):
        with contextlib.closing(http.client.HTTPSConnection(
                "127.0.0.1", self.server.server_port, context=context or self.trust,
                timeout=3)) as client:
            client.request(method, target, headers={"Host": host})
            response = client.getresponse()
            return response.status, json.loads(response.read())

    def test_idle_tcp_cannot_block_health_or_security_checks(self):
        # Establish ordinary operation, then an incomplete TLS handshake.
        self.assertEqual(self.request(), (200, {"ready": True}))
        self.accepting.clear()
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=2) as idle:
            self.assertTrue(self.accepting.wait(2))
            # The peer remains connected and has never sent ClientHello.
            self.assertEqual(self.request(), (200, {"ready": True}))
            for method in ("GET", "POST"):
                self.assertEqual(self.request(method, "/api/receipts/retailers/ah/connect")[0], 403)
        self.assertEqual(self.request(), (200, {"ready": True}))

    def test_untrusted_certificate_and_plaintext_remain_rejected(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.request(context=ssl.create_default_context())
        # Plain HTTP cannot reach Handler, and cannot block other connections.
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=2) as raw:
            raw.sendall(b"GET /__ios_probe/health HTTP/1.1\r\nHost: 127.0.0.1:18443\r\n\r\n")
            try:
                reply = raw.recv(4096)
            except (ConnectionResetError, BrokenPipeError):
                reply = b""
            self.assertNotIn(b"HTTP/1.1 200", reply)
        self.assertEqual(self.request(), (200, {"ready": True}))
        self.assertEqual(self.request(host="invalid")[0], 403)

if __name__ == "__main__":
    unittest.main()

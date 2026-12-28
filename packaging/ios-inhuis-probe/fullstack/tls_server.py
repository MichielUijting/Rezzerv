"""Loopback HTTPS: isolate TLS handshakes from the connection accept loop."""
import ssl
from http.server import ThreadingHTTPServer


class WorkerTLSHTTPServer(ThreadingHTTPServer):
    """Perform TLS negotiation in the per-connection worker.

    Wrapping the listening socket causes SSLSocket.accept() to perform the
    handshake synchronously before ThreadingMixIn can allocate a worker. One
    peer which has opened TCP but not negotiated TLS then blocks every client.
    Keep the listening socket plain; never pass a plain connection to Handler.
    """
    def __init__(self, address, handler, context):
        self.tls_context = context
        super().__init__(address, handler)

    def process_request_thread(self, request, client_address):
        try:
            secure = self.tls_context.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError):
            # A failed/incomplete TLS connection affects only itself.
            request.close()
            return
        # The existing HTTP handler, origin, routing and security policy are
        # unchanged; the worker's standard cleanup owns the secure socket.
        super().process_request_thread(secure, client_address)

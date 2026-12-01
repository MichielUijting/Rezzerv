"""CI-only boundary for the native simulator's isolated full-stack proof."""
import ipaddress
import re
import socket
import sys
from urllib.parse import urlsplit

ORIGIN = "https://127.0.0.1:18443"
RETAILER_READS = frozenset({
    "/api/receipts/retailers/history-progress",
    "/api/receipts/retailers/ah/status",
    "/api/receipts/retailers/last-updated",
    "/api/receipts/retailers/lidl/import-window",
    "/api/receipts/retailers/pending-summary",
    "/api/receipts/retailers/import-queue",
})
AUTH_WRITES = frozenset({
    ("POST", "/api/auth/register"), ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"), ("POST", "/api/session/heartbeat"),
})
SENSITIVE_PATH = re.compile(
    r"(?:^|/)(?:oauth|connect|launch|sync|import|callback|refresh-token|"
    r"bookmarklet|external-search|lookup|webhook|inbound)(?:/|$)", re.I
)

def allowed_api(method, target, body=b""):
    """No integration mutations; unknown methods are denied, even on localhost."""
    u = urlsplit(target)
    path = u.path
    if u.scheme or u.netloc or u.fragment or not path.startswith("/api/"):
        return False
    if "%" in path or "\\" in path or "//" in path or ".." in path.split("/"):
        return False
    if (method, path) in AUTH_WRITES and not u.query:
        return True
    if method == "PUT" and path == "/api/onboarding/stores/selection" and not u.query:
        import json
        try:
            return json.loads(body) == {"selected": []}
        except (ValueError, UnicodeError):
            return False
    if not u.query:
        # The canonical Uitpakken fixture needs these two authorized batch
        # operations to resolve Direct consumption before and after processing.
        # The article operation also ensures the fixture's Direct location;
        # never permit arbitrary households, article IDs, or line IDs.
        unpack_batches = {
            "/api/households/p0-unpacking-household/articles/inventory-handling/batch":
                {"household_article_ids": ["canonical-day-bananas"]},
            "/api/households/p0-unpacking-household/purchase-import-lines/inventory-handling-overrides/batch":
                {"purchase_import_line_ids": ["p0-unpacking-day-article-line"]},
        }
        if method == "POST" and path in unpack_batches:
            import json
            try:
                return json.loads(body) == unpack_batches[path]
            except (ValueError, TypeError):
                return False
        # The real Uitpakken UI records a selected review decision before processing.
        # Permit that one synthetic line and no generic review write.
        if method == "POST" and path == "/api/purchase-import-lines/p0-unpacking-day-article-line/review":
            import json
            try:
                return json.loads(body) == {"review_decision": "selected"}
            except (ValueError, TypeError):
                return False
        if method == "POST" and path in {
            "/api/receipts/f3-kassa-receipt-l4-review-uncertain/approve",
            "/api/receipts/f3-kassa-receipt-l4-review-financial/approve",
        }:
            return not body
        if method == "PATCH" and re.fullmatch(
            r"/api/receipts/f3-kassa-receipt-l4-review-uncertain/lines/f3-kassa-line-l4-review-uncertain-[0-9]+", path):
            import json
            try:
                data = json.loads(body)
                return (set(data) == {"article_name", "is_validated"} and
                        data["is_validated"] is True and
                        isinstance(data["article_name"], str) and
                        data["article_name"].endswith(" - iOS gecontroleerd") and
                        len(data["article_name"]) <= 150)
            except (ValueError, TypeError, AttributeError):
                return False
        if method == "POST" and path == "/api/receipts/f3-kassa-receipt-l4-review-financial/lines":
            import json
            try:
                return json.loads(body) == {
                    "article_name": "Inhuis iOS synthetische kassaregel",
                    "quantity": 1, "unit": "stuks",
                    "unit_price": 0, "line_total": 0, "is_validated": True,
                }
            except (ValueError, TypeError):
                return False
        if method == "PUT" and path == "/api/household-articles/p0-almost-out-recalculation-article/settings":
            import json
            try:
                data = json.loads(body)
                return (isinstance(data, dict) and
                        data.get("min_stock") == 2 and data.get("ideal_stock") == 4 and
                        len(body) < 2000)
            except (ValueError, TypeError):
                return False
        if method == "POST" and path == "/api/household-articles/p0-almost-out-recalculation-article/inventory-events":
            import json
            try:
                return json.loads(body) == {
                    "inventory_id": "p0-almost-out-recalculation-inventory",
                    "article_name": "P0 Historische Herberekening",
                    "quantity": 4, "event_type": "adjustment",
                    "note": "Exact aantal aangepast via mobiel artikeldetail.",
                }
            except (ValueError, TypeError):
                return False
        if method == "POST" and path == "/api/household-articles/canonical-day-bananas/inventory-events":
            import json
            try:
                data = json.loads(body)
                return (data.get("inventory_id") == "p0-unpacking-day-article-inventory"
                        and data.get("article_name") == "Bananen"
                        and data.get("event_type") in ("consume", "adjustment")
                        and data.get("note") in (
                            "Voorraad verhoogd via mobiel artikeldetail.",
                            "Voorraad verlaagd via mobiel artikeldetail.",
                            "Exact aantal aangepast via mobiel artikeldetail.",
                        )
                        and type(data.get("quantity")) in (int, float)
                        and 0 <= data["quantity"] <= 10)
            except (ValueError, TypeError, AttributeError):
                return False
        if method == "POST" and path == "/api/households/p0-almost-out-recalculation-household/almost-out/mark-in-shopping":
            import json
            try:
                return json.loads(body) == {"article_ids": ["p0-almost-out-recalculation-article"]}
            except (ValueError, TypeError):
                return False
        if method == "POST" and path == "/api/households/p0-almost-out-recalculation-household/almost-out/restore":
            return not body
        if (method, path) in {("POST", "/api/shopping-list/items"),
                              ("POST", "/api/shopping-list/complete"),
                              ("PUT", "/api/household/almost-out-settings"),
                              ("POST", "/api/purchase-import-batches/p0-unpacking-day-article-batch/process")}:
            return True
        if method in ("PUT", "DELETE") and re.fullmatch(r"/api/shopping-list/items/[A-Za-z0-9_-]+", path):
            return True
    if method != "GET":
        return False
    if path.startswith("/api/receipts/retailers/"):
        return path in RETAILER_READS
    if path.startswith("/api/auth/") or SENSITIVE_PATH.search(path):
        return False
    return True

def loopback(host):
    if host in (None, "", "localhost", b"localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        return False

def install_python_egress_guard():
    """Reject Python HTTP/DNS egress; libpq is separately fixed to loopback.
    This is a scoped CI defence, not a general OS-level network sandbox.
    """
    def audit(event, args):
        if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
            if not loopback(args[0]):
                raise PermissionError("iOS CI: external DNS blocked")
        elif event in ("socket.connect", "socket.sendto"):
            sock, address = args[0], args[-1]
            if getattr(sock, "family", None) in (socket.AF_INET, socket.AF_INET6):
                if not isinstance(address, tuple) or not loopback(address[0]):
                    raise PermissionError("iOS CI: external socket blocked")
    sys.addaudithook(audit)

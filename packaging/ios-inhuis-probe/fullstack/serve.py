"""Temporary HTTPS frontend and evidence server. Never packaged or deployed.

Serve the real built frontend and forward permitted API calls to the actual
server-session backend; do not synthesize auth, session or inventory responses.
The CI driver is injected only in this temporary server's HTML response.
"""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import http.client
import json
from diagnostics import safe_driver_error
from checkpoint_protocol import classify_checkpoint
from screenshot_readiness import capture_screenshot, verify_readiness
import mimetypes
import os
from pathlib import Path
import ssl
import subprocess
import sys
import threading
import time
import itertools
from article_trace import proxy_read_scope, safe_client_event, shopping_list_state
from urllib.parse import urlsplit
from policy import ORIGIN, allowed_api

ROOT = Path(os.environ["GITHUB_WORKSPACE"]) / "frontend" / "dist"
TMP = Path(os.environ["IOS_CI_TMP"])
EVIDENCE = Path(os.environ["IOS_CI_EVIDENCE"])
DEVICE = os.environ["IOS_CI_DEVICE"]
FIXTURE = json.loads((TMP / "fixture.json").read_text())
DRIVER = Path(__file__).with_name("driver.js").read_bytes()
FULL_STEPS = [
    "01-login", "02-registration", "03-onboarding", "04-login-after-logout",
    "05-dashboard", "06-voorraad", "07-bijna-op", "08-instellingen",
    "09-winkelen", "10-instellingen-opslaan", "11-meer", "12-gevulde-voorraad", "13-artikeldetail", "14-uitpakken", "15-uitpakken-verwerkt",
    "16-kassa-bonnen", "17-kassa-regel", "18-kassa-goedgekeurd",
    "19-bijna-op-gevuld", "20-bijna-op-herberekend", "21-netwerk-herstel",
]
GROUP_STEPS = {"full": FULL_STEPS, "account": FULL_STEPS[:8],
    "shopping": FULL_STEPS[8:11], "inventory": FULL_STEPS[11:15],
    "kassa": FULL_STEPS[15:18], "almost": FULL_STEPS[18:],
    "native": ["00-native-ready"]}
GROUP = os.environ.get("IOS_CI_GROUP", "full")
if GROUP not in GROUP_STEPS:
    raise SystemExit("Unrecognized iOS CI group")
STEPS = GROUP_STEPS[GROUP]
FIXTURE["group"] = GROUP
lock = threading.Lock()
# The potentially slow simulator IO must never hold the state/API lock.
# Serialize competing checkpoint retransmissions independently.
checkpoint_lock = threading.Lock()
# The first fixture request occurs only after the actual login page renders.
# Serialize readiness only; never block the general API/state lock during IO.
readiness_lock = threading.Lock()
readiness_passed = None
completed = []
acknowledged = {}
failed = False
offline = False
trace_lock = threading.Lock()
trace_ids = itertools.count(1)
trace_count = 0

def article_trace(event):
    # All callers construct fixed fields only. Bound evidence size; never
    # include URLs, IDs from the application, headers, payloads or exceptions.
    global trace_count
    with trace_lock:
        if trace_count >= 4000:
            return
        trace_count += 1
        record = {"time_ms": time.time_ns() // 1000000, **event}
        with (EVIDENCE / "article-api-trace.jsonl").open("a") as out:
            out.write(json.dumps(record, separators=(",", ":")) + "\n")
        print("INHUIS_IOS_ARTICLE_TRACE " + json.dumps(record, separators=(",", ":")), flush=True)

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "connect-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; "
       "worker-src 'self' blob:; media-src 'self' blob:; frame-src 'none'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'")

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Do not log credentials, cookie headers, URLs or response bodies.
        pass

    def reply(self, status, data=b"", mime="application/json", headers=()):
        self.article_status = status
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
                # Cancelled WKWebView reads are not proof of a passed checkpoint.
                self.article_disconnected = True
                print("INHUIS_IOS_CLIENT_DISCONNECTED", flush=True)

    def json(self, status, payload):
        self.reply(status, json.dumps(payload).encode())

    def read_body(self):
        try:
            count = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid content length")
        if not 0 <= count <= 65536 or self.headers.get("Transfer-Encoding"):
            raise ValueError("Unsupported request body")
        return self.rfile.read(count)

    def forward(self, body):
        if not allowed_api(self.command, self.path, body):
            self.json(403, {"detail": "Buiten scope van geïsoleerde iOS-test"})
            return
        conn = http.client.HTTPConnection("127.0.0.1", 18000, timeout=45)
        headers = {k: self.headers[k] for k in ("Cookie", "Content-Type", "Accept")
                   if self.headers.get(k)}
        headers["Host"] = "127.0.0.1:18443"
        headers["X-Forwarded-Proto"] = "https"
        try:
            conn.request(self.command, self.path, body=body or None, headers=headers)
            response = conn.getresponse()
            if getattr(self, "article_trace_id", None) is not None:
                article_trace({"side": "proxy", "scope": self.article_scope, "request": self.article_trace_id,
                               "phase": "backend_headers", "status": response.status,
                               "elapsed_ms": int((time.monotonic() - self.article_started) * 1000)})
            payload = response.read()
            if getattr(self, "article_trace_id", None) is not None:
                article_trace({"side": "proxy", "scope": self.article_scope, "request": self.article_trace_id,
                               "phase": "backend_body_done", "status": response.status,
                               "elapsed_ms": int((time.monotonic() - self.article_started) * 1000)})
                if self.article_scope == "shopping_list" and response.status == 200:
                    article_trace({"side": "proxy", "scope": self.article_scope, "request": self.article_trace_id,
                                   "phase": "list_state", "status": response.status,
                                   "state": shopping_list_state(payload),
                                   "elapsed_ms": int((time.monotonic() - self.article_started) * 1000)})
            # Never follow upstream redirects to stores or other external sites.
            location = response.getheader("Location")
            if 300 <= response.status < 400 and location and not location.startswith("/"):
                self.json(403, {"detail": "Externe redirect geblokkeerd"})
                return
            if location and location.startswith("//"):
                self.json(403, {"detail": "Externe redirect geblokkeerd"})
                return
            selected = []
            for k, v in response.getheaders():
                if k.lower() in ("set-cookie", "location"):
                    selected.append((k, v))
            # Fixed operation classes and status only; never print URL, user,
            # receipt body, cookies, response body or credentials.
            path = urlsplit(self.path).path
            scope = None
            if (self.command == "POST" and path.startswith("/api/household-articles/")
                    and path.endswith("/inventory-events")):
                scope = "inventory_write"
            elif (self.command in ("POST", "PATCH") and path.startswith("/api/receipts/")
                    and ("/approve" in path or "/lines" in path)):
                scope = "kassa_write"
            if scope:
                print(f"INHUIS_IOS_API_RESULT scope={scope} status={response.status}", flush=True)
            self.reply(response.status, payload,
                       response.getheader("Content-Type", "application/json"), selected)
        finally:
            conn.close()

    def handle_request(self):
        global failed, offline, readiness_passed
        if self.headers.get("Host") != "127.0.0.1:18443":
            self.json(403, {"detail": "Invalid loopback origin"})
            return
        url = urlsplit(self.path)
        path = url.path
        if url.scheme or url.netloc or "%" in path or "\\" in path or ".." in path.split("/"):
            self.json(403, {"detail": "Invalid path"})
            return
        if path == "/__ios_probe/network" and self.command == "POST":
            if self.headers.get("Origin") != ORIGIN:
                self.json(403, {"detail": "Invalid network-control origin"})
                return
            try:
                data = json.loads(self.read_body())
                if type(data) is not dict or set(data) != {"offline"} or type(data["offline"]) is not bool:
                    raise ValueError("Expected only offline:boolean")
            except (ValueError, TypeError):
                self.json(400, {"detail": "Invalid network-control payload"})
                return
            with lock:
                offline = data["offline"]
            self.json(200, {"ok": True})
            return
        if path == "/__ios_probe/health" and self.command == "GET":
            self.json(200, {"ready": True})
            return
        if path == "/__ios_probe/fixture" and self.command == "GET":
            print("INHUIS_IOS_BOOT_PHASE=fixture", flush=True)
            # Do not release credentials or start the driver until simctl has
            # captured the rendered app. Reuse only this group's successful
            # readiness result; a failure stays closed, not a repeated probe.
            with readiness_lock:
                if readiness_passed is None:
                    readiness_passed = verify_readiness(DEVICE, TMP / "simulator-readiness.png") == 0
                ready = readiness_passed
            if not ready:
                self.json(503, {"detail": "Native screenshot service not ready"})
                return
            self.json(200, FIXTURE)
            return
        if path == "/__ios_probe/driver.js" and self.command == "GET":
            print("INHUIS_IOS_BOOT_PHASE=driver", flush=True)
            self.reply(200, DRIVER, "text/javascript; charset=utf-8")
            return
        if GROUP == "native" and path == "/__ios_probe/article-trace.js" and self.command == "GET":
            self.reply(200, Path(__file__).with_name("article_trace.js").read_bytes(),
                       "text/javascript; charset=utf-8")
            return
        if GROUP == "native" and path == "/__ios_probe/article-trace" and self.command == "POST":
            if self.headers.get("Origin") != ORIGIN:
                self.json(403, {"detail": "Invalid trace origin"})
                return
            try:
                event = safe_client_event(json.loads(self.read_body()))
            except (ValueError, TypeError):
                event = None
            if event is None:
                self.json(400, {"detail": "Invalid article trace"})
                return
            article_trace({"side": "client", **event})
            self.json(200, {"ok": True})
            return
        if path == "/__ios_probe/trace" and self.command == "POST":
            if self.headers.get("Origin") != ORIGIN:
                self.json(403, {"detail": "Invalid trace origin"})
                return
            stages = {"initial", "register", "after-onboarding", "logout",
                      "shopping-login", "native-login", "native-ready",
                      "login-after-logout", "dashboard", "inventory", "almost-out", "settings", "complete",
                      "shopping", "settings-save", "settings-reopen", "more", "fixture-logout", "fixture-login", "filled-inventory", "article-detail", "unpacking", "kassa-logout", "kassa-login", "kassa-review",
                      "almost-logout", "almost-login", "almost-inventory", "almost-article", "almost-before", "almost-after", "almost-confirm",
                      "network-offline", "network-recovered"}
            try:
                stage = json.loads(self.read_body())["stage"]
                if not isinstance(stage, str) or stage not in stages:
                    raise ValueError("Invalid stage")
            except (ValueError, KeyError, TypeError):
                self.json(400, {"detail": "Invalid stage"})
                return
            with lock:
                with (EVIDENCE / "native-stage-trace.txt").open("a") as trace:
                    trace.write(stage + "\n")
                print("INHUIS_IOS_NATIVE_STAGE=" + stage, flush=True)
            self.json(200, {"ok": True})
            return
        if path == "/__ios_probe/finish" and self.command == "POST":
            if self.headers.get("Origin") != ORIGIN:
                self.json(403, {"detail": "Invalid finish origin"})
                return
            try:
                valid = json.loads(self.read_body()) == {"complete": True}
            except (ValueError, TypeError):
                valid = False
            with lock:
                if not valid or failed or completed != STEPS or (TMP / "done").exists():
                    self.json(409, {"detail": "Incomplete independent group"})
                    return
                (TMP / "done").write_text("complete")
            self.json(200, {"ok": True})
            return
        if path in ("/__ios_probe/checkpoint", "/__ios_probe/error") and self.command == "POST":
            if self.headers.get("Origin") != ORIGIN:
                print("INHUIS_IOS_CHECKPOINT_ORIGIN_REJECTED", flush=True)
                self.json(403, {"detail": "Invalid checkpoint origin"})
                return
            try:
                data = json.loads(self.read_body())
                step = data["step"]
            except (ValueError, KeyError, TypeError):
                self.json(400, {"detail": "Invalid checkpoint"})
                return
            if path.endswith("/error"):
                with lock:
                    failed = True
                    diagnostic = safe_driver_error(data, STEPS)
                    (TMP / "failed").write_text(json.dumps(diagnostic))
                    (EVIDENCE / "native-driver-error.json").write_text(json.dumps(diagnostic, indent=2))
                    self.json(200, {"ok": True})
                    return
            with checkpoint_lock:
                with lock:
                    action, signature = classify_checkpoint(data, STEPS, completed, acknowledged, failed)
                    if action == "duplicate":
                        # A lost acknowledgement must not append native evidence twice.
                        if ((EVIDENCE / (step + ".png")).is_file()
                                and (EVIDENCE / "native-checkpoints.json").is_file()):
                            self.json(200, {"ok": True, "already_recorded": True})
                        else:
                            self.json(409, {"detail": "Checkpoint evidence missing"})
                        return
                    if action != "record":
                        print("INHUIS_IOS_CHECKPOINT_REJECTED", flush=True)
                        self.json(409, {"detail": "Unexpected or invalid checkpoint"})
                        return
                area = data["safeArea"]
                # Persist proof only after a real, nonempty simulator screenshot.
                # A transient screenshot failure may be retried with the same
                # checkpoint; no successful evidence or app action is fabricated.
                screenshot = EVIDENCE / (step + ".png")
                capture_started = time.monotonic()
                try:
                    capture_screenshot(DEVICE, screenshot)
                except (OSError, subprocess.SubprocessError) as error:
                    screenshot.unlink(missing_ok=True)
                    print("INHUIS_IOS_SCREENSHOT_FAILED " + type(error).__name__, flush=True)
                    self.json(503, {"detail": "Native screenshot unavailable"})
                    return
                # Revalidate after capture: a concurrently reported driver error
                # must never become successful evidence.
                with lock:
                    if classify_checkpoint(data, STEPS, completed, acknowledged, failed) != ("record", signature):
                        screenshot.unlink(missing_ok=True)
                        self.json(409, {"detail": "Checkpoint invalidated during capture"})
                        return
                    print(f"INHUIS_IOS_SCREENSHOT_CAPTURED seconds={int(time.monotonic()-capture_started)}", flush=True)
                    with (EVIDENCE / "native-safe-area.jsonl").open("a") as evidence:
                        evidence.write(json.dumps({"step": step, "top": area["top"], "bottom": area["bottom"]}) + "\n")
                    completed.append(step)
                    (EVIDENCE / "native-checkpoints.json").write_text(json.dumps(completed, indent=2))
                    acknowledged[step] = signature
                    print("INHUIS_IOS_NATIVE_CHECKPOINT=" + step, flush=True)
                    self.json(200, {"ok": True})
            return
        if path.startswith("/api/"):
            with lock:
                is_offline = offline
            if is_offline:
                self.json(503, {"detail": "Testserver tijdelijk niet bereikbaar"})
                return
            self.article_trace_id = None
            scope = proxy_read_scope(self.command, self.path, GROUP)
            outcome = "complete"
            if scope:
                self.article_scope = scope
                self.article_trace_id = next(trace_ids)
                self.article_started = time.monotonic()
                self.article_status = 0
                self.article_disconnected = False
                article_trace({"side": "proxy", "scope": scope, "request": self.article_trace_id,
                               "phase": "start", "status": 0, "elapsed_ms": 0})
            try:
                self.forward(self.read_body())
            except (ValueError, OSError, http.client.HTTPException) as error:
                outcome = "timeout" if isinstance(error, TimeoutError) else "transport_error"
                self.json(502, {"detail": "CI backend unavailable"})
            finally:
                if scope:
                    article_trace({"side": "proxy", "scope": scope, "request": self.article_trace_id,
                                   "phase": "end", "status": self.article_status,
                                   "outcome": "client_disconnected" if self.article_disconnected else outcome,
                                   "elapsed_ms": int((time.monotonic() - self.article_started) * 1000)})
                self.article_trace_id = None
            return
        if self.command not in ("GET", "HEAD") or path.startswith("/__ios_probe/"):
            self.json(403, {"detail": "Unsupported request"})
            return
        target = (ROOT / path.lstrip("/")).resolve()
        if not target.is_relative_to(ROOT.resolve()):
            self.json(403, {"detail": "Outside frontend root"})
            return
        if target.is_file() and target.name != "index.html":
            self.reply(200, target.read_bytes(), mimetypes.guess_type(target)[0] or "application/octet-stream")
            return
        if Path(path).suffix and path != "/index.html":
            self.json(404, {"detail": "Asset not found"})
            return
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        if "</body>" not in html:
            self.json(500, {"detail": "Frontend entry missing"})
            return
        if GROUP == "native":
            if "<head>" not in html:
                self.json(500, {"detail": "Frontend head missing for native trace"})
                return
            html = html.replace("<head>", '<head><script src="/__ios_probe/article-trace.js"></script>', 1)
        if not (TMP / "native-ui-mode").exists():
            html = html.replace("</body>", '<script type="module" src="/__ios_probe/driver.js"></script></body>', 1)
        print("INHUIS_IOS_BOOT_PHASE=html", flush=True)
        self.reply(200, html.encode(), "text/html; charset=utf-8")

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = handle_request

if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_OS") != "macOS":
        sys.exit("CI-only HTTPS server")
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 18443), Handler)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(TMP / "server.crt", TMP / "server.key")
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    server.serve_forever()

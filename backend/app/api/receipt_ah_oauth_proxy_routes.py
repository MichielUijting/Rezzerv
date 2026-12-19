"""Temporary browser OAuth proxy for the Albert Heijn account connector.

AH only accepts the custom app redirect appie://login-exit. Inhuis cannot
receive that URI directly in a normal browser, so an authenticated API call
creates a short-lived, opaque flow. The browser then visits the backend origin,
which reverse-proxies login.ah.nl at the root so relative login assets keep
working. The appie redirect is rewritten to an Inhuis callback, after which the
existing encrypted household-scoped credential store is used.

The short-lived flow registry deliberately contains no AH credentials.
A backend restart during login invalidates the flow; the user can simply retry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from ipaddress import AddressValueError, IPv4Address
from email.utils import parsedate_to_datetime
from math import ceil
import logging
import os
import secrets
from threading import RLock
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.convertors import Convertor, register_url_convertor

from app.db import engine
from app.integrations.retailer_accounts.ah import (
    AH_CLIENT_ID,
    AH_LOGIN_BASE_URL,
    AH_REDIRECT_URI,
    AHReceiptClient,
)
from app.services.retailer_account_secure_store import save_ah_session

class _AHProxyPathConvertor(Convertor):
    # The OAuth proxy is intentionally root-relative for AH login assets, but it
    # must never be eligible for Inhuis API/control/documentation routes. Keeping
    # those paths outside the route regex prevents the catch-all from shadowing
    # canonical endpoints even if router ordering changes.
    regex = r"(?!(?:api|ah-oauth)(?:/|$)|(?:docs|redoc)(?:/|$)|openapi\.json$).+"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return str(value)


register_url_convertor("ahproxy", _AHProxyPathConvertor())
router = APIRouter()
logger = logging.getLogger(__name__)

_FLOW_COOKIE = "inhuis_ah_oauth_flow"
# Recovery navigation only; never authorizes AH access.
_FLOW_RETURN_COOKIE = "inhuis_ah_oauth_return_mode"
_FLOW_TTL = timedelta(minutes=5)
_FLOW_RETURN_TTL_SECONDS = 3600
_DEFAULT_BACKEND_PUBLIC_PORT = "8011"
_AH_TAILSCALE_HTTPS_PORT = "8443"
# Cookies on different ports of one hostname are shared by browsers. Only
# cookie names explicitly namespaced by this proxy and the current flow
# may ever be sent to AH. A new login must not inherit another member's session.
_AH_PROXY_COOKIE_PREFIX = "__inhuis_ah_proxy_"


@dataclass(frozen=True)
class AHOAuthFlow:
    flow_id: str
    installation_id: str
    household_id: str
    backend_origin: str
    return_to: str
    expires_at: datetime
    attempt_id: str = ""
    user_id: str | None = None
    # Metadata only, never upstream cookie values. Lives as long as this flow.
    cookie_paths: set[tuple[str, str]] = field(default_factory=set, compare=False, repr=False)

    def expired(self) -> bool:
        return datetime.now(timezone.utc) >= self.expires_at


_flow_lock = RLock()
_flows: dict[str, AHOAuthFlow] = {}
# Independent opaque correlation ID, not the OAuth launch credential.
_attempts: dict[str, tuple[str, datetime, str, str | None]] = {}


def _clean_expired_flows() -> None:
    with _flow_lock:
        expired = [flow_id for flow_id, flow in _flows.items() if flow.expired()]
        for flow_id in expired:
            _flows.pop(flow_id, None)
        for key, (_, expires, _, _) in list(_attempts.items()):
            if datetime.now(timezone.utc) >= expires:
                _attempts.pop(key, None)


def _format_host(hostname: str) -> str:
    return f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname


def _ah_login_hostname(browser_hostname: str) -> str:
    """Use a DNS hostname for hCaptcha while keeping the browser's reachable IP.

    The browser might be on another device (LAN/Tailscale). Pointing it at the
    development laptop's 127.0.0.1 would instead point to the phone itself.
    Explicit REZZERV_BACKEND_PUBLIC_URL values still take precedence.
    """
    ip_text = "127.0.0.1" if browser_hostname.lower() == "localhost" else browser_hostname
    try:
        address = IPv4Address(ip_text)
    except AddressValueError:
        return browser_hostname
    return f"ah-login.{str(address).replace('.', '-')}.sslip.io"


def resolve_backend_public_origin(request: Request) -> str:
    configured = str(os.getenv("REZZERV_BACKEND_PUBLIC_URL", "") or "").strip().rstrip("/")
    scheme = str(request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",", 1)[0].strip()
    if scheme not in {"http", "https"}:
        raise RuntimeError("Ongeldig protocol voor AH OAuth")
    if configured:
        parsed = urlparse(configured)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or
            parsed.username or parsed.password or parsed.path not in {"", "/"} or
            parsed.query or parsed.fragment):
            raise RuntimeError("REZZERV_BACKEND_PUBLIC_URL is ongeldig")
        if scheme == "https" and parsed.scheme != "https":
            raise RuntimeError("AH OAuth vereist een afzonderlijke HTTPS-route")
        return parsed._replace(path="", query="", fragment="").geturl().rstrip("/")

    forwarded_host = str(request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip()
    hostname = forwarded_host.split(":", 1)[0].strip("[]") if forwarded_host else (request.url.hostname or "")
    if not hostname:
        raise RuntimeError("Backend-host voor AH-login kon niet worden bepaald")

    if scheme == "https":
        # AH needs a separate root origin for its absolute asset paths. The
        # existing Inhuis HTTPS listener remains on 443; Serve may expose the
        # same backend safely at 8443, with its own trusted TLS certificate.
        if not hostname.lower().endswith(".ts.net") or hostname.count(".") < 2:
            raise RuntimeError("Configureer een aparte vertrouwde HTTPS-origin voor AH OAuth")
        return f"https://{hostname.lower()}:{_AH_TAILSCALE_HTTPS_PORT}"
    public_port = str(os.getenv("REZZERV_BACKEND_PUBLIC_PORT", _DEFAULT_BACKEND_PUBLIC_PORT) or "").strip()
    if not public_port.isdigit():
        raise RuntimeError("REZZERV_BACKEND_PUBLIC_PORT is ongeldig")
    return f"{scheme}://{_format_host(_ah_login_hostname(hostname))}:{public_port}"


def _safe_return_to(request: Request, return_to: str | None, *, onboarding: bool = False) -> str:
    candidate = str(return_to or "").strip()
    request_host = str(request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip()
    request_hostname = request_host.split(":", 1)[0].strip("[]").lower()
    public_https = str(request.headers.get("x-forwarded-proto") or request.url.scheme).split(",", 1)[0].strip() == "https"
    if candidate:
        parsed = urlparse(candidate)
        if (
            (not public_https or parsed.scheme == "https")
            and parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.hostname.lower() == request_hostname
            and parsed.path in {"/instellingen/winkelkoppelingen", "/onboarding/winkels"}
        ):
            if onboarding and parsed.path != "/onboarding/winkels":
                raise HTTPException(status_code=400, detail="Ongeldige terugkeerroute voor winkelonboarding")
            return candidate
    if onboarding:
        # Never silently downgrade a first-store flow to regular Settings.
        raise HTTPException(status_code=400, detail="De terugkeerroute voor winkelonboarding kon niet veilig worden bevestigd")
    if public_https and request_hostname.endswith(".ts.net"):
        return f"https://{request_hostname}/instellingen/winkelkoppelingen"
    app_origin = str(os.getenv("REZZERV_APP_BASE_URL", "http://localhost:5174") or "").strip().rstrip("/")
    return f"{app_origin}/instellingen/winkelkoppelingen"


def create_ah_oauth_flow(
    request: Request,
    *,
    household_id: str,
    return_to: str | None = None,
    onboarding: bool = False,
    user_id: str | None = None,
) -> AHOAuthFlow:
    _clean_expired_flows()
    flow = AHOAuthFlow(
        flow_id=secrets.token_urlsafe(32),
        attempt_id=str(uuid4()),
        installation_id=str(uuid4()).upper(),
        household_id=str(household_id),
        user_id=user_id,
        backend_origin=resolve_backend_public_origin(request),
        return_to=_safe_return_to(request, return_to, onboarding=onboarding),
        expires_at=datetime.now(timezone.utc) + _FLOW_TTL,
    )
    with _flow_lock:
        _flows[flow.flow_id] = flow
        _attempts[flow.attempt_id] = (flow.household_id, flow.expires_at, "pending", flow.user_id)
    return flow


def ah_oauth_attempt_status(household_id: str, attempt_id: str, *, user_id: str | None = None) -> str:
    _clean_expired_flows()
    with _flow_lock:
        item = _attempts.get(attempt_id)
        return item[2] if item and item[0] == str(household_id) and item[3] == user_id else "unknown"


def _record_ah_attempt(flow: AHOAuthFlow, status: str) -> None:
    with _flow_lock:
        item = _attempts.get(flow.attempt_id)
        if item and item[0] == flow.household_id and item[2] != "connected":
            _attempts[flow.attempt_id] = (item[0], item[1], status, item[3])


def get_ah_oauth_flow(flow_id: str | None) -> AHOAuthFlow | None:
    _clean_expired_flows()
    key = str(flow_id or "").strip()
    if not key:
        return None
    with _flow_lock:
        flow = _flows.get(key)
    if flow is None or flow.expired():
        return None
    return flow


def consume_ah_oauth_flow(flow_id: str) -> AHOAuthFlow | None:
    with _flow_lock:
        flow = _flows.pop(str(flow_id or "").strip(), None)
    if flow is None or flow.expired():
        return None
    return flow



def _flow_failure_reason(flow_id: str | None) -> str:
    """Only safe diagnostic categories, never OAuth codes or flow identifiers."""
    if not flow_id:
        return "missing_flow_cookie"
    with _flow_lock:
        candidate = _flows.get(str(flow_id).strip())
        if candidate is not None and candidate.expired():
            return "flow_expired"
    return "flow_missing_or_backend_restarted"


def _safe_failure_return_url(request: Request) -> str:
    """Route to Inhuis, never to an untrusted URL from an OAuth callback."""
    mode = request.cookies.get(_FLOW_RETURN_COOKIE)
    path = "/onboarding/winkels" if mode == "onboarding" else "/instellingen/winkelkoppelingen"
    configured = str(os.getenv("REZZERV_APP_BASE_URL", "") or "").strip().rstrip("/")
    parsed_config = urlparse(configured)
    public_scheme = str(request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",", 1)[0].strip()
    if (
        (public_scheme != "https" or parsed_config.scheme == "https")
        and parsed_config.scheme in {"http", "https"}
        and parsed_config.hostname
        and parsed_config.hostname.lower() not in {"localhost", "127.0.0.1"}
    ):
        return f"{configured}{path}?ah=error"

    host = str(request.url.hostname or "").lower()
    if host.startswith("ah-login.") and host.endswith(".sslip.io"):
        token = host[len("ah-login."):-len(".sslip.io")]
        parts = token.split("-")
        if len(parts) == 4 and all(part.isdecimal() for part in parts):
            try:
                host = str(IPv4Address(".".join(parts)))
            except AddressValueError:
                pass
    if host.endswith(".ts.net"):
        # The separate AH HTTPS proxy always recovers to HTTPS/443.
        # HTTPS OAuth failure must return to the existing secured Inhuis URL,
        # not the internal HTTP frontend port.
        return f"https://{host}{path}?ah=error"
    # Never derive a redirect from an arbitrary Host header. Limit mobile
    # recovery to Tailscale, literal IPv4, local and numeric sslip.io routes.
    trusted = host == "localhost" or host.endswith(".ts.net")
    if not trusted:
        try:
            IPv4Address(host)
            trusted = True
        except AddressValueError:
            trusted = False
    if not trusted:
        return f"{configured or 'http://localhost:5174'}{path}?ah=error"
    port = str(os.getenv("REZZERV_FRONTEND_PORT", "5174") or "").strip()
    if not port.isdigit():
        port = "5174"
    scheme = request.url.scheme if request.url.scheme in {"http", "https"} else "http"
    return f"{scheme}://{_format_host(host)}:{port}{path}?ah=error"


def _redirect_failed_ah_login(request: Request) -> RedirectResponse:
    response = RedirectResponse(url=_safe_failure_return_url(request), status_code=302)
    response.delete_cookie(_FLOW_COOKIE, path="/")
    response.delete_cookie(_FLOW_RETURN_COOKIE, path="/")
    _expire_proxy_cookies(response, request, request_path=request.url.path)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def build_ah_oauth_launch_url(flow: AHOAuthFlow) -> str:
    return f"{flow.backend_origin}/ah-oauth/launch/{flow.flow_id}"


def _login_query() -> str:
    return urlencode(
        {
            "client_id": AH_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": AH_REDIRECT_URI,
        }
    )


def sanitize_ah_set_cookie(value: str) -> str:
    parts = str(value or "").split(";")
    if not parts:
        return ""
    kept = [parts[0]]
    for raw in parts[1:]:
        attr = raw.strip()
        lower = attr.lower()
        if lower == "secure" or lower.startswith("samesite=") or lower.startswith("domain="):
            continue
        kept.append(attr)
    return "; ".join(part for part in kept if part)


def rewrite_ah_oauth_body(body: bytes, *, backend_origin: str) -> bytes:
    """Keep AH's native redirect inside the short-lived, household-bound flow.

    Next.js can deliver NEXT_REDIRECT in a React Server Component response;
    JSON-escaped slashes must be rewritten as well as ordinary appie:// URLs.
    """
    callback = f"{backend_origin}/ah-oauth/callback".encode("utf-8")
    escaped_callback = callback.replace(b"/", b"\\/")
    return (
        body.replace(b"appie:\\/\\/login-exit", escaped_callback)
        .replace(AH_REDIRECT_URI.encode("utf-8"), callback)
        .replace(AH_LOGIN_BASE_URL.encode("utf-8"), backend_origin.encode("utf-8"))
    )


def _rewrite_location(location: str, *, backend_origin: str) -> str:
    value = str(location or "")
    if value.startswith(AH_REDIRECT_URI):
        parsed = urlparse(value)
        query = f"?{parsed.query}" if parsed.query else ""
        return f"{backend_origin}/ah-oauth/callback{query}"
    if value.startswith(AH_LOGIN_BASE_URL):
        return backend_origin + value[len(AH_LOGIN_BASE_URL):]
    return value


def _flow_cookie_prefix(flow: AHOAuthFlow) -> str:
    # The installation UUID is fresh for every server-created login flow.
    return f"{_AH_PROXY_COOKIE_PREFIX}{flow.installation_id}_"


def _clean_forward_cookie(cookie_header: str, *, flow: AHOAuthFlow | None) -> str:
    """Forward only AH cookies belonging to this one live login attempt."""
    if flow is None:
        return ""
    prefix = _flow_cookie_prefix(flow)
    pairs = []
    for raw in str(cookie_header or "").split(";"):
        part = raw.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        if not name.startswith(prefix):
            continue
        original = name[len(prefix):]
        if not original or original.lower().startswith("inhuis_"):
            continue
        pairs.append(f"{original}={value}")
    return "; ".join(pairs)


def _valid_cookie_name(name: str) -> bool:
    return bool(name) and all(char in "!#$%&'*+-.^_\x60|~0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                              for char in name)


def _valid_cookie_path(path: str) -> bool:
    return path.startswith("/") and all(32 <= ord(ch) < 127 and ch != ";" for ch in path)


def _cookie_default_path(request_path: str) -> str:
    return request_path.rpartition("/")[0] or "/"


def _namespace_ah_set_cookie(value: str, *, secure: bool, flow: AHOAuthFlow,
                             request_path: str = "/") -> str:
    """Keep the upstream path and shorter expiry, bounded by this exact flow."""
    clean = sanitize_ah_set_cookie(value)
    name, sep, remainder = clean.partition("=")
    if not sep or not _valid_cookie_name(name) or name.lower().startswith("inhuis_"):
        return ""
    if any(ch in clean for ch in "\r\n"):
        return ""
    parts = remainder.split(";")
    attributes = []
    max_age = None
    expires = None
    path = _cookie_default_path(request_path)
    for attr in parts[1:]:
        attr = attr.strip()
        key, _, attr_value = attr.partition("=")
        key = key.strip().lower()
        if key == "max-age":
            try:
                max_age = int(attr_value)
            except ValueError:
                pass
        elif key == "expires":
            try:
                expires = parsedate_to_datetime(attr_value)
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                pass
        elif key == "path":
            if _valid_cookie_path(attr_value):
                path = attr_value
        elif attr:
            attributes.append(attr)
    if not _valid_cookie_path(path):
        return ""
    now = datetime.now(timezone.utc)
    remaining = max(0, min(int(_FLOW_TTL.total_seconds()), ceil((flow.expires_at - now).total_seconds())))
    # RFC: valid Max-Age takes precedence over Expires. Never extend either
    # a shorter upstream lifetime or an explicit deletion.
    if max_age is not None:
        remaining = max(0, min(remaining, max_age))
    elif expires is not None:
        remaining = max(0, min(remaining, ceil((expires - now).total_seconds())))
    namespaced = _flow_cookie_prefix(flow) + name
    # Explicitly emit the browser's effective path so it can later be removed,
    # including a cookie not sent on the callback path.
    with _flow_lock:
        flow.cookie_paths.add((namespaced, path))
    cookie = "; ".join([f"{namespaced}={parts[0]}", f"Path={path}", *attributes, f"Max-Age={remaining}"])
    if secure and "; secure" not in cookie.lower():
        cookie += "; Secure"
    return cookie


def _expire_proxy_cookies(response, request, *, request_path, flow=None, keep_current=False):
    """Expire only our reserved proxy names, never the Inhuis login/session.

    Cookie headers do not include Path. For legacy cookies sent on this
    request, expire their possible matching paths; for this flow, also use
    the exact paths recorded when cookies were issued.
    """
    prefix = _flow_cookie_prefix(flow) if flow is not None else None
    paths = {"/", request_path}
    for i, char in enumerate(request_path):
        if char == "/" and i:
            paths.update((request_path[:i], request_path[:i + 1]))
    targets = set()
    for part in request.headers.get("cookie", "").split(";"):
        name, sep, _ = part.strip().partition("=")
        if (sep and name.startswith(_AH_PROXY_COOKIE_PREFIX) and _valid_cookie_name(name)
                and not (keep_current and prefix and name.startswith(prefix))):
            targets.update((name, path) for path in paths if _valid_cookie_path(path))
    if flow is not None and not keep_current:
        with _flow_lock:
            targets.update(flow.cookie_paths)
    secure = (flow.backend_origin.startswith("https://") if flow is not None
              else str(request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip() == "https")
    for name, path in sorted(targets):
        response.headers.append("set-cookie",
            f"{name}=; Path={path}; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; HttpOnly"
            + ("; Secure" if secure else ""))


_REQUEST_HEADER_EXCLUDE = {
    "host",
    "content-length",
    "connection",
    "proxy-connection",
    "keep-alive",
    "transfer-encoding",
    "te",
    "trailer",
    "upgrade",
    "accept-encoding",
    "cookie",
    "authorization",
    "proxy-authorization",
    "x-csrf-token",
    "x-xsrf-token",
    "x-inhuis-expected-user",
    "x-inhuis-expected-household",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-forwarded-for",
    "x-real-ip",
    "x-fraud-detection-installation-id",
}


def build_ah_forward_headers(
    request: Request, *, backend_origin: str,
    flow: AHOAuthFlow | None = None, upstream_path: str = "",
) -> dict[str, str]:
    # Keep the browser request as intact as possible. AH's login page includes
    # anti-bot/captcha requests whose browser/client-hint headers matter. This
    # mirrors the proven ah-mcp reverse-proxy behaviour: only transport-specific
    # headers and our own flow cookie are removed, while Origin/Referer are
    # rewritten to the real AH login origin.
    headers = {
        name: value
        for name, value in request.headers.items()
        if name.lower() not in _REQUEST_HEADER_EXCLUDE
    }

    cookie_header = _clean_forward_cookie(request.headers.get("cookie", ""), flow=flow)
    if cookie_header:
        headers["cookie"] = cookie_header

    if request.headers.get("origin"):
        headers["origin"] = AH_LOGIN_BASE_URL

    referer = str(request.headers.get("referer") or "")
    if referer:
        if referer.startswith(backend_origin):
            referer = AH_LOGIN_BASE_URL + referer[len(backend_origin):]
        else:
            referer = AH_LOGIN_BASE_URL + "/"
        headers["referer"] = referer

    # AH's mobile app authorisation requires a per-installation identifier.
    # Never trust a browser-supplied value, and never attach it to unrelated paths.
    if upstream_path == "/secure/oauth/authorize":
        if flow is None:
            raise RuntimeError("AH OAuth-flow ontbreekt voor autorisatieaanvraag")
        headers["x-fraud-detection-installation-id"] = flow.installation_id

    return headers


def _return_with_status(flow: AHOAuthFlow, status: str) -> str:
    parsed = urlparse(flow.return_to)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["ah"] = status
    return urlunparse(parsed._replace(query=urlencode(query)))


@router.get("/ah-oauth/launch/{flow_id}", include_in_schema=False)
async def launch_ah_oauth(flow_id: str, request: Request):
    flow = get_ah_oauth_flow(flow_id)
    if flow is None:
        logger.warning("AH OAuth launch could not start: reason=flow_expired_or_missing")
        return _redirect_failed_ah_login(request)
    # Enter the mobile OAuth authorize route first; AH needs the per-flow
    # installation identifier on that request to issue an authorization code.
    response = RedirectResponse(url=f"/secure/oauth/authorize?{_login_query()}", status_code=302)
    response.set_cookie(
        _FLOW_COOKIE,
        flow.flow_id,
        max_age=int(_FLOW_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=flow.backend_origin.startswith("https://"),
        path="/",
    )
    response.set_cookie(
        _FLOW_RETURN_COOKIE,
        "onboarding" if urlparse(flow.return_to).path == "/onboarding/winkels" else "settings",
        max_age=_FLOW_RETURN_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=flow.backend_origin.startswith("https://"),
        path="/",
    )
    _expire_proxy_cookies(response, request, request_path=f"/ah-oauth/launch/{flow_id}",
                          flow=flow, keep_current=True)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/ah-oauth/callback", include_in_schema=False)
async def ah_oauth_callback(request: Request, code: str | None = None):
    flow_id = request.cookies.get(_FLOW_COOKIE)
    reason = _flow_failure_reason(flow_id)
    flow = get_ah_oauth_flow(flow_id)
    if flow is None:
        logger.warning("AH OAuth callback could not complete: reason=%s", reason)
        return _redirect_failed_ah_login(request)
    if not str(code or "").strip():
        logger.warning("AH OAuth callback could not complete: reason=missing_authorization_code")
        _record_ah_attempt(flow, "error")
        consume_ah_oauth_flow(flow.flow_id)
        response = _redirect_failed_ah_login(request)
        _expire_proxy_cookies(response, request, request_path="/ah-oauth/callback", flow=flow)
        return response

    # Claim the one-time flow before exchanging the authorization code.
    flow = consume_ah_oauth_flow(flow.flow_id)
    if flow is None:
        return _redirect_failed_ah_login(request)
    client = AHReceiptClient()
    try:
        session = client.exchange_code(str(code))
        save_ah_session(engine, flow.household_id, session, new_connection=True,
                        **({"user_id": flow.user_id} if flow.user_id is not None else {}))
        _record_ah_attempt(flow, "connected")
        consume_ah_oauth_flow(flow.flow_id)
        response = RedirectResponse(url=_return_with_status(flow, "connected"), status_code=302)
        # The authenticated onboarding client owns its explicit full-history
        # import. Do not start a second household-wide import from the callback.
        response.delete_cookie(_FLOW_COOKIE, path="/")
        response.delete_cookie(_FLOW_RETURN_COOKIE, path="/")
        _expire_proxy_cookies(response, request, request_path="/ah-oauth/callback", flow=flow)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response
    except (httpx.HTTPError, ValueError):
        _record_ah_attempt(flow, "error")
        consume_ah_oauth_flow(flow.flow_id)
        response = RedirectResponse(url=_return_with_status(flow, "error"), status_code=302)
        response.delete_cookie(_FLOW_COOKIE, path="/")
        response.delete_cookie(_FLOW_RETURN_COOKIE, path="/")
        _expire_proxy_cookies(response, request, request_path="/ah-oauth/callback", flow=flow)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response
    finally:
        client.close()


@router.api_route(
    "/{path:ahproxy}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    include_in_schema=False,
)
async def proxy_ah_login(path: str, request: Request):
    flow_id = request.cookies.get(_FLOW_COOKIE)
    flow = get_ah_oauth_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="Niet gevonden")
    if path.startswith("api/") or path.startswith("ah-oauth/"):
        raise HTTPException(status_code=404, detail="Niet gevonden")

    query = request.url.query
    upstream_url = f"{AH_LOGIN_BASE_URL}/{path}"
    if query:
        upstream_url += f"?{query}"

    headers = build_ah_forward_headers(
        request, backend_origin=flow.backend_origin, flow=flow, upstream_path=f"/{path}",
    )

    body = await request.body()
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
            upstream = await client.request(
                request.method,
                upstream_url,
                headers=headers,
                content=body if body else None,
            )
    except httpx.HTTPError as exc:
        logger.warning(
            "AH OAuth proxy request failed: method=%s path=/%s error=%s",
            request.method,
            path,
            type(exc).__name__,
        )
        raise

    content_type = str(upstream.headers.get("content-type") or "")
    location = str(upstream.headers.get("location") or "")
    location_parsed = urlparse(location) if location else None
    location_summary = ""
    if location_parsed is not None:
        location_summary = f"{location_parsed.scheme}://{location_parsed.netloc}{location_parsed.path}"
    logger.info(
        "AH OAuth proxy response: method=%s path=/%s status=%s content_type=%s location=%s",
        request.method,
        path,
        upstream.status_code,
        content_type.split(";", 1)[0],
        location_summary,
    )
    payload = upstream.content
    if any(marker in content_type.lower() for marker in ("text/html", "javascript", "json", "text/x-component")):
        payload = rewrite_ah_oauth_body(payload, backend_origin=flow.backend_origin)

    response = Response(content=payload, status_code=upstream.status_code)
    excluded = {
        "content-length",
        "content-encoding",
        "transfer-encoding",
        "connection",
        "set-cookie",
        "location",
        "content-security-policy",
        "strict-transport-security",
        "x-frame-options",
    }
    for name, value in upstream.headers.items():
        if name.lower() not in excluded:
            response.headers[name] = value

    location = upstream.headers.get("location")
    if location:
        response.headers["location"] = _rewrite_location(location, backend_origin=flow.backend_origin)

    # Do not recreate cookies from a response that finished after the one-time
    # callback consumed the flow. A late parallel asset request cannot renew it.
    _expire_proxy_cookies(response, request, request_path=f"/{path}", flow=flow, keep_current=True)
    with _flow_lock:
        if _flows.get(flow.flow_id) is flow and not flow.expired():
            for set_cookie in upstream.headers.get_list("set-cookie"):
                namespaced = _namespace_ah_set_cookie(
                    set_cookie, secure=flow.backend_origin.startswith("https://"), flow=flow,
                    request_path=f"/{path}",
                )
                if namespaced:
                    response.headers.append("set-cookie", namespaced)
    return response


def reset_ah_oauth_flows_for_tests() -> None:
    with _flow_lock:
        _flows.clear()
        _attempts.clear()

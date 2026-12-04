"""Allowlisted diagnostic events for the isolated native article-detail test."""
import re
from urllib.parse import urlsplit

SCOPES = frozenset(("article", "inventory", "onboarding"))
PHASES = frozenset(("fetch_start", "fetch_response", "fetch_error", "json_start",
                    "json_done", "json_error", "ui_loading", "ui_error",
                    "ui_ready", "ui_quantity_editable", "ui_quantity_readonly"))
UI_PHASES = frozenset(p for p in PHASES if p.startswith("ui_"))

def article_scope(method, target):
    if method != "GET":
        return None
    path = urlsplit(target).path
    if re.fullmatch(r"/api/household-articles/[^/]+", path) or re.fullmatch(r"/api/inventory/[^/]+/article-detail", path):
        return "article"
    if path == "/api/dev/inventory-preview":
        return "inventory"
    if path == "/api/onboarding":
        return "onboarding"
    return None

def safe_client_event(data):
    if type(data) is not dict or set(data) != {"scope", "phase", "request", "status", "elapsed_ms"}:
        return None
    phase, scope = data["phase"], data["scope"]
    if not isinstance(phase, str) or phase not in PHASES or not isinstance(scope, str):
        return None
    if (phase in UI_PHASES and scope != "ui") or (phase not in UI_PHASES and scope not in SCOPES):
        return None
    for name, low, high in (("request", 0, 1000000), ("status", 0, 599), ("elapsed_ms", 0, 3600000)):
        if type(data[name]) is not int or not low <= data[name] <= high:
            return None
    return dict(data)

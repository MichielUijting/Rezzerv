"""Allowlisted diagnostic events for isolated native and shopping reads."""
import json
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

def proxy_read_scope(method, target, group):
    if group == "native":
        return article_scope(method, target)
    url = urlsplit(target)
    if group in ("shopping", "full") and method == "GET" and url.path == "/api/shopping-list" and not url.query:
        return "shopping_list"
    return None

def shopping_list_state(payload):
    # Only classify schema/emptiness; never expose or retain response content.
    if len(payload) > 1_000_000:
        return "oversized"
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError):
        return "invalid"
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return "invalid"
    if "item_count" in data and (type(data["item_count"]) is not int or data["item_count"] != len(data["items"])):
        return "invalid"
    return "nonempty" if data["items"] else "empty"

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

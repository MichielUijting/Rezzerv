"""Allowlisted, non-sensitive diagnostics from the CI-only native driver."""
import re
OPERATIONS = frozenset(["Almost-out detail loaded","Almost-out fixture login","Artikel opslaan","Artikel toevoegen","Back to dashboard after Meer navigation","Bon goedkeuren","Kassa add form","Kassa financial approval","Kassa first approval","Kassa login","Loaded almost-out projection no longer includes article","Meer navigates into a real module","Pagina 1 van 2","Pagina 2 van 2","Testserver tijdelijk niet bereikbaar","almost-out-settings-save","almost-out-shopping-days","approved","approved_override","aria-busy","article detail name","article-household-settings-save","article-household-settings-section","checked shopping item","checkpoint ","close more","decrement stock persisted","decrement stock unlocked","exact decimal stock persisted","existing-user login redirect","false","filtered fixture article loaded","filtered server page loaded","fixture login","history-page","increment stock persisted","initialization","inventory first page restored","inventory paginator","inventory search","loaded dashboard","loaded empty almost-out","loaded empty inventory","login-page","login-submit","logout redirect","manual shopping candidate","mobile-almost-out-open-detail-","mobile-almost-out-page","mobile-article-detail-page","mobile-article-stock-minus","mobile-article-stock-plus","mobile-article-stock-value","mobile-article-tab-history","mobile-article-tab-household","mobile-global-back","mobile-global-bottom-nav-meer","mobile-global-header","mobile-home-page","mobile-inventory-open-detail-","mobile-inventory-page","mobile-kassa-detail","mobile-kassa-list","mobile-kassa-receipt-","mobile-more-dialog","mobile-more-dialog-voorraad","mobile-shopping-cart","mobile-shopping-complete","mobile-shopping-delete-","mobile-shopping-item-","mobile-shopping-page","mobile-shopping-quantity-","mobile-shopping-to-buy","mobile-unpack-detail-page","module header and back button","more closed","move item back into cart","my-account-logout","native inventory history UI","onboarding-stores-later","persisted shopping row","receipt-line-","receipt-line-select-","receipt-process-button","register-page","register-submit","registration redirect","restore canonical fixture stock","return shopping item","second shopping candidate","server-side inventory page count","server-side page two","settings after reopening","settings loaded","settings saved to backend","settings-active-profile","settings-almost-out-page","settings-my-account-page","settings-page","settings-tile-account","shopping cart mutation finished","shopping cart persisted","shopping completion persisted","shopping deletion","shopping deletion persisted","shopping initial list loaded","shopping input","shopping input unlocked","shopping list cleared","shopping quantity UI","shopping quantity mutation finished","shopping quantity persisted","shopping return mutation finished","shopping returned item persisted","shopping session","shopping-complete-confirmation","shopping-delete-confirmation","skip stores redirect","stage ","stock quantity editor unlocked","stock reset editor unlocked","store-onboarding-selection","temporary shopping row","unpack confirmation"])
OPERATIONS = OPERATIONS | frozenset(("viewport restoration", "safe area header", "safe area bottom navigation", "checkpoint submission", "Kassa line PATCH", "Kassa added line", "Kassa first receipt open", "Kassa second receipt open"))
DYNAMIC_PREFIXES = (
    "mobile-kassa-receipt-", "mobile-inventory-open-detail-",
    "mobile-shopping-item-", "mobile-shopping-delete-", "mobile-shopping-quantity-",
    "mobile-almost-out-open-detail-", "receipt-line-select-", "receipt-line-",
    "mobile-article-stock-", "article-details-input-",
)
OPERATIONS = OPERATIONS | frozenset((
    "group completion confirmation", "stage transition", "checkpoint validation",
    "Shopping fixture login", "Native fixture login",
    "Almost-out thresholds persisted", "Almost-out correction saved",
    "Almost-out transfer selection", "Almost-out transfer action",
    "Almost-out transfer persisted", "Almost-out transfer removed row", "Almost-out restore action",
    "almost-out-detail-overlay", "Almost-out full article detail action",
    "Understandable inventory failure on network outage",
))
GEOMETRY_KEYS = frozenset(("innerHeight", "innerWidth", "visualHeight", "visualWidth",
    "offsetTop", "offsetLeft", "scale", "baselineHeight", "topInset", "bottomInset",
    "actionBottom", "allowedBottom", "navBottom"))
KINDS = frozenset(("Error", "TypeError", "Unknown"))

def safe_driver_error(data, steps):
    if not isinstance(data, dict):
        data = {}
    step = data.get("step")
    step = step if isinstance(step, str) and step in steps else "driver"
    operation = data.get("operation")
    if not isinstance(operation, str):
        operation = "unclassified operation"
    elif operation not in OPERATIONS:
        # Fixture IDs are never included in uploaded failure artifacts.
        prefix = next((p for p in DYNAMIC_PREFIXES if operation.startswith(p)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,96}", operation[len(p):])), None)
        operation = prefix + "[id]" if prefix else "unclassified operation"
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        kind = "Unknown"
    line = data.get("line")
    if type(line) is not int or not 1 <= line <= 10000:
        line = 0
    result = {"step": step, "operation": operation, "kind": kind, "line": line}
    geometry = data.get("geometry")
    if isinstance(geometry, dict):
        values = {key: round(geometry[key], 2) for key in sorted(GEOMETRY_KEYS)
                  if key in geometry and type(geometry[key]) in (int, float)
                  and -10000 <= geometry[key] <= 10000}
        if values:
            result["geometry"] = values
    # Bounded categories only; never log URLs, cookies or API response bodies.
    api = data.get("lastApi")
    if isinstance(api, dict) and api.get("scope") in ("session", "inventory", "kassa", "other") and type(api.get("status")) is int and 0 <= api["status"] <= 599:
        result["last_api"] = {"scope": api["scope"], "status": api["status"]}
    stock = data.get("stockProbe")
    if isinstance(stock, dict) and all(type(stock.get(k)) in (int, float) and -100000 <= stock[k] <= 100000 for k in ("expected", "observed")):
        result["stock_probe"] = {k: round(stock[k], 3) for k in ("expected", "observed")}
    attempts = data.get("checkpointAttempts")
    if operation == "checkpoint submission" and isinstance(attempts, list):
        safe = []
        allowed = {"http", "TimeoutError", "AbortError", "TypeError", "NetworkError", "NotSupportedError", "Error"}
        for item in attempts[:6]:
            if (not isinstance(item, dict) or type(item.get("attempt")) is not int
                    or not 1 <= item["attempt"] <= 3 or not isinstance(item.get("outcome"), str)
                    or item["outcome"] not in allowed):
                continue
            row = {"attempt": item["attempt"], "outcome": item["outcome"]}
            if item["outcome"] == "http" and type(item.get("status")) is int and 100 <= item["status"] <= 599:
                row["status"] = item["status"]
            safe.append(row)
        result["checkpoint_attempts"] = safe
    return result


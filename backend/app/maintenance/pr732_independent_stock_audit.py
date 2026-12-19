"""PR732 local read-only original-line and stock reconciliation.

Not a stock repair or a second business authority. No application replay,
stock writer, matcher, or receipt normalization service is imported.
Reports source facts and separately recomputed *conditional* package counts.
All unknown units/identities and manual histories remain visibly unverifiable.
Reads the running backend's configured PostgreSQL, never a substitute DB.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from sqlalchemy import text
from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info

_PACK_LABEL = re.compile(
    r"^\d+(?:[.,]\d+)?\s*(?:kg|g|gram|l|liter|ml|cl|dl|st|stuk|stuks)$",
    re.I,
)
# Independent dimensional evidence, not an import of the production quantity
# function. A count of bundles is distinct from the size of each bundle.
_MULTIPACK_LABEL = re.compile(
    r"^\d+\s*(?:st|stuk|stuks|x)\s*\d+(?:[.,]\d+)?\s*(?:ml|cl|dl|l|liter|g|kg)$", re.I,
)
# Explicit count units: a pot, bottle or box is a physical purchased unit,
# just like a piece. Keep the audit implementation independent of the writer.
_PIECES = {
    "st", "stuk", "stuks", "pcs", "piece", "pieces",
    "pak", "pakken", "verpakking", "verpakkingen", "blik", "blikken",
    "pot", "potten", "fles", "flessen", "zak", "zakken", "doos", "dozen",
    "rol", "rollen", "tube", "tubes", "bus", "bussen", "bak", "bakje",
    "bakjes", "tray", "trays", "set", "sets",
}
_MODES = {
    "none", "consume_purchased_quantity", "consume_all_existing_before_purchase",
}


# Source rows intentionally outside the opening-stock scope cannot make
# that earlier baseline uncertain. Unknown dates, identities and quantities
# remain uncertainty, not exclusions.
_NON_BASELINE_SOURCE_REASONS = frozenset({
    "nonphysical_or_nonstock_line", "deleted_source_line",
    "duplicate_original_receipt", "explicit_direct_consumption",
    "outside_initial_stock_reference_window", "current_receipt_not_initial_historical_stock",
})


def _blocks_initial_baseline(reason):
    return bool(reason) and reason not in _NON_BASELINE_SOURCE_REASONS


def _verified_purchase_day(value, source):
    """A default import timestamp or invalid calendar day cannot exclude a purchase."""
    raw = str(value or "")[:10]
    if not raw:
        return None, "purchase_date_missing_from_source"
    if str(source or "").strip().lower() == "import_default":
        return None, "unverified_purchase_date"
    try:
        if date.fromisoformat(raw).isoformat() != raw:
            raise ValueError("invalid day")
    except ValueError:
        return None, "unverified_purchase_date"
    return raw, None


def classify_package_count(quantity, unit, *, digital):
    """Independent dimensional check: a proven weighted purchase is one party."""
    try:
        if quantity is None or isinstance(quantity, bool):
            return None, "missing_or_boolean_quantity"
        amount = Decimal(str(quantity).replace(",", "."))
    except (InvalidOperation, ValueError, TypeError):
        return None, "invalid_quantity"
    if not amount.is_finite() or amount <= 0 or amount > 10000:
        return None, "invalid_quantity"
    label = str(unit or "").strip().lower()
    if label in {"kg", "kilogram", "kilograms", "g", "gram", "grams"}:
        return 1, "proven_weight_party"
    weighted = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s*(kg|g|gram|kilogram)", label)
    # Independently prove a repeat of the exact mass value, including 122 g.
    # Distinct integer package-count + fixed-size label (3 x 500 g) stays 3.
    if weighted and amount == Decimal(weighted.group(1).replace(",", ".")):
        return 1, "proven_weight_party"
    permitted = label in _PIECES or (
        digital and (not label or (len(label) <= 32 and bool(
            _PACK_LABEL.fullmatch(label) or _MULTIPACK_LABEL.fullmatch(label)
        )))
    )
    if not permitted:
        return None, "weight_volume_or_unknown_stock_unit"
    if amount != amount.to_integral_value():
        return None, "fractional_count_without_package_evidence"
    return int(amount), "proven_count_of_packages"


def _receipt_file_proof(filename, stored_sha, *, source_roots=(Path("/app/data"),)):
    """Only read files from their stored path; never modify or relocate them."""
    if not filename:
        return "no_source_file_path"
    path = Path(str(filename)).resolve()
    if not any(path.is_relative_to(Path(root).resolve()) for root in source_roots):
        return "path_outside_backend_receipt_storage"
    if not path.is_file():
        return "source_file_not_readable_in_backend"
    try:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while True:
                block = stream.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
        return "source_sha256_verified" if digest.hexdigest().lower() == str(stored_sha or "").lower() else "source_sha256_mismatch"
    except OSError:
        return "source_file_read_failed"


def _mode_for_article(article, household_mode):
    """Only the independently observable explicit state is conclusive."""
    if not article:
        return None
    if str(article.get("default_inventory_handling") or "STOCK").upper() == "DIRECT_CONSUMPTION":
        return "direct_consumption"
    stored = article.get("consumable")
    if stored is False or stored == 0:
        return "none"
    # Unknown is not explicit No: by PO #745 / 14A the household setting
    # applies unless a separate article override exists. Overrides are still
    # marked unverified by the caller, never silently assumed absent.
    return household_mode if household_mode in _MODES else None


def _conditional_cadence(purchase_days, stored, *, blocked=False):
    """Check the purchase calendar independently of uncertain stock policy.

    Only previously admitted, household-owned physical source observations
    enter purchase_days. Unverified synonym components and incomplete source
    evidence still block the comparison. A stored interval is never an input
    to the reference calculation.
    """
    days = sorted(set(purchase_days))
    if blocked or len(days) < 2:
        return None, None
    first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    expected = round((last - first).days / (len(days) - 1), 3)
    if stored is None:
        return expected, False
    try:
        actual = Decimal(str(stored["average_repurchase_interval_days"]))
        count = Decimal(str(stored["purchase_day_count"]))
        matches = (
            actual.is_finite() and count.is_finite()
            and count == len(days)
            and str(stored["first_purchase_date"])[:10] == days[0]
            and str(stored["last_purchase_date"])[:10] == days[-1]
            and abs(actual - Decimal(str(expected))) < Decimal("0.0005")
        )
    except (KeyError, ValueError, TypeError, InvalidOperation):
        matches = False
    return expected, matches


def _verified_current_cadence_day(event, links, source_lines):
    """Independently verify one booked purchase against its exact receipt source.

    A receipt at/after cutover alone is not evidence that it was processed.
    The event source_line_id is the import line ID, not the receipt line ID.
    No name/date fallback and no production cadence calculation.
    """
    if len(links) != 1:
        return None
    link = links[0]
    line = source_lines.get((link["batch_reference"], link["external_line_ref"]))
    if not line:
        return None
    day, date_reason = _verified_purchase_day(event.get("purchase_date"), "receipt")
    aid = event.get("household_article_id")
    if (date_reason or day != line["day"]
            or event.get("event_type") != "purchase" or event.get("source") != "store_import"
            or event.get("source_reference") != link["batch_reference"]
            or event.get("source_line_id") != link["import_line_id"]
            or event.get("id") != link["event_id"]
            or not aid or aid != line["article_id"] or aid != link["import_article_id"]
            or link["event_reference_count"] != 1 or link["source_line_count"] != 1
            or str(event.get("article_number") or "") != line["sku"]
            or str(link.get("import_sku") or "") != line["sku"]):
        return None
    imported, _ = classify_package_count(
        link["quantity_raw"], link["unit_raw"], digital=line["digital"],
    )
    try:
        quantity = Decimal(str(event["quantity"]))
        if (quantity.is_finite() and quantity > 0
                and imported == line["quantity"] and quantity == line["quantity"]):
            return day
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None


def independent_baseline_replacement_forecast(
    purchases, *, cadence_verified, current_stock, minimum_stock,
    mode, horizon_days, today, verified_purchase_days=None,
):
    """Conditional Bijna op projection from independent original purchase days.

    This is deliberately separate from the runtime forecast service; it never
    reads stored predicted values. Only an untouched replacement-policy opening
    stock and independently verified purchase calendar can enter this proof.
    A forecast here is NOT proof that the Bijna op API displays the same item.
    """
    if not cadence_verified or mode != "consume_all_existing_before_purchase":
        return None
    quantity_days = {str(day)[:10] for day, _ in purchases}
    days = sorted(quantity_days if verified_purchase_days is None else
                  {str(day)[:10] for day in verified_purchase_days})
    # Older eligible calendar observations can extend cadence but cannot
    # supply opening-stock volume. The last purchase day must have proven
    # physical quantity in the independent opening-stock reconstruction.
    if (len(days) < 2 or not quantity_days.issubset(days)
            or days[-1] not in quantity_days):
        return None
    try:
        horizon = int(horizon_days)
        stock = Decimal(str(current_stock))
        # The runtime uses zero as a forecast boundary when no minimum is
        # configured; this is not an explicit minimum-stock trigger.
        threshold = Decimal(0) if minimum_stock is None else Decimal(str(minimum_stock))
        latest = date.fromisoformat(days[-1])
        first = date.fromisoformat(days[0])
        now = today if isinstance(today, date) else date.fromisoformat(str(today)[:10])
        interval = Decimal((latest - first).days) / Decimal(len(days) - 1)
        latest_quantity = sum(
            (Decimal(str(quantity)) for day, quantity in purchases
             if str(day)[:10] == days[-1]),
            Decimal(0),
        )
        if (horizon <= 0 or now < latest or interval <= 0
                or not all(v.is_finite() for v in (stock, threshold, latest_quantity))
                or stock <= 0 or threshold < 0 or latest_quantity <= 0
                or stock != latest_quantity):
            return None
        elapsed = Decimal((now - latest).days)
        # Use the original calendar span and repeat count, independently of
        # runtime cadence rounding. Cross multiplication avoids division
        # before the threshold decision; no historical demand debt.
        span = Decimal((latest - first).days)
        repeats = Decimal(len(days) - 1)
        rate_numerator = latest_quantity * repeats
        remaining_scaled = max(Decimal(0), stock * span - rate_numerator * elapsed)
        horizon_scaled = remaining_scaled - rate_numerator * horizon
        horizon_stock = horizon_scaled / span
        return {
            "status": "CONDITIONAL_ORIGINAL_PURCHASE_FORECAST_NOT_UI_VERIFIED",
            "predicted_quantity_at_horizon": str(round(horizon_stock, 3)),
            "low_stock_at_horizon": horizon_scaled <= threshold * span,
            "source_purchase_days": len(days),
            "forecast_horizon_days": horizon,
            "forecast_evaluation_date": now.isoformat(),
            "forecast_threshold_quantity": str(threshold),
            "forecast_threshold_basis": ("implicit_zero" if minimum_stock is None
                                         else "configured_minimum"),
            "latest_source_purchase_date": days[-1],
        }
    except (ValueError, TypeError, ArithmeticError, InvalidOperation, OverflowError):
        return None


def independent_confirmed_synonym_groups(conn, articles):
    """Independently read verified product edges, then scope to owned articles.

    This audit never calls the production synonym resolver. Catalogus edges
    without a nonblank confirmation, other inactive products, duplicate private
    representations and oversized components cannot establish a calendar.
    Deleted products are tombstones; independently exclude their incident edges.
    Return (safe membership, unresolved private members, linked members).
    """
    rows = conn.execute(text("""
        SELECT sl.left_product_id, sl.right_product_id, sl.confirmed_by,
               lp.status AS left_status, rp.status AS right_status
        FROM article_synonym_links sl
        LEFT JOIN global_products lp ON lp.id = sl.left_product_id
        LEFT JOIN global_products rp ON rp.id = sl.right_product_id
        WHERE TRIM(sl.confirmed_by) <> ''
        ORDER BY sl.left_product_id, sl.right_product_id
    """)).mappings().all()
    graph = defaultdict(set)
    invalid = set()
    for row in rows:
        if row.get("left_status") == "deleted" or row.get("right_status") == "deleted":
            continue  # never bridge active products through a deleted identity
        left, right = str(row["left_product_id"]), str(row["right_product_id"])
        graph[left].add(right)
        graph[right].add(left)
        if (str(row.get("left_status") or "").lower() != "active"
                or str(row.get("right_status") or "").lower() != "active"):
            invalid.update((left, right))
    by_product = defaultdict(list)
    for aid, article in articles.items():
        pid = str(article.get("global_product_id") or "").strip()
        if pid and str(article.get("status") or "active").lower() == "active":
            by_product[pid].append(aid)

    groups = {}
    unresolved = set()
    linked = {aid for pid in graph for aid in by_product.get(pid, ())}
    seen = set()
    for root in sorted(graph):
        if root in seen:
            continue
        component = {root}
        pending = [root]
        while pending:
            node = pending.pop()
            seen.add(node)
            for neighbor in graph[node] - component:
                component.add(neighbor)
                pending.append(neighbor)
        members = {aid for pid in component for aid in by_product.get(pid, ())}
        if (len(component) > 200 or component & invalid
                or any(len(by_product.get(pid, ())) > 1 for pid in component)):
            unresolved.update(members)
            continue
        if len(members) >= 2:
            value = tuple(sorted(members))
            for aid in members:
                groups[aid] = value
    return groups, unresolved, linked


def _identity_evidence_for_line(row, articles, catalog_articles):
    """Classify persisted identity evidence, never create or confirm a match."""
    aid = str(row.get("matched_article_id") or "").strip()
    pid = str(row.get("matched_global_product_id") or "").strip()
    if aid:
        article = articles.get(aid)
        if not article:
            return None, "household_link_not_owned_or_missing"
        if str(article.get("status") or "active").lower() != "active":
            return None, "household_link_inactive"
        if str(row.get("article_match_status") or "").lower() not in {"matched", "product_matched"}:
            return None, "household_link_match_status_unconfirmed"
        if pid and (str(article.get("global_product_id") or "") != pid
                    or str(row.get("matched_catalog_status") or "").lower() != "active"):
            return None, "household_catalog_link_conflict_or_inactive"
        return aid, "persisted_household_match"
    if not pid:
        return None, "no_household_or_catalog_link"
    if (str(row.get("article_match_status") or "").lower() not in {"matched", "product_matched"}
            or str(row.get("matched_catalog_status") or "").lower() != "active"):
        return None, "catalog_link_unconfirmed_or_inactive"
    # Runtime may use one uniquely owned active article for a matched
    # Catalogus identity. Report the candidate, but do not use it as
    # independent proof of a persisted household link.
    count = len(catalog_articles.get(pid, ()))
    return None, ("catalog_link_unique_household_candidate" if count == 1
                  else "catalog_link_multiple_household_candidates" if count > 1
                  else "catalog_link_without_household_candidate")


def _replacement_group_projection(members, purchases):
    """Independent last-product-day native counts, without a content ratio."""
    days = [day for member in members for day, _ in purchases.get(member, ())]
    latest = max(days, default=None)
    return {
        member: sum(qty for day, qty in purchases.get(member, ()) if day == latest)
        for member in members
    }


def _simple_daily_projection(purchases, mode):
    """Reference calculation, not the application's historical replay."""
    stock = 0
    calendar = defaultdict(int)
    for day, quantity in purchases:
        calendar[day] += quantity
    for day in sorted(calendar):
        quantity = calendar[day]
        if mode == "consume_all_existing_before_purchase":
            stock = quantity
        elif mode == "consume_purchased_quantity":
            stock = max(0, stock - quantity) + quantity
        elif mode == "none":
            stock += quantity
        else:
            return None
    return stock



def reconcile_baseline_only_current_stock(
    *, expected_baseline, stored_baseline, baseline_event_consistent,
    baseline_event_id, stock_snapshot, events,
):
    """Independent *conditional* source-to-current check for baseline-only ledgers.

    Never replay subsequent events using stored old/new balances as if those
    balances were independent expectations. Unknown event semantics and missing
    provenance remain unverified rather than falsely passing.
    """
    if expected_baseline is None:
        return "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE"
    if stored_baseline is None or not baseline_event_consistent:
        return "NOT_PROVEN_BASELINE_EVENT"
    if Decimal(str(expected_baseline)) != Decimal(str(stored_baseline)):
        return "NOT_PROVEN_BASELINE_MISMATCH"
    if len(events) != 1:
        return "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    event = events[0]
    if not (
        str(event.get("event_type") or "").lower() == "baseline"
        and str(event.get("source") or "").lower() == "historical_auto_stock"
        and str(event.get("id") or "") == str(baseline_event_id or "")
    ):
        return "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    return (
        "CONDITIONAL_MATCH_BASELINE_ONLY"
        if Decimal(str(stock_snapshot)) == Decimal(str(expected_baseline))
        else "CONDITIONAL_MISMATCH_BASELINE_ONLY"
    )



# Independently accepted signed movements, not the application's stored
# old_quantity/new_quantity balances or its inventory projection.
_POSITIVE_STOCK_EVENTS = frozenset({"purchase", "transfer_in"})
_NEGATIVE_STOCK_EVENTS = frozenset({"consume", "auto_repurchase", "transfer_out"})
_SIGNED_STOCK_EVENTS = frozenset({"manual_adjustment"})


def _finite_physical_count(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    return number


def replay_current_receipt_only_stock(*, events, verified_events, required_sources,
                                      current_snapshot, mode):
    """Prove zero-origin stock from a complete, exact current receipt ledger.

    Caller establishes absence of initial physical sources and opening baseline.
    Only exact owned receipt purchase links are accepted here. No stored
    old/new balances, inferred consumption, missing bookings or other events.
    """
    if not events or not required_sources or mode not in _MODES:
        return None, "NOT_PROVEN_BASELINE_EVENT"
    ids = [str(event.get("id") or "") for event in events]
    if not all(ids) or len(set(ids)) != len(ids):
        return None, "NOT_PROVEN_BASELINE_EVENT"
    if any(identifier not in verified_events for identifier in ids):
        return None, "NOT_PROVEN_BASELINE_EVENT"
    claims = [verified_events[identifier] for identifier in ids]
    keys = [claim["source_key"] for claim in claims]
    if len(set(keys)) != len(keys) or set(keys) != set(required_sources):
        return None, "NOT_PROVEN_BASELINE_EVENT"
    # Replacement/consumption across multiple purchase days would require
    # independently proven deduction movements. Do not invent those.
    if mode != "none" and len({claim["day"] for claim in claims}) != 1:
        return None, "NOT_PROVEN_BASELINE_EVENT"
    quantities = [_finite_physical_count(event.get("quantity")) for event in events]
    if any(qty is None or qty <= 0 or qty != _finite_physical_count(claim.get("quantity"))
           or event.get("event_type") != "purchase" or event.get("source") != "store_import"
           for event, qty, claim in zip(events, quantities, claims)):
        return None, "NOT_PROVEN_BASELINE_EVENT"
    expected = sum(quantities, Decimal(0))
    snapshot = _finite_physical_count(current_snapshot)
    if snapshot is None or snapshot < 0:
        return None, "NOT_PROVEN_INVALID_STOCK_SNAPSHOT"
    verdict = "MATCH" if expected == snapshot else "MISMATCH"
    return expected, f"CONDITIONAL_{verdict}_CURRENT_PURCHASE_LEDGER"


def baseline_event_review_reasons(*, stored, consistent, events, stock_rows, days,
                                  history_start, purchases, group_expected,
                                  synonym, non_older_source, cadence_blocked):
    """Explain a failed baseline-event proof without inferring opening stock."""
    reasons = []
    if stored is None:
        reasons.append("opening_baseline_absent")
        if not days:
            reasons.append("no_verified_purchase_calendar")
        elif any(day >= history_start for day in days):
            reasons.append("verified_purchase_day_not_before_window")
        if purchases:
            reasons.append("in_window_purchase_evidence_present")
        if group_expected:
            reasons.append("synonym_group_projection_present")
        if synonym:
            reasons.append("synonym_component_present")
        if non_older_source:
            reasons.append("in_window_current_or_undated_source_present")
        if cadence_blocked:
            reasons.append("purchase_calendar_unverified")
        if stock_rows:
            reasons.append("stored_stock_rows_present")
        if events:
            reasons.append("stored_stock_events_present")
    else:
        if not consistent:
            reasons.append("baseline_record_event_inconsistent")
        identifier = str(stored.get("inventory_event_id") or "")
        if not identifier:
            reasons.append("baseline_event_reference_absent")
        else:
            matches = [event for event in events if str(event.get("id") or "") == identifier]
            if len(matches) != 1:
                reasons.append("baseline_event_reference_not_unique_in_ledger")
            elif (str(matches[0].get("event_type") or "").lower() != "baseline"
                  or str(matches[0].get("source") or "").lower() != "historical_auto_stock"
                  or _finite_physical_count(matches[0].get("quantity"))
                     != _finite_physical_count(stored.get("baseline_quantity"))):
                reasons.append("baseline_event_ledger_facts_inconsistent")
    return sorted(set(reasons)) or ["other_baseline_event_evidence_missing"]


def replay_independent_signed_stock_events(
    *, expected_baseline, stored_baseline, baseline_event_consistent,
    baseline_event_id, events, current_snapshot, no_opening_stock_expected=False,
):
    """Reconstruct expected current packages/parties from independent sources.

    An ambiguous event or unverified original baseline fails closed. Do not
    use production old/new balances as expected values. A valid event's
    signed quantity supplies only its independent *movement* evidence.
    """
    if expected_baseline is None:
        return None, "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE"
    opening = _finite_physical_count(expected_baseline)
    recorded = _finite_physical_count(stored_baseline)
    # Older digital purchases may supply cadence evidence only. In that
    # explicitly proven scope the writer never creates an opening baseline.
    # An absent baseline for an in-window purchase is still unproven, even
    # when its calculated quantity happens to be zero.
    if (no_opening_stock_expected and opening == 0 and stored_baseline is None
            and not baseline_event_consistent and not baseline_event_id and not events
            and _finite_physical_count(current_snapshot) == 0):
        return Decimal(0), "CONDITIONAL_MATCH_NO_OPENING_STOCK"
    if opening is None or recorded is None or not baseline_event_consistent:
        return None, "NOT_PROVEN_BASELINE_EVENT"
    if opening != recorded:
        return None, "NOT_PROVEN_BASELINE_MISMATCH"
    baseline_id = str(baseline_event_id or "")
    baseline = [
        item for item in events if str(item.get("id") or "") == baseline_id
    ]
    if not baseline_id or len(baseline) != 1:
        return None, "NOT_PROVEN_BASELINE_EVENT"
    original = baseline[0]
    if (
        str(original.get("event_type") or "").lower() != "baseline"
        or str(original.get("source") or "").lower() != "historical_auto_stock"
        or _finite_physical_count(original.get("quantity")) != opening
    ):
        return None, "NOT_PROVEN_BASELINE_EVENT"
    ids = [str(item.get("id") or "") for item in events]
    if not all(ids) or len(set(ids)) != len(ids):
        return None, "NOT_PROVEN_DUPLICATE_EVENT_IDS"
    if not events or events[0] is not original:
        return None, "NOT_PROVEN_EVENT_ORDER"
    calculated = opening
    for item in events[1:]:
        event_type = str(item.get("event_type") or "").strip().lower()
        delta = _finite_physical_count(item.get("quantity"))
        if delta is None:
            return None, "NOT_PROVEN_INVALID_EVENT_QUANTITY"
        if event_type in _POSITIVE_STOCK_EVENTS:
            if delta <= 0:
                return None, "NOT_PROVEN_INCOMPATIBLE_EVENT_SIGN"
        elif event_type in _NEGATIVE_STOCK_EVENTS:
            if delta >= 0:
                return None, "NOT_PROVEN_INCOMPATIBLE_EVENT_SIGN"
        elif event_type not in _SIGNED_STOCK_EVENTS:
            return None, "NOT_PROVEN_UNKNOWN_EVENT_TYPE"
        calculated += delta
        if calculated < 0:
            return calculated, "CONDITIONAL_MISMATCH_NEGATIVE_EVENT_LEDGER"
    snapshot = _finite_physical_count(current_snapshot)
    if snapshot is None or snapshot < 0:
        return calculated, "NOT_PROVEN_INVALID_STOCK_SNAPSHOT"
    suffix = "BASELINE_ONLY" if len(events) == 1 else "EVENT_LEDGER"
    verdict = "MATCH" if calculated == snapshot else "MISMATCH"
    return calculated, f"CONDITIONAL_{verdict}_{suffix}"


def independent_minimum_stock_evidence(
    *, source_stock, stored_stock, minimum_stock, has_synonym_group,
    ledger_status,
):
    """Audit individual minimum threshold only; not predictive Bijna op.

    Synonym groups and predictions use distinct aggregation/forecast evidence.
    """
    result = {
        "scope": "individual_article_minimum_threshold_only",
        "expected_low_stock": None,
        "stored_snapshot_low_stock": None,
        "comparison": "NOT_INDEPENDENTLY_PROVEN",
    }
    if has_synonym_group:
        result["comparison"] = "NOT_PROVEN_SYNONYM_GROUP"
        return result
    if minimum_stock is None:
        result["comparison"] = "NOT_PROVEN_MINIMUM_STOCK_UNSET"
        return result
    try:
        minimum = Decimal(str(minimum_stock))
    except (InvalidOperation, ValueError, TypeError):
        minimum = None
    if minimum is None or not minimum.is_finite() or minimum < 0:
        result["comparison"] = "NOT_PROVEN_MINIMUM_STOCK_INVALID"
        return result
    source = _finite_physical_count(source_stock)
    snapshot = _finite_physical_count(stored_stock)
    if (
        source is None or snapshot is None
        or not str(ledger_status).startswith("CONDITIONAL_")
    ):
        result["comparison"] = "NOT_PROVEN_STOCK_RECONSTRUCTION"
        return result
    result["expected_low_stock"] = source <= minimum
    result["stored_snapshot_low_stock"] = snapshot <= minimum
    result["comparison"] = (
        "CONDITIONAL_MINIMUM_THRESHOLD_MATCH"
        if result["expected_low_stock"] == result["stored_snapshot_low_stock"]
        else "CONDITIONAL_MINIMUM_THRESHOLD_MISMATCH"
    )
    return result


def list_audit_households(conn):
    """Read-only stable ordinal choice for a local PO without technical UUID input."""
    rows = conn.execute(text("""
        SELECT hrc.household_id, hr.naam,
               (SELECT COUNT(*) FROM receipt_tables rt
                WHERE rt.household_id=hrc.household_id) AS receipt_count
        FROM household_receipt_history_cutovers hrc
        JOIN household_registry hr ON hr.id=hrc.household_id
        ORDER BY hrc.household_id
    """)).mappings().all()
    return [
        {"id": str(row["household_id"]), "name": str(row["naam"] or "Huishouden"),
         "receipts": int(row["receipt_count"] or 0)}
        for row in rows
    ]


def _household(conn, household_id=None):
    chosen = str(household_id if household_id is not None else (os.environ.get("REZZERV_AUDIT_HOUSEHOLD_ID") or "")).strip()
    if household_id is not None and not chosen:
        raise ValueError("Explicit household required")
    possible = [item["id"] for item in list_audit_households(conn)]
    if chosen:
        if chosen not in possible:
            raise ValueError("Requested household does not have a cutover in this runtime")
        return chosen, len(possible)
    if len(possible) != 1:
        raise ValueError(
            "Unique household cannot be inferred safely: "
            f"{len(possible)} historical households; set REZZERV_AUDIT_HOUSEHOLD_ID"
        )
    return possible[0], 1


def audit(conn, *, source_roots=(Path("/app/data"),), household_id=None):
    # The normal runtime keeps its original storage boundary. Isolated
    # caller-owned CI fixture storage can be admitted explicitly.
    database = conn.execute(text("""
        SELECT current_database() AS database,
               current_user AS runtime_role
    """)).mappings().one()
    owner, total_historical_households = _household(conn, household_id)
    cutoff = conn.execute(text("""
        SELECT first_current_purchase_date
        FROM household_receipt_history_cutovers
        WHERE household_id=:owner
    """), {"owner": owner}).scalar_one()
    history_start = f"{date.fromisoformat(str(cutoff)[:10]).year - 1}-01-01"
    article_rows = conn.execute(text("""
        SELECT id, naam, global_product_id, consumable, status,
               default_inventory_handling, min_stock, ideal_stock
        FROM household_articles
        WHERE household_id=:owner
    """), {"owner": owner}).mappings().all()
    articles = {str(r["id"]): dict(r) for r in article_rows}
    catalog_articles = defaultdict(list)
    for aid, article in articles.items():
        pid = str(article.get("global_product_id") or "").strip()
        if pid and str(article.get("status") or "active").lower() == "active":
            catalog_articles[pid].append(aid)
    settings_rows = conn.execute(text("""
        SELECT setting_key, setting_value
        FROM household_settings WHERE household_id=:owner AND setting_key IN
        ('consumable_auto_deduction_mode', 'article_auto_consume_overrides',
         'almost_out_prediction_enabled', 'almost_out_prediction_days')
    """), {"owner": owner}).mappings().all()
    settings = {str(r["setting_key"]): str(r["setting_value"] or "") for r in settings_rows}
    classification_origins = {
        str(row["household_article_id"]): str(row["setting_value"] or "")
        for row in conn.execute(text("""
            SELECT hs.household_article_id, hs.setting_value
            FROM household_article_settings hs
            JOIN household_articles ha ON ha.id=hs.household_article_id
            WHERE ha.household_id=:owner AND hs.setting_key='consumable_origin'
        """), {"owner": owner}).mappings().all()
    }
    household_mode = settings.get("consumable_auto_deduction_mode", "").strip('"').lower()
    has_overrides = bool(settings.get("article_auto_consume_overrides", "").strip("{} \t\r\n"))
    rows = conn.execute(text("""
        SELECT rtl.id AS line_id, rt.id AS receipt_id,
               rt.purchase_at, rt.purchase_at_source, rt.parse_status,
               rt.deleted_at AS deleted_receipt, rt.workflow_state,
               rr.sha256_hash, rr.storage_path, rr.deleted_at AS deleted_raw,
               rr.duplicate_of_raw_receipt_id,
               rs.type AS source_type, rs.source_path AS retailer_code,
               rtl.line_index, rtl.raw_label, rtl.corrected_raw_label,
               rtl.line_role, rtl.inventory_eligible, rtl.is_deleted,
               rtl.article_match_status, rtl.matched_article_id,
               rtl.matched_global_product_id, gp.status AS matched_catalog_status,
               rtl.external_article_code,
               rtl.barcode, rtl.quantity, rtl.corrected_quantity,
               rtl.unit, rtl.corrected_unit
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id
             AND rr.household_id=rt.household_id
        LEFT JOIN receipt_sources rs ON rs.id=rr.source_id
             AND rs.household_id=rt.household_id
        LEFT JOIN global_products gp ON gp.id=rtl.matched_global_product_id
        WHERE rt.household_id=:owner
        ORDER BY rt.purchase_at NULLS FIRST, rt.id, rtl.line_index, rtl.id
    """), {"owner": owner}).mappings().all()

    baselines = conn.execute(text("""
        SELECT b.household_article_id, b.quantity AS baseline_quantity,
               b.inventory_event_id,
               e.quantity AS event_quantity, e.event_type, e.source
        FROM household_historical_auto_stock_baselines b
        LEFT JOIN inventory_events e ON e.id=b.inventory_event_id
           AND e.household_id=b.household_id
           AND e.household_article_id=b.household_article_id
        WHERE b.household_id=:owner
    """), {"owner": owner}).mappings().all()
    baseline_by_article = {str(r["household_article_id"]): dict(r) for r in baselines}
    synonym_groups, unresolved_synonym_articles, synonym_articles = (
        independent_confirmed_synonym_groups(conn, articles)
    )
    current_rows = conn.execute(text("""
        SELECT id, household_article_id, aantal, status,
               space_id, sublocation_id
        FROM inventory WHERE household_id=:owner
        ORDER BY household_article_id, id
    """), {"owner": owner}).mappings().all()
    current_by_article = defaultdict(list)
    for item in current_rows:
        current_by_article[str(item["household_article_id"])].append(dict(item))
    event_rows = conn.execute(text("""
        SELECT id, household_article_id, event_type, source, quantity,
               old_quantity, new_quantity, purchase_date, effective_at,
               source_reference, source_line_id, created_at, article_number
        FROM inventory_events WHERE household_id=:owner
        ORDER BY household_article_id, effective_at, id
    """), {"owner": owner}).mappings().all()
    events_by_article = defaultdict(list)
    for item in event_rows:
        events_by_article[str(item["household_article_id"])].append(dict(item))
    manual_history = set(str(x) for x in conn.execute(text("""
        SELECT DISTINCT e.household_article_id
        FROM inventory_events e
        WHERE e.household_id=:owner
          AND e.household_article_id IS NOT NULL
          AND NOT (
            e.event_type='baseline' AND e.source='historical_auto_stock'
          )
    """), {"owner": owner}).scalars().all())
    cadence_rows = conn.execute(text("""
        SELECT household_article_id, purchase_day_count,
               average_repurchase_interval_days, first_purchase_date, last_purchase_date
        FROM household_historical_purchase_cadences
        WHERE household_id=:owner
    """), {"owner": owner}).mappings().all()
    cadence_by_article = {str(r["household_article_id"]): dict(r) for r in cadence_rows}
    outcomes = []
    purchases = defaultdict(list)
    cadence_days = defaultdict(set)
    cadence_uncertainties = defaultdict(set)
    current_cadence_sources = {}
    identity_counts = Counter()
    classification_counts = Counter()
    uncertainties = defaultdict(list)
    files = {}
    seen_source_hash = {}
    for raw in rows:
        r = dict(raw)
        rid = str(r["receipt_id"])
        line_id = str(r["line_id"])
        if rid not in files:
            files[rid] = _receipt_file_proof(r.get("storage_path"), r.get("sha256_hash"),
                                             source_roots=source_roots)
        day, date_reason = _verified_purchase_day(r.get("purchase_at"), r.get("purchase_at_source"))
        in_initial_window = bool(day) and history_start <= day < str(cutoff)[:10]
        aid = str(r.get("matched_article_id") or "")
        article = articles.get(aid)
        product = str(r.get("matched_global_product_id") or "")
        resolved_aid, identity_reason = _identity_evidence_for_line(r, articles, catalog_articles)
        proven_identity = resolved_aid is not None
        digital = r.get("source_type") == "retailer_api" and r.get("retailer_code") in ("ah", "jumbo", "lidl")
        qty, dimension = classify_package_count(
            r.get("corrected_quantity") if r.get("corrected_quantity") is not None else r.get("quantity"),
            r.get("corrected_unit") or r.get("unit"), digital=digital,
        )
        reason = None
        source_hash = str(r.get("sha256_hash") or "").lower()
        prior_receipt = seen_source_hash.setdefault(source_hash, rid) if source_hash else rid
        # Preserve the existing period/undated reporting contract. Only a
        # verified calendar day can establish an outside-window exclusion.
        # Keep the baseline scope unchanged; separately admit current source
        # facts for the purchase calendar, only when tied to a booked event.
        if (day and not date_reason and day >= str(cutoff)[:10]
                and aid and resolved_aid == aid and qty is not None
                and not (r.get("deleted_receipt") or r.get("deleted_raw") or r.get("is_deleted"))
                and not r.get("duplicate_of_raw_receipt_id") and source_hash and prior_receipt == rid
                and str(r.get("workflow_state") or "active").lower() == "active"
                and str(r.get("line_role") or "").lower() == "product"
                and r.get("inventory_eligible") and files[rid] == "source_sha256_verified"
                and str(r.get("parse_status") or "").lower() in {"parsed", "approved"}):
            current_cadence_sources[("receipt:" + rid, "receipt-line:" + line_id)] = {
                "article_id": aid, "day": day, "quantity": qty, "digital": digital,
                "sku": str(r.get("external_article_code") or ""),
            }
        if date_reason:
            reason = date_reason
        elif day < history_start and not digital:
            reason = "outside_initial_stock_reference_window"
        elif day >= str(cutoff)[:10]:
            reason = "current_receipt_not_initial_historical_stock"
        elif r.get("deleted_receipt") or r.get("deleted_raw") or r.get("is_deleted"):
            reason = "deleted_source_line"
        elif r.get("duplicate_of_raw_receipt_id") or (source_hash and prior_receipt != rid):
            reason = "duplicate_original_receipt"
        elif str(r.get("workflow_state") or "active").lower() != "active":
            reason = "inactive_receipt_workflow"
        elif str(r.get("line_role") or "").lower() != "product" or not r.get("inventory_eligible"):
            reason = "nonphysical_or_nonstock_line"
        elif not r.get("sha256_hash"):
            reason = "missing_original_source_hash"
        elif files[rid] != "source_sha256_verified":
            reason = "original_source_file_unverified"
        elif not (str(r.get("parse_status") or "").lower() in {"parsed", "approved"}
                  or digital and str(r.get("parse_status") or "").lower() in {"partial", "review_needed"}):
            reason = "historical_parse_status_ineligible"
        elif not proven_identity:
            reason = "unverified_household_or_catalog_identity"
        elif qty is None:
            reason = dimension
        elif day < history_start:
            # Older digital sources contribute calendar evidence only, not
            # opening-stock quantities. Require an actual owned receipt link.
            if aid and proven_identity and resolved_aid == aid:
                cadence_days[aid].add(day)
                if aid in unresolved_synonym_articles:
                    cadence_uncertainties[aid].add("confirmed_synonym_component_unverified")
            reason = "outside_initial_stock_reference_window"
        elif _mode_for_article(article, household_mode) == "direct_consumption":
            reason = "explicit_direct_consumption"

        # The eligible purchase calendar does not depend on the stock deduction
        # mode. Confirmed synonym membership is still unresolved by this audit.
        if reason is None:
            cadence_days[aid].add(day)
            if aid in unresolved_synonym_articles:
                cadence_uncertainties[aid].add("confirmed_synonym_component_unverified")
            if article and (article.get("consumable") is False or article.get("consumable") == 0) and aid not in classification_origins:
                reason = "legacy_false_consumable_provenance_unverified"
            elif aid in unresolved_synonym_articles:
                reason = "confirmed_synonym_component_unverified"
            elif aid in synonym_articles and _mode_for_article(article, household_mode) != "consume_all_existing_before_purchase":
                reason = "confirmed_synonym_component_requires_package_factor_audit"
            elif has_overrides:
                reason = "article_auto_consume_overrides_require_separate_verification"
            elif _mode_for_article(article, household_mode) is None:
                reason = "classification_or_auto_mode_not_independently_verifiable"
                classification_counts["consumable_unknown" if article.get("consumable") is None
                                      else "household_mode_unverified"] += 1
            else:
                purchases[aid].append((day, qty))
        elif aid and _blocks_initial_baseline(reason) and reason != "historical_parse_status_ineligible":
            cadence_uncertainties[aid].add(reason)
        if (in_initial_window and str(r.get("line_role") or "").lower() == "product"
                and r.get("inventory_eligible") and not r.get("is_deleted")
                and not r.get("deleted_receipt") and not r.get("deleted_raw")
                and not r.get("duplicate_of_raw_receipt_id") and prior_receipt == rid):
            identity_counts[(str(r.get("retailer_code") or "unknown"), identity_reason)] += 1
        if aid and _blocks_initial_baseline(reason) and not (day and day < history_start):
            uncertainties[aid].append(reason)
        outcomes.append({
            "receipt_id": rid, "line_id": line_id, "purchase_date": day or None,
            "in_initial_historical_window": in_initial_window,
            "original_text": r.get("raw_label"), "corrected_text": r.get("corrected_raw_label"),
            "retailer": r.get("retailer_code"), "retailer_sku": r.get("external_article_code"),
            "source_sha256": r.get("sha256_hash"), "source_file_check": files[rid],
            "household_article_id": aid or None,
            "linked_catalog_product": product or None,
            "physical_stock_eligible": bool(
                str(r.get("line_role") or "").lower() == "product"
                and r.get("inventory_eligible")
                and not (r.get("deleted_receipt") or r.get("deleted_raw") or r.get("is_deleted"))
            ),
            "identity_proof": "persisted_match_not_independent_confirmation" if proven_identity else "unverified",
            "identity_evidence_reason": identity_reason,
            "quantity_original": str(r.get("quantity")), "unit_original": r.get("unit"),
            "quantity_corrected": str(r.get("corrected_quantity")) if r.get("corrected_quantity") is not None else None,
            "unit_corrected": r.get("corrected_unit"),
            "package_quantity": qty, "quantity_reason": dimension,
            "classification_stored": str(article.get("consumable")) if article else None,
            "classification_origin_stored": classification_origins.get(aid),
            "expected_stock_effect": "excluded_or_unverified" if reason else "candidate_package_purchase",
            "reason": reason,
        })

    # Current purchases contribute to cadence, never to the opening-stock
    # quantity. Verify exact owned import/event/receipt links independently.
    current_events = []
    verified_current_purchases = {}
    for event in event_rows:
        if event["event_type"] not in {"purchase", "auto_repurchase"}:
            continue
        try:
            qty = Decimal(str(event["quantity"]))
            if not qty.is_finite() or qty <= 0:
                continue
        except (InvalidOperation, ValueError, TypeError):
            continue
        day, reason = _verified_purchase_day(event["purchase_date"], "receipt")
        aid = str(event["household_article_id"] or "")
        if not aid or aid not in articles:
            continue
        if reason:
            cadence_uncertainties[aid].add("current_purchase_date_unverified")
        elif day >= str(cutoff)[:10]:
            current_events.append(dict(event))
    if current_events:
        import_links = defaultdict(list)
        for link in conn.execute(text("""
            SELECT pil.id AS import_line_id, pil.processed_event_id AS event_id,
                   pil.matched_household_article_id AS import_article_id,
                   pil.external_article_code AS import_sku,
                   pil.external_line_ref, pil.quantity_raw, pil.unit_raw,
                   b.source_reference AS batch_reference,
                   (SELECT COUNT(*) FROM purchase_import_lines other
                    WHERE other.processed_event_id=pil.processed_event_id) AS event_reference_count,
                   (SELECT COUNT(*) FROM purchase_import_lines other
                    JOIN purchase_import_batches ob ON ob.id=other.batch_id
                    WHERE ob.household_id=b.household_id AND ob.source_type='receipt'
                      AND ob.source_reference=b.source_reference
                      AND other.external_line_ref=pil.external_line_ref) AS source_line_count
            FROM purchase_import_lines pil
            JOIN purchase_import_batches b ON b.id=pil.batch_id
            JOIN inventory_events e ON e.id=pil.processed_event_id AND e.household_id=b.household_id
            WHERE b.household_id=:owner AND b.source_type='receipt'
              AND pil.processing_status='processed'
              AND e.id = ANY(:event_ids)
        """), {"owner": owner, "event_ids": [e["id"] for e in current_events]}).mappings():
            import_links[str(link["event_id"])].append(dict(link))
        for event in current_events:
            aid = str(event["household_article_id"])
            day = _verified_current_cadence_day(
                event, import_links.get(str(event["id"]), ()), current_cadence_sources,
            )
            if day is None:
                cadence_uncertainties[aid].add("current_purchase_source_unverified")
            else:
                cadence_days[aid].add(day)
                link = import_links[str(event["id"])][0]
                verified_current_purchases[str(event["id"])] = {
                    "source_key": (link["batch_reference"], link["external_line_ref"]),
                    "day": day,
                    "quantity": current_cadence_sources[
                        (link["batch_reference"], link["external_line_ref"])
                    ]["quantity"],
                }
                if aid in unresolved_synonym_articles:
                    cadence_uncertainties[aid].add("confirmed_synonym_component_unverified")

    own_cadence_days = {aid: set(days) for aid, days in cadence_days.items()}
    # Independent calendar union: each confirmed, unambiguous product group
    # shares a purchase day, including purchases of its other members.
    # Propagate any failed source proof to every member, not only its origin.
    for group in set(synonym_groups.values()):
        dates = set().union(*(cadence_days.get(member, set()) for member in group))
        blockers = set().union(
            *(cadence_uncertainties.get(member, set()) for member in group)
        )
        for member in group:
            cadence_days[member].update(dates)
            cadence_uncertainties[member].update(blockers)

    # Full replacement can be independently compared in native counts.
    # A bad source/mode in any member blocks the entire group, not just that
    # article. Confirmed central products absent from this household have no
    # private stock; a lone valid member follows individual replacement.
    group_expected = {}
    for group in set(synonym_groups.values()):
        if has_overrides or any(
            _mode_for_article(articles.get(member), household_mode)
            != "consume_all_existing_before_purchase" for member in group
        ):
            for member in group:
                uncertainties[member].append("confirmed_synonym_component_requires_package_factor_audit")
            continue
        if any(uncertainties.get(member) for member in group):
            for member in group:
                uncertainties[member].append("confirmed_synonym_component_source_unverified")
            continue
        group_expected.update(_replacement_group_projection(group, purchases))

    # Do not let a calendar-only match hide an unbooked in-window, current
    # or undated physical source line for the same household article.
    non_older_source_articles = {
        row["household_article_id"] for row in outcomes
        if row["physical_stock_eligible"]
        and (not row["purchase_date"] or row["purchase_date"] >= history_start)
    }
    initial_or_undated_physical_articles = set()
    required_current_sources = defaultdict(set)
    for line in outcomes:
        if not line["physical_stock_eligible"]:
            continue
        aid = line["household_article_id"]
        day = line["purchase_date"]
        if not day or history_start <= day < str(cutoff)[:10]:
            initial_or_undated_physical_articles.add(aid)
        elif day >= str(cutoff)[:10]:
            required_current_sources[aid].add((
                "receipt:" + line["receipt_id"], "receipt-line:" + line["line_id"],
            ))
    comparisons = []
    for aid in sorted(set(purchases) | set(baseline_by_article) | set(current_by_article)
                      | set(events_by_article) | set(cadence_by_article) | set(cadence_days)
                      | set(uncertainties) | set(cadence_uncertainties) | set(group_expected)):
        article = articles.get(aid)
        mode = _mode_for_article(article, household_mode)
        expected = (
            (group_expected[aid] if aid in group_expected else
             _simple_daily_projection(purchases.get(aid, []), mode))
            if aid not in uncertainties and not has_overrides
            else None
        )
        stored = baseline_by_article.get(aid)
        recorded = int(stored["baseline_quantity"]) if stored else None
        baseline_event_consistent = bool(
            stored and stored.get("event_type") == "baseline"
            and stored.get("source") == "historical_auto_stock"
            and stored.get("event_quantity") is not None
            and Decimal(str(stored["event_quantity"])) == Decimal(str(stored["baseline_quantity"]))
        )
        days = sorted(cadence_days.get(aid, ()))
        cadence = cadence_by_article.get(aid)
        cadence_expected, cadence_matches = _conditional_cadence(
            days, cadence, blocked=bool(cadence_uncertainties.get(aid)),
        )
        baseline_blockers = set(uncertainties.get(aid, ()))
        if expected is None:
            if has_overrides:
                baseline_blockers.add("article_auto_consume_overrides_require_separate_verification")
            if mode not in _MODES:
                baseline_blockers.add("classification_or_auto_mode_not_independently_verifiable")
        comparison_status = (
            "NOT_INDEPENDENTLY_PROVEN" if expected is None
            else "MATCH" if expected == (recorded if recorded is not None else 0)
            else "MISMATCH"
        )
        stock_rows = current_by_article.get(aid, [])
        active_stock = sum(
            (Decimal(str(item["aantal"] or 0)) for item in stock_rows
             if str(item.get("status") or "active").lower() == "active"),
            Decimal(0),
        )
        evidence_events = events_by_article.get(aid, [])
        independently_expected_stock, stock_verdict = replay_independent_signed_stock_events(
            expected_baseline=expected,
            stored_baseline=recorded,
            baseline_event_consistent=baseline_event_consistent,
            baseline_event_id=stored.get("inventory_event_id") if stored else None,
            current_snapshot=active_stock,
            events=evidence_events,
            no_opening_stock_expected=(
                bool(own_cadence_days.get(aid))
                and all(day < history_start for day in own_cadence_days[aid])
                and article is not None and mode in _MODES
                and str(article.get("status") or "active").lower() == "active"
                and not purchases.get(aid)
                and (aid not in synonym_groups or group_expected.get(aid) == 0)
                and aid not in unresolved_synonym_articles
                and not cadence_uncertainties.get(aid)
                and aid not in non_older_source_articles and not stock_rows
            ),
        )
        # A first regular purchase may legitimately have no historical opening
        # row. Require the exact full current source set, no earlier physical
        # source, and no interacting current movement in a confirmed group.
        if (stock_verdict == "NOT_PROVEN_BASELINE_EVENT" and stored is None
                and expected == 0 and not has_overrides and article
                and str(article.get("status") or "active").lower() == "active"
                and aid not in initial_or_undated_physical_articles
                and aid not in uncertainties and not cadence_uncertainties.get(aid)
                and aid not in unresolved_synonym_articles
                and not any(required_current_sources.get(member)
                            or any(str(event.get("id") or "") in verified_current_purchases
                                   or event.get("event_type") != "baseline"
                                   for event in events_by_article.get(member, ()))
                            for member in synonym_groups.get(aid, ()) if member != aid)):
            independently_expected_stock, stock_verdict = replay_current_receipt_only_stock(
                events=evidence_events, verified_events=verified_current_purchases,
                required_sources=required_current_sources.get(aid, ()),
                current_snapshot=active_stock, mode=mode,
            )
        minimum_evidence = independent_minimum_stock_evidence(
            source_stock=independently_expected_stock,
            stored_stock=active_stock,
            minimum_stock=article.get("min_stock") if article else None,
            has_synonym_group=aid in synonym_articles,
            ledger_status=stock_verdict,
        )
        prediction = None
        if (str(settings.get("almost_out_prediction_enabled") or "").strip('"').lower()
                in {"true", "1"}
                and stock_verdict == "CONDITIONAL_MATCH_BASELINE_ONLY"
                and aid not in synonym_articles and aid not in uncertainties
                and not has_overrides and article):
            prediction = independent_baseline_replacement_forecast(
                purchases.get(aid, ()),
                cadence_verified=cadence_matches is True,
                current_stock=independently_expected_stock,
                minimum_stock=article.get("min_stock"),
                mode=mode,
                horizon_days=settings.get("almost_out_prediction_days"),
                today=date.today(),
                verified_purchase_days=days,
            )
        comparisons.append({
            "household_article_id": aid,
            "current_stock_snapshot": str(active_stock),
            "current_stock_rows": [
                {key: str(value) if value is not None else None
                 for key, value in item.items()}
                for item in stock_rows
            ],
            "all_stock_events": [
                {key: str(value) if value is not None else None
                 for key, value in item.items()}
                for item in evidence_events
            ],
            "current_stock_reconciliation": stock_verdict,
            "baseline_event_review_reasons": baseline_event_review_reasons(
                stored=stored, consistent=baseline_event_consistent, events=evidence_events,
                stock_rows=stock_rows, days=days, history_start=history_start,
                purchases=purchases.get(aid), group_expected=aid in group_expected,
                synonym=aid in synonym_articles or aid in unresolved_synonym_articles,
                non_older_source=aid in non_older_source_articles,
                cadence_blocked=bool(cadence_uncertainties.get(aid)),
            ) if stock_verdict == "NOT_PROVEN_BASELINE_EVENT" else [],
            "conditional_expected_current_stock": str(independently_expected_stock) if independently_expected_stock is not None else None,
            "minimum_threshold_evidence": minimum_evidence,
            "predictive_bijna_op_evidence": (
                prediction if prediction is not None
                else "NOT_INDEPENDENTLY_PROVEN_WITHOUT_FORECAST_AND_GROUP_PROVENANCE"
            ),
            "conditional_expected_baseline": expected,
            "stored_baseline": recorded,
            "baseline_event_integrity": baseline_event_consistent if stored else None,
            "comparison_status": comparison_status,
            "uncertainties": sorted(set(uncertainties.get(aid, []))),
            "baseline_uncertainty_reasons": sorted(baseline_blockers) if expected is None else [],
            "protected_current_or_manual_events": aid in manual_history,
            "observed_historical_purchase_dates": days,
            "historical_cadence_stored": {
                key: str(value) for key, value in cadence.items()
            } if cadence else None,
            "conditional_expected_cadence_days": cadence_expected,
            "conditional_cadence_matches": cadence_matches,
            "cadence_uncertainties": sorted(cadence_uncertainties.get(aid, ())),
            "note": "Conditional replay only; confirmed synonyms, consumption provenance, current cadence and original barcode proof require further independent evidence.",
        })

    return {
        "status": "READ_ONLY_DIAGNOSTIC_NOT_FINAL_ACCEPTANCE",
        "database_name": database["database"],
        "database_role": database["runtime_role"],
        "household_id": owner,
        "historical_household_count": total_historical_households,
        "cutover": str(cutoff),
        "history_start": history_start,
        "all_receipt_line_count": len(rows),
        "historical_line_count": sum(x["in_initial_historical_window"] for x in outcomes),
        "outside_initial_window_or_undated_lines": sum(not x["in_initial_historical_window"] for x in outcomes),
        "source_file_proofs": {key: value for key, value in sorted(files.items())},
        "unresolved_source_files": sum(value != "source_sha256_verified" for value in files.values()),
        "line_count_unverified_or_excluded": sum(bool(x["reason"]) for x in outcomes),
        "current_stock_rows_examined": len(current_rows),
        "inventory_events_examined": len(event_rows),
        "conditional_baseline_mismatches": sum(x["comparison_status"] == "MISMATCH" for x in comparisons),
        "conditional_cadence_mismatches": sum(x["conditional_cadence_matches"] is False for x in comparisons),
        "conditional_cadence_matches": sum(x["conditional_cadence_matches"] is True for x in comparisons),
        "stored_cadences_unverified": sum(x["historical_cadence_stored"] is not None
                                          and x["conditional_cadence_matches"] is None for x in comparisons),
        "independently_resolved_synonym_components": len(set(synonym_groups.values())),
        "unresolved_synonym_members": len(unresolved_synonym_articles),
        "identity_evidence_counts": [
            {"provider": provider, "reason": reason, "lines": count}
            for (provider, reason), count in sorted(identity_counts.items())
        ],
        # Independent, separate quality dimensions: Catalogus backlog is
        # Artikelbeheer work, not a physical receipt import error (PO 29A).
        "physical_source_lines_examined": sum(
            bool(x["in_initial_historical_window"] and x["physical_stock_eligible"])
            for x in outcomes
        ),
        "physical_lines_without_household_article": sum(
            bool(x["in_initial_historical_window"] and x["physical_stock_eligible"]
                 and not x["household_article_id"])
            for x in outcomes
        ),
        "physical_lines_without_catalogus_link": sum(
            bool(x["in_initial_historical_window"] and x["physical_stock_eligible"]
                 and not x["linked_catalog_product"])
            for x in outcomes
        ),
        "verified_original_source_files": sum(
            proof == "source_sha256_verified" for proof in files.values()
        ),
        "classification_uncertainty_line_counts": dict(sorted(classification_counts.items())),
        "conditional_baselines_unverified": sum(x["comparison_status"] == "NOT_INDEPENDENTLY_PROVEN" for x in comparisons),
        "conditional_current_stock_matches": sum(x["current_stock_reconciliation"] == "CONDITIONAL_MATCH_BASELINE_ONLY" for x in comparisons),
        "conditional_no_opening_stock_matches": sum(x["current_stock_reconciliation"] == "CONDITIONAL_MATCH_NO_OPENING_STOCK" for x in comparisons),
        "conditional_current_stock_mismatches": sum(x["current_stock_reconciliation"] == "CONDITIONAL_MISMATCH_BASELINE_ONLY" for x in comparisons),
        "conditional_event_ledger_matches": sum(x["current_stock_reconciliation"] in {
            "CONDITIONAL_MATCH_EVENT_LEDGER", "CONDITIONAL_MATCH_CURRENT_PURCHASE_LEDGER"
        } for x in comparisons),
        "conditional_event_ledger_mismatches": sum(
            x["current_stock_reconciliation"].startswith("CONDITIONAL_MISMATCH_EVENT_LEDGER")
            or x["current_stock_reconciliation"] == "CONDITIONAL_MISMATCH_CURRENT_PURCHASE_LEDGER"
            for x in comparisons
        ),
        "conditional_current_purchase_ledger_matches": sum(
            x["current_stock_reconciliation"] == "CONDITIONAL_MATCH_CURRENT_PURCHASE_LEDGER"
            for x in comparisons
        ),
        "conditional_minimum_threshold_matches": sum(x["minimum_threshold_evidence"]["comparison"] == "CONDITIONAL_MINIMUM_THRESHOLD_MATCH" for x in comparisons),
        "conditional_minimum_threshold_mismatches": sum(x["minimum_threshold_evidence"]["comparison"] == "CONDITIONAL_MINIMUM_THRESHOLD_MISMATCH" for x in comparisons),
        "current_stock_not_independently_proven": sum(x["current_stock_reconciliation"].startswith("NOT_PROVEN") for x in comparisons),
        "conditional_source_forecasts_not_ui_verified": sum(
            isinstance(x["predictive_bijna_op_evidence"], dict)
            for x in comparisons
        ),
        "explicit_prediction_enabled": settings.get("almost_out_prediction_enabled", ""),
        "prediction_window_days": settings.get("almost_out_prediction_days", ""),
        "limitations": [
            "A persisted match is not independent Catalogus/GTIN identity proof.",
            "Cadence is conditional on eligible historical source observations and exact current receipt purchase bookings; missing or unresolved links may hide further purchase days. Current non-receipt or unverified purchases remain unproven. Stock classification alone is not a cadence blocker.",
            "Source-file mismatches, missing files, weighted units, synonyms, explicit overrides and historical cutoffs require further cross-check.",
            "Current stock uses independent source-derived baseline, followed by only proven signed purchases, consumptions, manual adjustments and transfers. Unknown events fail closed; stored old/new event balances are NOT reused as expected values.",
            "Older verified calendar-only articles without in-window or current physical sources, baseline, events or stock rows may conditionally match zero without an opening-stock booking.",
            "First regular purchases can conditionally prove current stock without an opening row only with complete exact current purchase links, no initial physical source, no interacting group movements and no unexplained deduction.",
            "A stored source-to-household match is not independent identity proof. A conditional event ledger match is not full practice acceptance.",
            "The individual minimum-stock threshold is independently compared when safe. Product-type synonyms and predictive Bijna op remain explicitly unverified without separate source proof.",
            "No inventory, receipt, article, setting or product was modified.",
        ],
        "lines": outcomes,
        "comparisons": comparisons,
    }


def main():
    if DATASTORE_KIND != "postgresql":
        raise SystemExit("STOP: runtime is not PostgreSQL")
    configured = get_runtime_datastore_info()
    if configured.get("policy") != "postgresql-only":
        raise SystemExit("STOP: backend does not enforce postgresql-only runtime")
    list_mode = len(sys.argv) == 2 and sys.argv[1] == "--list-households"
    choice = None
    if not list_mode and len(sys.argv) > 1:
        if len(sys.argv) != 2 or not sys.argv[1].startswith("--household-index="):
            raise SystemExit("STOP: only --list-households or --household-index=N is supported")
        raw_choice = sys.argv[1].split("=", 1)[1]
        if not raw_choice.isascii() or not raw_choice.isdecimal() or not 1 <= int(raw_choice) <= 10000:
            raise SystemExit("STOP: invalid household choice")
        choice = int(raw_choice)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            options = list_audit_households(conn)
            if list_mode:
                if not options:
                    raise ValueError("No household with a historical cutoff")
                for index, option in enumerate(options, start=1):
                    print(f"{index}. {option['name']} ({option['receipts']} bonnen)")
                conn.rollback()
                return
            if choice is not None:
                if choice > len(options):
                    raise ValueError("Household choice no longer exists; restart the audit")
                os.environ["REZZERV_AUDIT_HOUSEHOLD_ID"] = options[choice - 1]["id"]
            report = audit(conn)
            conn.rollback()
    except Exception as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2) from None
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()

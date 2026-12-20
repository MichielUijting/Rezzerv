"""Read-only trusted historical receipt source -> automatic household stock policy.

Historical Kassa hiding is not a requirement to mark old receipts approved.
The evidence is a proven, durable article match, physical line role, original
receipt date and household cutover. No on-screen or per-item confirmation.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json

from sqlalchemy import text
from app.services.receipt_weight_party import (
    is_weight_party, stock_units_for_receipt, original_weight_label, source_mass_description,
)

from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.services.historical_household_stock_replay import (
    replay_historical_stock, MAX_HISTORICAL_PURCHASE_LINES,
)
from app.services.receipt_historical_learning_service import (
    _HISTORICAL_PRODUCT_LINES_SQL, _date,
)
from app.services.receipt_historical_import_policy import (
    historical_history_start_date, read_household_cutover,
)
from app.services.product_day_auto_consume_service import (
    AUTO_CONSUME_NONE, AUTO_CONSUME_PURCHASED_QUANTITY,
    AUTO_CONSUME_ALL_EXISTING,
    normalize_household_auto_consume_mode,
    normalize_article_auto_consume_mode,
    resolve_auto_consume_effective_mode,
    normalize_article_auto_consume_overrides_map,
)
from app.services.synonym_auto_consume_identity import (
    confirmed_household_synonym_group,
)
from app.services.synonym_auto_consume_service import _verified_household_package_factors

# Do not alter PR2's separate "approved receipt" learning contract. An
# already parsed historical receipt never needs ordinary Kassa approval just
# to determine its household's autonomous historical stock.
_HISTORICAL_AUTO_SOURCE_SQL = _HISTORICAL_PRODUCT_LINES_SQL.replace(
    "  AND rt.approved_at IS NOT NULL\n",
    "  AND (lower(trim(COALESCE(rt.parse_status, ''))) IN ('parsed', 'approved')\n"
    "       OR (lower(trim(COALESCE(rt.parse_status, ''))) IN ('partial', 'review_needed')\n"
    "           AND rs.type = 'retailer_api'\n"
    "           AND rs.source_path IN ('ah', 'jumbo', 'lidl')))\n",
).replace(
    "rt.store_name, rr.sha256_hash,",
    "rt.store_name, rr.sha256_hash, rs.type AS source_type, rs.source_path AS source_provider, "
    "rtl.raw_label, rtl.corrected_raw_label, rtl.external_article_code, rtl.barcode, "
    "rt.approved_at AS receipt_approved_at, rt.parse_status AS receipt_parse_status, "
    "rtl.is_validated AS line_is_validated,",
).replace(
    "JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id",
    "JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id AND rr.household_id = rt.household_id "
    "LEFT JOIN receipt_sources rs ON rs.id = rr.source_id AND rs.household_id = rt.household_id",
).replace(
    "AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL",
    "AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL "
    "AND rr.duplicate_of_raw_receipt_id IS NULL "
    "AND COALESCE(rt.workflow_state, 'active') = 'active'",
)

# The opening-stock window is NOT an article-identity or purchase-calendar
# window. Retain the same trusted source/household/cutover guards; include
# older digital receipts for private identity and cadence only.
_HISTORICAL_ARTICLE_SOURCE_SQL = _HISTORICAL_AUTO_SOURCE_SQL.replace(
    "AND CAST(rt.purchase_at AS DATE) >= :earliest_date",
    "AND (CAST(rt.purchase_at AS DATE) >= :earliest_date "
    "OR (rs.type = 'retailer_api' AND rs.source_path IN ('ah', 'jumbo', 'lidl')))",
)

_CANONICAL_MODE = {
    AUTO_CONSUME_NONE, AUTO_CONSUME_PURCHASED_QUANTITY, AUTO_CONSUME_ALL_EXISTING,
}
def _is_weight_party(value, unit, *, digital_receipt=False):
    # One shared authority for the same physical purchase across all sources.
    return is_weight_party(value, unit)


def _stock_units(value, unit, *, digital_receipt=False) -> int | None:
    return stock_units_for_receipt(
        value, unit, historical=True, digital_receipt=digital_receipt,
    )


def _is_digital_purchase(row):
    return row.get("source_type") == "retailer_api" and row.get("source_provider") in {"ah", "jumbo", "lidl"}


def _setting_modes(conn, owner):
    """Read canonical setting keys; match main's currently shipped values."""
    rows = conn.execute(text("""
        SELECT setting_key, setting_value
        FROM household_settings
        WHERE household_id=:household_id
          AND setting_key IN (
            'consumable_auto_deduction_mode', 'article_auto_consume_overrides'
          )
    """), {"household_id": owner}).mappings().all()
    options = {str(row["setting_key"]): row.get("setting_value") for row in rows}
    household_mode = normalize_household_auto_consume_mode(
        options.get("consumable_auto_deduction_mode")
    )
    raw_overrides = options.get("article_auto_consume_overrides")
    try:
        overrides = json.loads(raw_overrides) if raw_overrides else {}
    except (TypeError, ValueError):
        overrides = {}
    return household_mode, normalize_article_auto_consume_overrides_map(overrides)


def _effective_mode(article: dict, household_mode: str, overrides: dict) -> str:
    # Read only persisted classifications. Unknown follows the household
    # mode (14A); only an audited stored No changes that mode. The historical
    # writer synchronizes Catalogus decisions and guarded hints before replay.
    stored = article.get("consumable")
    consumable = bool(stored) if stored is not None else None
    override = normalize_article_auto_consume_mode(overrides.get(str(article["id"])))
    return resolve_auto_consume_effective_mode(household_mode, override, consumable)


def _owned_articles(conn, owner: str) -> dict:
    rows = conn.execute(text("""
        SELECT ha.id, ha.naam, ha.global_product_id, ha.consumable,
               ha.default_inventory_handling,
               gp.status AS global_product_status,
               gp.size_value, gp.size_unit
        FROM household_articles ha
        LEFT JOIN global_products gp ON gp.id = ha.global_product_id
        WHERE ha.household_id = :household_id
          AND COALESCE(ha.status, 'active') = 'active'
        ORDER BY ha.id
    """), {"household_id": owner}).mappings().all()
    if len(rows) > MAX_HISTORICAL_PURCHASE_LINES:
        raise ValueError("Te veel huishoudartikelen voor veilige automatische voorraad")
    return {str(row["id"]): dict(row) for row in rows}


def _resolve_article_from_line(line: dict, articles: dict, unique_catalog: dict):
    requested = str(line.get("matched_article_id") or "").strip()
    explicit = str(line.get("explicit_household_article_id") or "").strip()
    pid = str(line.get("product_id") or "").strip()
    claimed_pid = str(line.get("matched_global_product_id") or "").strip()
    status = str(line.get("article_match_status") or "").strip().lower()
    # product_id is the LEFT JOIN result. A dangling stored Catalogus
    # claim is not equivalent to a genuinely private household match.
    if claimed_pid and claimed_pid != pid:
        return None
    if requested and (requested != explicit or explicit not in articles):
        return None
    # A stored household ID is not proof that Kassa actually matched this line.
    # Validate the persisted match status even when no Catalogus product exists.
    # Otherwise classification-pending/unmatched private articles acquire stock.
    if requested and status not in {"matched", "product_matched"}:
        return None
    if pid and (str(line.get("product_status") or "").lower() != "active"
                or status not in {"matched", "product_matched"}):
        return None
    if requested:
        article = articles[requested]
        linked = str(article.get("global_product_id") or "").strip()
        # If both identities are supplied, the owned household article must
        # actually carry the same Catalogus identity. An empty link is not
        # evidence of agreement; do not silently repair it during replay.
        if pid and linked != pid:
            return None
        return requested
    if not pid:
        return None
    candidates = unique_catalog.get(pid, ())
    return candidates[0] if len(candidates) == 1 else None


def _confirmed_group_factors(conn, *, owner, articles, modes, candidates):
    """Resolve confirmed groups; conversion is required for partial deduction.

    Incomplete identity or conflicting modes retain independent processing.
    Full replacement needs no package factor because it removes all old units.
    """
    mapping = {}
    factors = {}
    seen = set()
    for article_id in sorted(candidates):
        if article_id in seen:
            continue
        article = articles[article_id]
        if not article.get("global_product_id"):
            continue
        if str(article.get("global_product_status") or "active").lower() != "active":
            continue
        group = confirmed_household_synonym_group(conn, owner, article_id)
        if len(group) < 2:
            continue
        seen.update(group)
        if any(member not in articles for member in group):
            continue
        if any(str(articles[member].get("default_inventory_handling") or "STOCK").upper()
               == "DIRECT_CONSUMPTION" for member in group):
            continue
        if len({modes[member] for member in group}) != 1:
            continue
        size_by_article = {}
        if modes[article_id] != AUTO_CONSUME_ALL_EXISTING:
            verified = _verified_household_package_factors(conn, owner, group)
            if verified is None:
                continue
            _, size_by_article = verified
        for member in group:
            mapping[member] = tuple(group)
            if member in size_by_article:
                factors[member] = size_by_article[member]
    return mapping, factors


def load_automatic_historical_stock(conn, *, household_id: str,
                                    include_identity_proof: bool = False,
                                    include_review_details: bool = False) -> dict:
    if include_review_details and not include_identity_proof:
        raise ValueError("Expliciet identiteitsbewijs vereist")
    if include_identity_proof:
        return _load_automatic_historical_stock(
            conn, household_id=household_id, include_identity_proof=True,
            include_review_details=include_review_details,
        )
    return _load_automatic_historical_stock(conn, household_id=household_id)


def _load_automatic_historical_stock(conn, *, household_id: str,
                                     diagnostic_exclusions: frozenset[str] = frozenset(),
                                     include_identity_proof: bool = False,
                                     include_review_details: bool = False) -> dict:
    """Read-only complete replay for the entire household, no page truncation."""
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("Actief regulier huishouden ontbreekt")
    cutoff = read_household_cutover(conn, owner)
    if cutoff is None:
        return {"status": "legacy_not_enabled", "household_id": owner,
                "writes_inventory": False, "quantities": {}, "source_line_count": 0}

    history_start = historical_history_start_date(cutoff)
    source = conn.execute(text(_HISTORICAL_ARTICLE_SOURCE_SQL), {
        "household_id": owner,
        "earliest_date": history_start,
        "row_limit": MAX_HISTORICAL_PURCHASE_LINES + 1,
    }).mappings().all()
    if len(source) > MAX_HISTORICAL_PURCHASE_LINES:
        return {"status": "source_limit_reached", "household_id": owner,
                "writes_inventory": False, "quantities": {}, "source_line_count": 0}
    source = [row for row in source if str(row["receipt_table_id"]) not in diagnostic_exclusions]
    articles = _owned_articles(conn, owner)
    household_mode, overrides = _setting_modes(conn, owner)
    modes = {aid: _effective_mode(article, household_mode, overrides)
             for aid, article in articles.items()}
    by_catalog = defaultdict(list)
    for article in articles.values():
        pid = str(article.get("global_product_id") or "").strip()
        if pid and str(article.get("global_product_status") or "").lower() == "active":
            by_catalog[pid].append(str(article["id"]))
    purchases = []
    weighted_articles = set()
    excluded = 0
    # Distinguish reliable purchases left without a usable private identity
    # from intentional exclusions. These are counts, not another matcher.
    coverage = dict(physical_lines=0, linked_lines=0, direct_consumption_lines=0,
                    unresolved_identity_lines=0, unproven_quantity_lines=0,
                    missing_source_lines=0)
    older_coverage = dict(physical_lines=0, linked_lines=0,
                          unresolved_identity_lines=0, unproven_quantity_lines=0,
                          missing_source_lines=0)
    older_days = defaultdict(set)
    older_proof = []
    for raw in source:
        row = dict(raw)
        day = _date(row.get("purchase_at"))
        if not day or day >= cutoff or (day < history_start and not _is_digital_purchase(row)):
            excluded += 1
            continue
        if str(row.get("purchase_at_source") or "").strip().lower() == "import_default":
            excluded += 1
            continue
        semantics = derive_receipt_line_semantics(row)
        if semantics.get("line_role") != "product" or not semantics.get("inventory_eligible"):
            excluded += 1
            continue
        digital = _is_digital_purchase(row)
        older = day < history_start
        line_coverage = older_coverage if older else coverage
        if digital:
            line_coverage["physical_lines"] += 1
        quantity = _stock_units(row.get("quantity"), row.get("unit"), digital_receipt=digital)
        if quantity is None:
            if digital:
                line_coverage["unproven_quantity_lines"] += 1
            excluded += 1
            continue
        if not row.get("sha256_hash"):
            if digital:
                line_coverage["missing_source_lines"] += 1
            excluded += 1
            continue
        article_id = _resolve_article_from_line(row, articles, by_catalog)
        # A Catalogus fallback may support a read-only replay but cannot prove
        # that the purchase itself has been attached to the household article.
        if digital:
            if not article_id or str(row.get("matched_article_id") or "") != article_id:
                line_coverage["unresolved_identity_lines"] += 1
            else:
                line_coverage["linked_lines"] += 1
        if article_id is None:
            excluded += 1
            continue
        article = articles[article_id]
        if older:
            # No stock quantity, baseline or stock-group input from before
            # the opening-stock reference window. Require the exact persisted
            # private link, not the read-only Catalogus fallback, for cadence.
            if str(row.get("matched_article_id") or "") == article_id:
                older_days[article_id].add(day.isoformat())
                older_proof.append((day.isoformat(), article_id, str(row["receipt_table_id"]),
                                    str(row["line_id"]), str(row["sha256_hash"])))
            continue
        if str(article.get("default_inventory_handling") or "STOCK").upper() == "DIRECT_CONSUMPTION":
            if digital and str(row.get("matched_article_id") or "") == article_id:
                coverage["direct_consumption_lines"] += 1
            excluded += 1
            continue
        # Unproven precise source mass is NOT a verified fixed package factor.
        if (_is_weight_party(row.get("quantity"), row.get("unit"), digital_receipt=_is_digital_purchase(row))
                or source_mass_description(row.get("quantity"), row.get("unit")) is not None):
            weighted_articles.add(article_id)
        purchases.append({
            "household_id": owner,
            "household_article_id": article_id,
            "purchase_date": day.isoformat(),
            "quantity": quantity,
            "original_weight": (original_weight_label(row.get("quantity"), row.get("unit"))
                                or source_mass_description(row.get("quantity"), row.get("unit"))),
            "receipt_id": str(row["receipt_table_id"]),
            "line_id": str(row["line_id"]),
            "raw_sha": str(row["sha256_hash"]),
        })

    groups, package_sizes = _confirmed_group_factors(
        conn, owner=owner, articles=articles, modes=modes,
        candidates={p["household_article_id"] for p in purchases},
    )
    # Variable-weight parties cannot provide fixed conversion factors.
    # Full replacement uses native parties and does not convert them.
    unsafe_members = {member for aid in weighted_articles
                      if modes[aid] != AUTO_CONSUME_ALL_EXISTING
                      for member in groups.get(aid, (aid,))}
    groups = {aid: group for aid, group in groups.items() if aid not in unsafe_members}
    package_sizes = {aid: size for aid, size in package_sizes.items() if aid not in unsafe_members}
    result = replay_historical_stock(
        household_id=owner, cutoff=cutoff, purchases=purchases, modes=modes,
        synonym_groups=groups, package_sizes=package_sizes,
    )
    # Diagnostic counts are not identity proof and never mutate the receipts.
    from app.services.historical_onboarding_repair_audit import (
        summarize_historical_repair_evidence, prediction_setting_blockers,
    )
    repair_evidence = {
        **summarize_historical_repair_evidence(
            source, articles, **({"identity_proof_conn": conn, "household_id": owner,
                                  "include_review_details": include_review_details}
                                 if include_identity_proof else {}),
        ),
        **prediction_setting_blockers(conn, owner),
    }
    return {
        **result,
        "repair_evidence": repair_evidence,
        "article_coverage": coverage,
        "older_history_article_coverage": older_coverage,
        "older_history_purchase_days": {aid: sorted(days) for aid, days in sorted(older_days.items())},
        "older_history_cadence_proof": sorted(older_proof),
        # The replay fingerprint omits unresolved lines. For processing-status
        # evidence include ALL source rows, including those not yet linked,
        # plus the canonical replay. Never store or expose the source content.
        # Unlike the review revision, this scope excludes the derived article
        # and Catalogus links that the writer itself may change. It proves
        # whether a later replay contains newly arrived or changed raw inputs.
        "processing_input_revision": sha256(json.dumps([
            [row.get(key) for key in (
                "receipt_table_id", "line_id", "sha256_hash", "purchase_at",
                "purchase_at_source", "source_type", "source_provider", "raw_label",
                "external_article_code", "barcode", "quantity", "unit",
                "line_role", "inventory_eligible",
            )] for row in sorted(source, key=lambda row: str(row["line_id"]))
        ], default=str, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "processing_source_revision": sha256(json.dumps({
            "rows": sorted((dict(row) for row in source), key=lambda row: str(row["line_id"])),
            "replay": result["source_fingerprint"],
        }, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "status": "calculated",
        "source_rows": len(source),
        "excluded_untrusted_rows": excluded,
        "confirmed_synonym_groups": len(set(groups.values())),
        "synonym_groups": groups,
        "writes_inventory": False,
    }

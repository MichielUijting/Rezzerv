"""Local operator evidence for a new household, never a repair or status authority."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import date
import hashlib
import json
from pathlib import Path

from sqlalchemy import text

PROVIDERS = ("ah", "jumbo", "lidl")
STAGES = ("M0", "M1", "M2", "M3", "M4")
MAX_RECEIPTS = 5000
MAX_LINES = 100000

# A successful no-purchase resync may legitimately create or update transport
# bookkeeping. Keep those count deltas visible, but distinguish them from
# persistent receipt, purchase, article and stock facts.
_SYNC_BOOKKEEPING_COUNTS = frozenset({
    "queue_items", "personal_runs", "ah_outcomes",
    "household_jumbo_runs", "household_lidl_runs",
})

_COUNTS = """
SELECT
 (SELECT COUNT(*) FROM raw_receipts WHERE household_id=:owner) AS raw_receipts,
 (SELECT COUNT(*) FROM receipt_tables WHERE household_id=:owner) AS receipts,
 (SELECT COUNT(*) FROM household_articles WHERE household_id=:owner) AS articles,
 (SELECT COUNT(*) FROM inventory WHERE household_id=:owner) AS inventory_positions,
 (SELECT COUNT(*) FROM inventory_events WHERE household_id=:owner) AS inventory_events,
 (SELECT COUNT(*) FROM purchase_import_batches WHERE household_id=:owner) AS import_batches,
 (SELECT COUNT(*) FROM loyalty_stamp_transactions WHERE household_id=:owner) AS loyalty_transactions,
 (SELECT COUNT(*) FROM household_historical_auto_stock_baselines WHERE household_id=:owner) AS baselines,
 (SELECT COUNT(*) FROM household_historical_purchase_cadences WHERE household_id=:owner) AS cadences,
 (SELECT COUNT(*) FROM retailer_import_queue WHERE household_id=:owner) AS queue_items,
 (SELECT COUNT(*) FROM personal_retailer_account_credentials WHERE household_id=:owner) AS personal_credentials,
 (SELECT COUNT(*) FROM retailer_account_credentials WHERE household_id=:owner) AS household_credentials,
 (SELECT COUNT(*) FROM personal_retailer_history_runs WHERE household_id=:owner) AS personal_runs,
 (SELECT COUNT(*) FROM retailer_ah_import_outcomes WHERE household_id=:owner) AS ah_outcomes,
 (SELECT COUNT(*) FROM household_jumbo_import_runs WHERE household_id=:owner) AS household_jumbo_runs,
 (SELECT COUNT(*) FROM household_settings WHERE household_id=:owner AND setting_key='lidl_browser_import_run_v1') AS household_lidl_runs
"""
_RECEIPTS_BASE = """
SELECT rr.id AS raw_id, rr.sha256_hash, rr.storage_path,
       rs.source_path AS provider, rt.id AS receipt_id, rt.parse_status,
       rt.total_amount, rt.discount_total, rt.purchase_at, rt.purchase_at_source,
       rt.line_count, rt.workflow_state, rt.approved_at, rt.reviewed_at,
       rt.retailer_import_quality_json
FROM raw_receipts rr
LEFT JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rr.household_id
LEFT JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id AND rt.household_id=rr.household_id
  AND rt.deleted_at IS NULL
WHERE rr.household_id=:owner AND rr.deleted_at IS NULL
  AND rr.duplicate_of_raw_receipt_id IS NULL
"""
_RECEIPTS = _RECEIPTS_BASE + "ORDER BY rr.id,rt.id LIMIT :limit\n"
_LINES_BASE = """
SELECT rt.id AS receipt_id, rtl.id, rtl.line_role, rtl.inventory_eligible,
       rtl.line_total, rtl.discount_amount, rtl.quantity, rtl.unit_price,
       rtl.raw_label, rtl.normalized_label, rtl.unit,
       rtl.matched_article_id, ha.id AS own_article_id,
       rtl.matched_global_product_id, ha.global_product_id AS own_catalog_product_id,
       rtl.external_article_code, rtl.barcode,
       rtl.is_deleted, rtl.is_validated, rtl.line_index,
       rtl.corrected_line_total, rtl.corrected_quantity,
       rtl.corrected_raw_label, rtl.corrected_unit, rtl.corrected_unit_price,
       (SELECT COUNT(*) FROM inventory_events e
        WHERE e.household_id=:owner AND e.source_line_id=rtl.id) AS event_count
FROM receipt_tables rt
JOIN receipt_table_lines rtl ON rtl.receipt_table_id=rt.id
LEFT JOIN household_articles ha ON ha.id=rtl.matched_article_id AND ha.household_id=:owner
WHERE rt.household_id=:owner AND rt.deleted_at IS NULL
"""
_LINES = _LINES_BASE + "ORDER BY rt.id,rtl.id LIMIT :limit\n"
_QUEUE = """
SELECT provider,status,COUNT(*) AS count FROM retailer_import_queue
WHERE household_id=:owner GROUP BY provider,status ORDER BY provider,status
"""
_PERSONAL_RUNS = """
SELECT user_id,provider,scan_complete,queue_ids,run_id FROM personal_retailer_history_runs
WHERE household_id=:owner ORDER BY user_id,provider
"""
_PERSONAL_AH = """
SELECT user_id,known_receipt_ids_json,last_sync_at FROM personal_retailer_account_credentials
WHERE household_id=:owner AND provider='ah' ORDER BY user_id
"""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(",", ":")).encode()).hexdigest()


def stock_component_fingerprints(stock):
    """Aggregate-only fingerprints of the existing sorted row-digest lists.

    Keep the legacy all-table fingerprint unchanged. Component hashes identify
    which table changed, not why a row changed or whether stock is incorrect.
    """
    return {
        table: {"row_count": len(row_digests), "sha256": digest(row_digests)}
        for table, row_digests in stock.items()
    }


def household_article_field_fingerprints(rows):
    """Locate future same-count changes without exporting article values.

    Bind every field value to its row identity: swapping values across rows
    must change the fingerprint. No change cause or repair authority is inferred.
    """
    if not rows:
        return {"row_count": 0, "fields": {}}
    fields = sorted(rows[0].keys())
    return {
        "row_count": len(rows),
        "fields": {
            field: digest(sorted(digest([str(row["id"]), row[field]]) for row in rows))
            for field in fields
        },
    }


def _rows(conn, query, owner, **extra):
    return conn.execute(text(query), {"owner": owner, **extra}).mappings().all()


def _array(raw):
    value = json.loads(raw)
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ValueError("invalid checkpoint")
    if len(set(value)) != len(value):
        raise ValueError("duplicate checkpoint")
    return value


def stage_result(stage, counts, previous=None):
    if stage == "A":
        if previous is not None:
            raise ValueError("existing household diagnosis cannot extend a practice sequence")
        return "existing_household_diagnosis_only"
    if stage not in STAGES:
        raise ValueError("invalid stage")
    if stage == "M0":
        if previous is not None:
            raise ValueError("M0 cannot have previous evidence")
        return "clean_observed" if counts and all(v == 0 for v in counts.values()) else "not_clean"
    if previous is None:
        raise ValueError("previous snapshot required")
    return "observations_only"


def compare(previous, current):
    if previous.get("stage") not in STAGES or current.get("stage") not in STAGES:
        raise ValueError("existing household diagnosis is not a practice checkpoint")
    if previous["household_id"] != current["household_id"]:
        raise ValueError("different household")
    if previous["schema"] != current["schema"]:
        raise ValueError("different report schema")
    if previous.get("database_context") != current.get("database_context"):
        raise ValueError("different logical database or schema")
    if previous.get("snapshot_sha256") != digest({k:v for k,v in previous.items() if k != "snapshot_sha256"}):
        raise ValueError("previous snapshot digest mismatch")
    # Automatic onboarding must never be interrupted merely to obtain M1.
    optional_m1 = previous["stage"] == "M0" and current["stage"] == "M2"
    if not optional_m1 and STAGES.index(current["stage"]) != STAGES.index(previous["stage"]) + 1:
        raise ValueError("unexpected measurement order")
    if previous["stage"] == "M0" and previous["stage_result"] != "clean_observed":
        raise ValueError("M0 was not clean")
    if set(previous["counts"]) != set(current["counts"]):
        raise ValueError("different count coverage")
    # A missing M1 must not block continued observations or be converted into
    # a pass by later checkpoints. Carry the actual observed sequence forward.
    prior_stages = previous.get("comparison", {}).get("observed_stages")
    if prior_stages is None:
        prior_stages = [previous["stage"]]
    if (not isinstance(prior_stages, list) or not prior_stages
            or any(stage not in STAGES for stage in prior_stages)
            or prior_stages != [stage for stage in STAGES if stage in prior_stages]
            or prior_stages[-1] != previous["stage"]):
        raise ValueError("invalid observed measurement sequence")
    observed_stages = [*prior_stages, current["stage"]]
    missing_stages = [stage for stage in STAGES[:STAGES.index(current["stage"]) + 1]
                      if stage not in observed_stages]
    count_delta = {k: current["counts"][k] - previous["counts"][k] for k in current["counts"]}
    business_counts_unchanged = all(delta == 0 for key, delta in count_delta.items()
                                    if key not in _SYNC_BOOKKEEPING_COUNTS)
    persisted_facts_unchanged = (current["receipt_fingerprints"] == previous["receipt_fingerprints"]
                                 and current["stock_fingerprint"] == previous["stock_fingerprint"])
    repeat = current["stage"] == "M4"
    prior_requirements = previous.get("comparison", {}).get("stage_requirement_results")
    if prior_requirements is None:
        prior_requirements = {previous["stage"]: previous.get("onboarding_evidence", {}).get("stage_requirements_observed") is True}
    stage_requirements = {**prior_requirements, current["stage"]: current.get("onboarding_evidence", {}).get("stage_requirements_observed") is True}
    return {
        "stage_requirement_results": stage_requirements,
        "household_defaults_unchanged": (current.get("household_defaults") == previous.get("household_defaults")) if repeat else None,
        "all_onboarding_measurement_requirements_observed": repeat and not missing_stages and all(stage_requirements.get(stage) is True for stage in STAGES),
        "previous_stage": previous["stage"],
        "previous_snapshot_sha256": previous["snapshot_sha256"],
        "observed_stages": observed_stages,
        "missing_required_stages": missing_stages,
        "all_required_measurements_observed": repeat and not missing_stages,
        "m1_not_separately_observed": "M1" in missing_stages,
        "count_delta": count_delta,
        "sync_bookkeeping_count_delta": {key: delta for key, delta in count_delta.items()
                                         if key in _SYNC_BOOKKEEPING_COUNTS},
        "receipt_records_added": len(set(current["receipt_fingerprints"]) - set(previous["receipt_fingerprints"])),
        "receipt_records_removed": len(set(previous["receipt_fingerprints"]) - set(current["receipt_fingerprints"])),
        "repeat_unchanged": (all(delta == 0 for delta in count_delta.values())
                             and persisted_facts_unchanged) if repeat else None,
        "repeat_business_facts_unchanged": (business_counts_unchanged
                                           and persisted_facts_unchanged) if repeat else None,
    }


def _lidl_source_line_key(line):
    """Match original source facts, never a household or Catalogus identity."""
    from app.maintenance.ah_pdf_comparison import _label, _number
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics

    semantics = derive_receipt_line_semantics(line)
    raw = str(line.get("raw_label") or "")
    label = _label(line.get("normalized_label") or line.get("raw_label"))
    if not raw or not label or semantics["line_role"] not in {"product", "financial", "loyalty"}:
        return None
    values = tuple(_number(line.get(field)) for field in (
        "quantity", "unit_price", "line_total", "discount_amount",
    ))
    if values[2] is None or (semantics["line_role"] == "product"
                              and (values[0] is None or values[1] is None)):
        return None
    return (raw, label, semantics["line_role"], semantics["inventory_eligible"],
            _label(line.get("unit")), *values)


def _lidl_verified_transaction_cleanup(raw, line):
    """Audit the historical text cleanup without reinterpreting a purchase.

    The printed tail may precede the separately observed discount, and a
    weighed line prints an extended amount rather than the price per kg.
    Reuse the producer's tail grammar; admit these alternatives only when
    the existing numeric observations support them. The caller separately
    requires a complete, occurrence-bounded match to the retained source.
    """
    from decimal import Decimal
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
    from app.maintenance.ah_pdf_comparison import _number
    from app.services.receipt_weight_party import is_weight_party

    quantity, price, net, discount = (_number(line.get(field)) for field in
        ("quantity", "unit_price", "line_total", "discount_amount"))
    # Never treat malformed, nonempty observations as missing facts.
    if any(line.get(field) not in (None, "") and value is None
           for field, value in zip(("quantity", "unit_price", "line_total", "discount_amount"),
                                   (quantity, price, net, discount))):
        return None
    if net is None:
        return None
    if is_weight_party(quantity, line.get("unit")):
        if price is None or price <= 0 or net < 0 or (discount is not None and discount < 0):
            return None
        gross = net + (discount or Decimal(0))
        # The source normalization already verifies the weight continuation.
        # Its existing cent tolerance covers rounded extended mass prices.
        if abs(quantity * price - gross) > Decimal("0.011"):
            return None
        name, count, _, total = clean_lidl_transaction_label(raw, line_total=gross)
        # A weight line is not a count-of-packages transaction tail.
        return name if total is not None and count is None else None
    name, _, _, total = clean_lidl_transaction_label(
        raw, quantity=quantity, unit_price=price, line_total=net)
    if total is not None:
        return name
    # A discount must actually reconcile the observed gross line; do not
    # simply drop numeric constraints to make a label pass.
    if (discount is None or discount <= 0 or quantity is None or price is None
            or quantity <= 0 or quantity != quantity.to_integral_value()
            or price <= 0 or net < 0):
        return None
    gross = net + discount
    if abs(quantity * price - gross) > Decimal("0.01"):
        return None
    name, _, _, total = clean_lidl_transaction_label(
        raw, quantity=quantity, unit_price=price, line_total=gross)
    return name if total is not None else None


def correction_field_evidence(lines, provider, *, source_lines=None):
    """Describe populated fields without inventing their provenance.

    Historical Lidl normalization itself may write corrected_raw_label.
    A matching derived label is consistent with that operation, not proof
    that it ran or that no person edited the line. A hash-verified replay
    can additionally prove the *value* of a label-only correction, without
    proving its historical author. Never change a stored review flag.
    """
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
    lines = list(lines)
    source_counts = Counter()
    stored_counts = Counter()
    if provider == "lidl" and source_lines is not None:
        source_counts = Counter(_lidl_source_line_key(line) for line in source_lines)
        stored_counts = Counter(_lidl_source_line_key(line) for line in lines
                                if not line.get("is_deleted"))

    fields = ("corrected_raw_label", "corrected_quantity", "corrected_unit", "corrected_line_total")
    counts = dict.fromkeys(fields, 0)
    populated_lines = 0
    lidl_label_consistent = 0
    lidl_label_source_verified = 0
    other_populated_lines = 0
    for line in lines:
        if line.get("is_deleted"):
            continue
        present = [key for key in fields if line.get(key) is not None]
        if not present:
            continue
        populated_lines += 1
        for key in present:
            counts[key] += 1
        if provider == "lidl" and present == ["corrected_raw_label"]:
            raw = " ".join(str(line.get("raw_label") or "").split())
            normalized, _, _, _ = clean_lidl_transaction_label(raw)
            if normalized and normalized != raw and line["corrected_raw_label"] == normalized:
                lidl_label_consistent += 1
                # A plausible suffix alone is not source proof. Require the
                # same raw text, normalized description, structured role,
                # unit and original numeric facts, with sufficient source
                # occurrences for ALL active copies of that original key.
                key = _lidl_source_line_key(line)
                verified_name = _lidl_verified_transaction_cleanup(raw, line)
                # The cleaned printed label and the structured source's
                # (possibly longer) name are distinct observations. The key
                # already requires the stored normalized name to agree with
                # the retained canonical source, not with the printed label.
                if (key is not None
                        and verified_name == line["corrected_raw_label"]
                        and 0 < stored_counts[key] <= source_counts[key]):
                    lidl_label_source_verified += 1
                continue
        other_populated_lines += 1
    return {
        "populated_lines": populated_lines,
        "field_counts": counts,
        "lidl_label_only_consistent_with_historical_normalization": lidl_label_consistent,
        "other_populated_lines": other_populated_lines,
        "lidl_label_only_value_verified_against_retained_source": lidl_label_source_verified,
        "correction_values_not_proven": populated_lines - lidl_label_source_verified,
        "correction_origin_proven": False,
    }


def _purchase_day(value):
    # Compare only the calendar day, as the historical product-day contract
    # does. A date-only provider value cannot independently prove a time.
    try:
        return date.fromisoformat(str(value)[:10]) if value is not None else None
    except (ValueError, TypeError):
        return None


def _verified_exclusive_ah_redemption(envelope, row, stored, canonical, parsed, pdf, dependencies):
    """Audit the existing authenticated zero-purchase tender authority.

    Financial proof is distinct from approval or a loyalty balance. No
    transaction is created and neither receipt status nor source is changed.
    """
    from decimal import Decimal
    from app.integrations.retailer_receipts.source_document_evidence import MAX_SOURCE_DOCUMENT_BYTES
    from app.services.ah_pdf_fallback import _zero_purchase_stamp_payment_lines, _amount
    from app.receipt_ingestion.service_parts.text_extraction import _extract_pdf_text
    from app.maintenance.ah_pdf_comparison import parse_original_pdf

    payload = envelope.receipt
    if (envelope.provider != "ah"
            or payload.get("_ah_pdf_fallback_source") != "authenticated_original_pdf_v1"
            or not pdf or len(pdf) > MAX_SOURCE_DOCUMENT_BYTES
            or not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF")
            or hashlib.sha256(pdf).hexdigest() != payload.get("_ah_pdf_sha256")
            or dependencies != {"import_batches": 0, "direct_events": 0, "loyalty_transactions": 0}
            or row.get("workflow_state") != "active" or row.get("parse_status") != "review_needed"
            or row.get("purchase_at_source") == "import_default"
            or row.get("line_count") != 2 or len(stored) != 2
            or len({line.get("line_index") for line in stored}) != 2
            or _amount(row.get("total_amount")) != 0
            or _amount(row.get("discount_total")) not in (None, Decimal(0))
            or _amount(parsed.total_amount) != 0
            or _amount(parsed.discount_total) not in (None, Decimal(0))):
        return None
    if (canonical.quality is None or not canonical.quality.requires_review
            or {w.get("code") for w in canonical.receipt.warnings}
               not in ({"AH_PDF_FALLBACK_REVIEW_REQUIRED"},
                       {"AH_PDF_FALLBACK_REVIEW_REQUIRED", "AH_RETURN_PAYMENT_REVIEW_REQUIRED"})):
        return None
    expected = _zero_purchase_stamp_payment_lines(
        payload, _extract_pdf_text(pdf), expected_total=_amount(row["total_amount"]),
        api_total=_amount(payload.get("totalAmount")), detail_total=_amount(payload.get("total")),
    )
    if not expected:
        return None

    def facts(lines, persisted=False):
        result = Counter()
        for line in lines:
            if persisted:
                if (line.get("line_role") != "financial" or line.get("inventory_eligible") != 0
                        or line.get("is_deleted") or line.get("is_validated")
                        or line.get("event_count") != 0
                        or any(line.get(k) is not None for k in (
                            "matched_article_id", "matched_global_product_id", "external_article_code",
                            "corrected_raw_label", "corrected_quantity", "corrected_unit",
                            "corrected_unit_price", "corrected_line_total"))):
                    return None
            elif line.get("line_type") != "payment":
                return None
            label = line.get("raw_label")
            value = _amount(line.get("line_total"))
            if (value is None or value <= 0 or line.get("normalized_label") != label
                    or any(line.get(k) is not None for k in (
                        "quantity", "unit_price", "unit", "barcode", "retailer_sku", "discount_amount"))):
                return None
            result[(label, value)] += 1
        return result

    expected_facts = Counter((line["name"], _amount(line["lineTotal"])) for line in expected)
    if facts(stored, persisted=True) != expected_facts or facts(parsed.lines) != expected_facts:
        return None
    header = parse_original_pdf(pdf)
    day = _purchase_day(row.get("purchase_at"))
    if (day is None or day != _purchase_day(parsed.purchase_at)
            or day != _purchase_day(header.purchase_at)
            or not header.is_receipt or "albert heijn" not in str(header.store_name or "").casefold()):
        return None
    # The two observations represent one settlement, not two cash flows.
    return {"kind": "exclusive_ah_stamp_redemption", "redeemed_amount": str(_amount(expected[0]["lineTotal"])),
            "refund_amount": str(_amount(expected[1]["lineTotal"])),
            "purchase_total": "0", "review_status_retained": True,
            "original_payment_block_verified": True, "downstream_transactions_absent": True}


def _exclusive_redemption_dependencies(conn, owner, rid):
    return dict(conn.execute(text("""
        SELECT
          (SELECT COUNT(*) FROM purchase_import_batches b
           WHERE b.household_id=:owner AND b.source_type='receipt'
             AND b.source_reference=:ref) AS import_batches,
          (SELECT COUNT(*) FROM inventory_events e
           WHERE e.household_id=:owner AND
             (e.source_reference=:ref OR e.source_line_id IN
               (SELECT l.id FROM receipt_table_lines l WHERE l.receipt_table_id=:rid)
              OR e.id IN (SELECT pil.processed_event_id FROM purchase_import_lines pil
                 JOIN purchase_import_batches b ON b.id=pil.batch_id
                 WHERE b.household_id=:owner AND b.source_reference=:ref))) AS direct_events,
          (SELECT COUNT(*) FROM loyalty_stamp_transactions t
           WHERE t.household_id=:owner AND t.receipt_table_id=:rid) AS loyalty_transactions
    """), {"owner": owner, "rid": rid, "ref": "receipt:" + rid}).mappings().one())


def is_financial_action_candidate(header):
    """Cheap prefilter only: never a financial decision or approval proof."""
    from decimal import Decimal, InvalidOperation
    if header.get("parse_status") != "review_needed" or header.get("line_count") != 2:
        return False
    try:
        return Decimal(str(header.get("total_amount"))) == 0
    except (TypeError, ValueError, InvalidOperation):
        return False


def read_verified_ah_financial_action(conn, *, household_id, receipt_id, roots):
    """Exact source-based explanation for a single authorized receipt.

    Never assigns Kassa status, approves, creates a transaction or repairs
    stored data. Missing, changed or conflicting source evidence gives no
    special action. Reuse the same proof and dependency query as stage A.
    """
    from app.maintenance.ah_duplicate_audit import _identity_evidence
    from app.maintenance.ah_pdf_comparison import _read_bounded
    from app.integrations.retailer_receipts.source_document_evidence import observe_original_pdf
    from app.services.receipt_discount_aliases import read_discount_aliases

    owner, rid = str(household_id or "").strip(), str(receipt_id or "").strip()
    if not owner or owner == "0" or not rid:
        return None
    rows = _rows(conn, _RECEIPTS_BASE + """
        AND rt.id=:rid AND rs.type='retailer_api' AND rs.source_path='ah'
        AND rt.workflow_state='active' AND rt.parse_status='review_needed'
        AND rt.total_amount=0 AND rt.line_count=2
        ORDER BY rr.id,rt.id LIMIT :limit
    """, owner, rid=rid, limit=2)
    if len(rows) != 1:
        return None
    row = rows[0]
    lines = _rows(conn, _LINES_BASE + """
        AND rt.id=:rid ORDER BY rt.id,rtl.id LIMIT :limit
    """, owner, rid=rid, limit=3)
    if len(lines) != 2:
        return None
    try:
        _, payload, state, _ = _identity_evidence(row, roots)
        if (state != "verified_sha256"
                or payload.get("_ah_pdf_fallback_source") != "authenticated_original_pdf_v1"
                or payload.get("products") != []):
            return None
        path = Path(str(row["storage_path"] or ""))
        root = next(r for r in roots if path.resolve().is_relative_to(r.resolve()))
        raw = _read_bounded(path, root)
        state, pdf = observe_original_pdf(path, root, json.loads(raw)["receipt"], str(row["sha256_hash"]))
        if state != "verified_sha256" or not pdf:
            return None
        result = compare_source(
            raw, row, [dict(line) for line in lines], "ah",
            original_ah_pdf=pdf,
            discount_aliases=read_discount_aliases(conn, household_id=owner, provider="ah",
                                                  exclude_receipt_id=rid),
            exclusive_redemption_dependencies=_exclusive_redemption_dependencies(conn, owner, rid),
        )
        return verified_financial_action(result)
    except (ValueError, TypeError, KeyError, OSError, StopIteration, AttributeError, ArithmeticError):
        return None


def verified_financial_action(source):
    """Presentation only, based on a server-derived exact source comparison."""
    from decimal import Decimal
    if not isinstance(source, dict) or source.get("status") != "conditional_match":
        return None
    settlement = source.get("financial_only_settlement") or {}
    if (not isinstance(settlement, dict)
            or settlement.get("kind") != "exclusive_ah_stamp_redemption"
            or settlement.get("review_status_retained") is not True
            or settlement.get("original_payment_block_verified") is not True
            or settlement.get("downstream_transactions_absent") is not True):
        return None
    try:
        redeemed = Decimal(str(settlement["redeemed_amount"]))
        refunded = Decimal(str(settlement["refund_amount"]))
        total = Decimal(str(settlement["purchase_total"]))
        if (not all(x.is_finite() for x in (redeemed, refunded, total))
                or redeemed <= 0 or refunded != redeemed or total != 0):
            return None
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return None
    return {"kind": "verified_financial_only_no_physical_action",
            "resolution_status": "financially_explained_no_physical_action",
            "physical_action_required": False,
            "message": "Koopzegels verzilverd: uitsluitend financiële afwikkeling. "
                       "Geen aankoop, goedkeuring voor Uitpakken of voorraadboeking nodig. "
                       "De technische beoordelingsstatus blijft behouden.",
            "redeemed_amount": str(redeemed), "purchase_total": str(total),
            "approval_authorized": False, "writes_database": False}


def summarize_financial_action_scope(observations):
    """Distinguish historical source retention from current Kassa actions.

    A verified settlement is not a recorded approval, loyalty mutation or
    new workflow state. Missing evidence is never counted as resolved.
    """
    counts = Counter()
    for entry in observations:
        if verified_financial_action(entry.get("financial_source_reconciliation")) is None:
            continue
        scope = entry.get("financial_receipt_scope")
        if scope not in {"historical", "current", "legacy", "review_required"}:
            scope = "unverified"
        counts[scope] += 1
    return {"verified_no_physical_action_by_receipt_scope": dict(sorted(counts.items())),
            "verified_no_physical_action_total": sum(counts.values()),
            "receipt_approval_inferred": False, "writes_database": False,
            "limitations": ["Technical parser review and original receipts are retained.",
                            "Current Kassa receipts remain visible; no automatic removal or approval."]}


def compare_source(raw, row, stored_lines, provider, *, original_ah_pdf=None, discount_aliases=None,
                   exclusive_redemption_dependencies=None):
    """Compare persisted facts to canonical replay of the retained source.
    This is not an independent proof of the retailer's complete history.
    """
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.maintenance.ah_pdf_comparison import _line_facts, _number
    from app.services.retailer_import_quality import build_import_quality
    from decimal import Decimal
    if hashlib.sha256(raw).hexdigest() != str(row["sha256_hash"]):
        return {"status":"not_proven","reasons":["source_hash_mismatch"]}
    try:
        envelope=RetailerReceiptEnvelope.model_validate_json(raw)
        if envelope.provider!=provider:
            raise ValueError("provider mismatch")
        canonical=normalize_retailer_receipt(envelope,scan_id="quality-audit",
                                            document_sha256=hashlib.sha256(raw).hexdigest(), original_ah_pdf=original_ah_pdf,
                                            discount_aliases=discount_aliases)
        parsed=canonical_to_receipt_parse_result(canonical)
        active=[line for line in stored_lines if not line.get("is_deleted")]
        expected_products,expected_financial,expected_incomplete=_line_facts(parsed.lines, include_line_discount=True)
        actual_products,actual_financial,actual_incomplete=_line_facts(active, include_line_discount=True)
        current_quality = build_import_quality(parsed, provider)
        differences=[]
        missing=[]
        expected_day = _purchase_day(parsed.purchase_at)
        actual_day = _purchase_day(row.get("purchase_at"))
        if expected_day is None or actual_day is None or row.get("purchase_at_source") == "import_default":
            missing.append("purchase_day_unverified")
        elif expected_day != actual_day:
            differences.append("purchase_day")
        for key in ("total_amount","discount_total"):
            a,b=_number(getattr(parsed,key)),_number(row[key])
            if a is None or b is None:
                if key=="total_amount" or a!=b:
                    missing.append(key+"_unverified")
            elif abs(a-b)>Decimal("0.01"):
                differences.append(key)
        if expected_products!=actual_products:
            differences.append("product_facts")
        if expected_financial!=actual_financial:
            differences.append("financial_or_loyalty_facts")
        if expected_incomplete or actual_incomplete or not expected_products:
            missing.append("incomplete_line_evidence")
        if canonical.quality is None or canonical.quality.requires_review:
            missing.append("canonical_source_review")
        # Source-derived canonical line types are more precise than the stored
        # broad financial role. Report amounts, never names or identifiers.
        from collections import Counter
        component_counts = Counter(line.line_type for line in canonical.receipt.lines)
        component_amounts = {
            kind: str(sum((line.line_total for line in canonical.receipt.lines
                           if line.line_type == kind and line.line_total is not None), Decimal("0")))
            for kind in sorted(component_counts)
        }
        corrections = correction_field_evidence(active, provider, source_lines=parsed.lines)
        if corrections["correction_values_not_proven"]:
            missing.append("correction_fields_present_origin_unverified")
        settlement = None
        if provider == "ah" and not differences and exclusive_redemption_dependencies is not None:
            settlement = _verified_exclusive_ah_redemption(
                envelope, row, stored_lines, canonical, parsed, original_ah_pdf,
                exclusive_redemption_dependencies,
            )
            if settlement is not None:
                # The exact payment-only contract supplies the otherwise
                # missing product coverage and explains the retained review.
                missing = [reason for reason in missing if reason not in
                           {"incomplete_line_evidence", "canonical_source_review"}]
                if missing:
                    settlement = None
        # A source-equivalent label-only correction cannot change the
        # financial reconciliation. Keep authorship separately unproven,
        # even if every corrected value matches the retained source.
        # All existing source completeness, differences and review gates
        # remain in force; this is never independent original-document proof.
        return {"status":"review_difference" if differences else
                "not_proven" if missing else "conditional_match",
                "differences":differences,"reasons":missing,
                "correction_fields":corrections,
                "current_parser_quality":current_quality,
                "canonical_component_counts":dict(sorted(component_counts.items())),
                "canonical_component_amounts":component_amounts,
                "independent_original_document_proven":False,
                **({"financial_only_settlement": settlement} if settlement is not None else {})}
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,OSError):
        return {"status":"not_proven","reasons":["source_replay_unavailable"]}


def unlinked_physical_evidence(lines):
    """Aggregate observed reasons, not a reconstruction of writer execution."""
    quantity_reasons = {
        "missing_or_boolean_quantity", "invalid_quantity", "proven_weight_party",
        "weight_volume_or_unknown_stock_unit",
        "fractional_count_without_package_evidence", "proven_count_of_packages",
    }
    identity_reasons = {
        "no_household_or_catalog_link", "catalog_link_unconfirmed_or_inactive",
        "catalog_link_unique_household_candidate", "catalog_link_multiple_household_candidates",
        "catalog_link_without_household_candidate",
    }
    counts = Counter()
    for line in lines:
        if not (line.get("in_initial_historical_window")
                and line.get("physical_stock_eligible")
                and not line.get("household_article_id")):
            continue
        provider = line.get("retailer")
        quantity = line.get("quantity_reason")
        identity = line.get("identity_evidence_reason")
        counts[(
            provider if provider in PROVIDERS else "other",
            quantity if quantity in quantity_reasons else "unverified",
            identity if identity in identity_reasons else "unverified",
            line.get("source_file_check") == "source_sha256_verified",
        )] += 1
    return [
        {"provider": provider, "quantity_evidence": quantity,
         "identity_evidence": identity, "source_verified": verified, "count": count}
        for (provider, quantity, identity, verified), count in sorted(counts.items())
    ]


def unproven_stock_evidence(comparisons):
    """One count per comparison, with only fixed diagnostic codes exported."""
    verdicts = {
        "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE", "NOT_PROVEN_BASELINE_EVENT",
        "NOT_PROVEN_BASELINE_MISMATCH", "NOT_PROVEN_DUPLICATE_EVENT_IDS",
        "NOT_PROVEN_EVENT_ORDER", "NOT_PROVEN_INVALID_EVENT_QUANTITY",
        "NOT_PROVEN_INCOMPATIBLE_EVENT_SIGN", "NOT_PROVEN_UNKNOWN_EVENT_TYPE",
        "NOT_PROVEN_INVALID_STOCK_SNAPSHOT",
    }
    blockers = {
        "purchase_date_missing_from_source", "unverified_purchase_date",
        "inactive_receipt_workflow", "missing_original_source_hash",
        "original_source_file_unverified", "historical_parse_status_ineligible",
        "unverified_household_or_catalog_identity",
        "missing_or_boolean_quantity", "invalid_quantity",
        "weight_volume_or_unknown_stock_unit",
        "fractional_count_without_package_evidence",
        "legacy_false_consumable_provenance_unverified",
        "confirmed_synonym_component_requires_package_factor_audit",
        "confirmed_synonym_component_unverified",
        "confirmed_synonym_component_source_unverified",
        "article_auto_consume_overrides_require_separate_verification",
        "classification_or_auto_mode_not_independently_verifiable",
        "outside_initial_stock_reference_window", "current_receipt_not_initial_historical_stock",
    }
    counts = Counter()
    for entry in comparisons:
        verdict = entry.get("current_stock_reconciliation", "")
        if not verdict.startswith("NOT_PROVEN"):
            continue
        reasons = tuple(sorted({
            reason if reason in blockers else "other_unverified_source_evidence"
            for reason in entry.get("baseline_uncertainty_reasons", ())
        }))
        if verdict == "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE" and not reasons:
            reasons = ("other_unverified_source_evidence",)
        counts[(verdict if verdict in verdicts else "NOT_PROVEN_OTHER", reasons)] += 1
    return [
        {"verdict": verdict, "baseline_reasons": list(reasons), "count": count}
        for (verdict, reasons), count in sorted(counts.items())
    ]


def baseline_event_review_summary(comparisons):
    """One anonymous case per unresolved baseline; reason counts may overlap."""
    allowed = {
        "opening_baseline_absent", "no_verified_purchase_calendar",
        "verified_purchase_day_not_before_window", "in_window_purchase_evidence_present",
        "synonym_group_projection_present", "synonym_component_present",
        "in_window_current_or_undated_source_present", "purchase_calendar_unverified",
        "stored_stock_rows_present", "stored_stock_events_present",
        "baseline_record_event_inconsistent", "baseline_event_reference_absent",
        "baseline_event_reference_not_unique_in_ledger",
        "baseline_event_ledger_facts_inconsistent", "other_baseline_event_evidence_missing",
    }
    groups = Counter()
    for entry in comparisons:
        if entry.get("current_stock_reconciliation") != "NOT_PROVEN_BASELINE_EVENT":
            continue
        reasons = tuple(sorted({reason if reason in allowed else "other_baseline_event_evidence_missing"
                                for reason in entry.get("baseline_event_review_reasons", ())}))
        groups[reasons or ("other_baseline_event_evidence_missing",)] += 1
    return [{"reasons": list(reasons), "count": count} for reasons, count in sorted(groups.items())]


def compare_almost_out_projection(comparisons, evaluations, visible_items, *, evaluation_date):
    """Compare the exact production projection with independent forecasts.

    A group with exactly its one representative has conversion factor one
    (the member's package divided by itself). Compare its original independent
    forecast with the same strict criteria as an ordinary article. Multi-member
    groups, hidden/unevaluated articles and different horizons or models remain
    separate, not falsely counted as individual matches.
    No raw article IDs, prices or labels are exported.
    """
    from decimal import Decimal, InvalidOperation
    counts = Counter()
    mismatches = Counter()
    visible = Counter(str(item.get("household_article_id") or "") for item in visible_items)
    grouped_ids = set()
    group_reasons = {}
    singleton_group_ids = set()
    singleton_group_results = Counter()
    group_scope_gaps = Counter()
    actual = {}
    duplicate_ids = set()
    for item, grouped in evaluations:
        aid = str(item.get("household_article_id") or "")
        if grouped:
            members = tuple(str(member or "") for member in (item.get("member_article_ids") or ()))
            scope = item.get("aggregation_scope")
            # Only the canonical one-member automatic product-type projection
            # has unit conversion exactly one and no cross-article threshold
            # aggregation. Do not equate missing, duplicate or foreign IDs.
            if aid and members == (aid,) and scope == "automatic_product_type":
                singleton_group_ids.add(aid)
            else:
                ids = {member for member in members if member} | {aid}
                grouped_ids.update(ids)
                reason = (
                    "invalid_or_missing_group_membership"
                    if not aid or not members or aid not in members or "" in members
                       or len(set(members)) != len(members)
                    else "multiple_members_require_independent_factor_and_calendar_proof"
                    if len(members) > 1
                    else "unverified_single_member_group_scope"
                )
                for member in ids:
                    group_reasons.setdefault(member, set()).add(reason)
                continue
        if aid in actual:
            duplicate_ids.add(aid)
        else:
            actual[aid] = item
    for row in comparisons:
        forecast = row.get("predictive_bijna_op_evidence")
        if not isinstance(forecast, dict):
            continue
        aid = str(row.get("household_article_id") or "")
        item = actual.get(aid)
        if aid in grouped_ids:
            counts["group_projection_requires_separate_proof"] += 1
            for reason in group_reasons.get(aid, ()):
                group_scope_gaps[reason] += 1
            continue
        if aid in duplicate_ids:
            counts["duplicate_individual_projection"] += 1
            continue
        if item is None:
            counts["hidden_or_not_evaluated"] += 1
            continue
        if (forecast.get("forecast_evaluation_date") != evaluation_date
                or item.get("effective_prediction_days") != forecast.get("forecast_horizon_days")):
            counts["different_evaluation_date_or_horizon"] += 1
            continue
        if item.get("data_state") == "inconsistent":
            counts["runtime_data_inconsistent"] += 1
            continue
        if item.get("prediction_available") is not True:
            counts["runtime_forecast_missing"] += 1
            continue
        if item.get("prediction_basis") != "confirmed_historical_replacement_and_untouched_opening_stock":
            counts["different_runtime_forecast_basis"] += 1
            continue
        if item.get("policy_mode") not in {"advisory", "override"}:
            counts["runtime_policy_not_comparable"] += 1
            continue
        try:
            expected_stock = Decimal(str(row["conditional_expected_current_stock"]))
            actual_stock = Decimal(str(item["current_quantity"]))
            threshold = Decimal(str(forecast["forecast_threshold_quantity"]))
            predicted = Decimal(str(forecast["predicted_quantity_at_horizon"]))
            actual_prediction = Decimal(str(item["predicted_quantity_at_horizon"]))
            actual_min = item.get("min_stock")
            actual_threshold = Decimal(0) if actual_min is None else Decimal(str(actual_min))
            if not all(value.is_finite() for value in (expected_stock, actual_stock, threshold,
                                                         predicted, actual_prediction, actual_threshold)):
                raise ValueError("nonfinite quantity")
        except (ValueError, KeyError, TypeError, InvalidOperation):
            counts["runtime_numeric_evidence_unverified"] += 1
            continue
        reasons = []
        if expected_stock != actual_stock:
            reasons.append("current_stock")
        if (threshold != actual_threshold or
                (forecast["forecast_threshold_basis"] == "implicit_zero") != (actual_min is None)):
            reasons.append("minimum_stock")
        if item.get("purchase_event_count") != forecast.get("source_purchase_days"):
            reasons.append("purchase_day_count")
        if str(item.get("last_purchase_at") or "")[:10] != forecast.get("latest_source_purchase_date"):
            reasons.append("last_purchase_day")
        # Independent report displays three decimal places. Compare that
        # precision only; threshold boolean remains an exact comparison.
        if abs(actual_prediction - predicted) > Decimal("0.000501"):
            reasons.append("forecast_quantity")
        expected_trigger = forecast["low_stock_at_horizon"]
        if item.get("prediction_triggered") is not expected_trigger:
            reasons.append("forecast_trigger")
        expected_visible = expected_trigger or (
            item["policy_mode"] == "advisory"
            and forecast["forecast_threshold_basis"] == "configured_minimum"
            and expected_stock <= threshold
        )
        if (item.get("include_in_almost_out") is not expected_visible
                or visible[aid] != int(expected_visible)):
            reasons.append("visible_backend_signal")
        outcome = "conditional_projection_mismatch" if reasons else "conditional_projection_match"
        counts[outcome] += 1
        if aid in singleton_group_ids:
            singleton_group_results[outcome] += 1
        mismatches.update(reasons)
    return {
        "status": "READ_ONLY_BACKEND_PROJECTION_NOT_BROWSER_ACCEPTANCE",
        "source_forecasts_examined": sum(counts.values()),
        "outcome_counts": dict(sorted(counts.items())),
        "mismatch_reason_counts": dict(sorted(mismatches.items())),
        "single_member_group_comparison_counts": dict(sorted(singleton_group_results.items())),
        "remaining_group_scope_reason_counts": dict(sorted(group_scope_gaps.items())),
        "runtime_visible_items": len(visible_items),
        "writes_database": False,
        "limitations": [
            "The same production projection as the endpoint is evaluated in the local read-only transaction.",
            "No browser, authentication, UI rendering or multi-member grouped forecast acceptance is claimed.",
            "Non-comparable and missing runtime outcomes are not matches.",
        ],
    }


def independent_stock_evidence(conn, *, household_id, roots, compare_runtime_projection=False,
                               projection_builder=None):
    """Reuse the independent audit on the exact measured household, without raw data."""
    if compare_runtime_projection and projection_builder is None:
        raise ValueError("Runtime projection requires the authenticated live backend")
    from app.services.receipt_historical_import_policy import read_household_cutover
    from app.maintenance.pr732_independent_stock_audit import audit
    if read_household_cutover(conn, household_id) is None:
        return {"status": "NOT_PROVEN_NO_HISTORICAL_CUTOVER"}
    result = audit(conn, source_roots=roots, household_id=household_id)
    if result["household_id"] != household_id:
        raise ValueError("independent audit household mismatch")
    projection_evidence = {}
    if compare_runtime_projection:
        # The live endpoint supplies its existing builder. Never import
        # app.main from a diagnostic process: import initializes runtime data.
        evaluations = []
        def observe(item, grouped):
            # Keep only values used by the comparison, not receipt/event
            # arrays or private article presentation fields.
            keys = ("household_article_id", "member_article_ids", "aggregation_scope", "effective_prediction_days",
                    "data_state", "prediction_available", "prediction_basis", "policy_mode",
                    "current_quantity", "min_stock", "predicted_quantity_at_horizon",
                    "purchase_event_count", "last_purchase_at", "prediction_triggered",
                    "include_in_almost_out")
            evaluations.append(({key: item.get(key) for key in keys}, grouped))
        visible = projection_builder(conn, household_id, evaluation_observer=observe)
        projection_evidence["almost_out_backend_projection"] = compare_almost_out_projection(
            result["comparisons"], evaluations, visible, evaluation_date=date.today().isoformat(),
        )
    # Explicit allowlist: never include source paths, raw receipt lines or article IDs.
    fields = (
        "status", "all_receipt_line_count", "historical_line_count",
        "outside_initial_window_or_undated_lines", "unresolved_source_files",
        "line_count_unverified_or_excluded", "current_stock_rows_examined",
        "inventory_events_examined", "physical_source_lines_examined",
        "physical_lines_without_household_article", "physical_lines_without_catalogus_link",
        "verified_original_source_files", "conditional_baseline_mismatches",
        "conditional_baselines_unverified", "conditional_cadence_mismatches",
        "conditional_cadence_matches", "stored_cadences_unverified",
        "conditional_current_stock_matches", "conditional_current_stock_mismatches",
        "conditional_no_opening_stock_matches",
        "conditional_event_ledger_matches", "conditional_event_ledger_mismatches",
        "conditional_current_purchase_ledger_matches",
        "current_stock_not_independently_proven", "conditional_minimum_threshold_matches",
        "conditional_minimum_threshold_mismatches", "conditional_source_forecasts_not_ui_verified",
        "unresolved_synonym_members", "limitations",
    )
    return {
        **{key: result[key] for key in fields},
        "unlinked_physical_evidence": unlinked_physical_evidence(result["lines"]),
        "unproven_stock_evidence": unproven_stock_evidence(result["comparisons"]),
        "baseline_event_review_groups": baseline_event_review_summary(result["comparisons"]),
        **projection_evidence,
    }



@contextmanager
def quality_read_connection(engine):
    """Acquire a PostgreSQL snapshot with driver-level transaction options.

    SET TRANSACTION after autobegin is not safe with a pooled runtime
    connection. Apply SQLAlchemy's psycopg isolation and read-only options
    before checkout; do not mutate the shared engine or attempt to repair a
    transaction already in progress. Verify the actual database state before
    any domain read, and roll back even when evaluation fails.
    """
    if engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL required for quality snapshot")
    read_engine = engine.execution_options(
        isolation_level="REPEATABLE READ", postgresql_readonly=True,
    )
    with read_engine.connect() as conn:
        try:
            if (conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() != "on"
                    or conn.exec_driver_sql("SHOW transaction_isolation").scalar_one() != "repeatable read"):
                raise ValueError("Read-only repeatable-read transaction required")
            yield conn
        finally:
            conn.rollback()


def read_live_almost_out_projection(conn, *, household_id, roots, projection_builder):
    """Bounded same-snapshot comparison on the already running backend.

    Caller must authenticate and select its household before opening the
    transaction. Only aggregate comparison evidence leaves this function.
    """
    if (conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() != "on"
            or conn.exec_driver_sql("SHOW transaction_isolation").scalar_one() != "repeatable read"):
        raise ValueError("Read-only repeatable-read transaction required")
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("regular household required")
    counts = _rows(conn, _COUNTS, owner)[0]
    line_count = conn.execute(text("""
        SELECT COUNT(*) FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        WHERE rt.household_id=:owner
    """), {"owner": owner}).scalar_one()
    if (counts["raw_receipts"] > MAX_RECEIPTS or counts["receipts"] > MAX_RECEIPTS
            or line_count > MAX_LINES
            or any(counts[key] > MAX_LINES for key in
                   ("articles", "inventory_positions", "inventory_events", "baselines", "cadences"))):
        raise ValueError("evidence limit exceeded")
    result = independent_stock_evidence(
        conn, household_id=owner, roots=roots, compare_runtime_projection=True,
        projection_builder=projection_builder,
    )
    projection = result.get("almost_out_backend_projection")
    if projection is None:
        return {"status": result["status"], "writes_database": False,
                "database_context": database_context_evidence(conn)}
    return {**projection, "database_context": database_context_evidence(conn)}


def read_practice_members(conn, owner, *, existing_household=False):
    """Use the session membership authority, without reading names or credentials."""
    from app.services.server_session_service import (
        membership_active_condition, membership_id_expression,
        membership_user_join_condition, resolve_session_context_type,
    )
    from app.services.authorization_membership_service import resolve_effective_household_role
    from app.services.store_onboarding_progress_service import (
        read_store_onboarding, personal_ah_sync_proof,
    )
    if resolve_session_context_type(conn, owner) != "regular":
        raise ValueError("regular household required")
    join = membership_user_join_condition(conn)
    active = membership_active_condition(conn)
    membership = membership_id_expression(conn)
    rows = _rows(conn, f"""
        SELECT u.id AS user_id, {membership} AS membership_id, hm.role
        FROM app_users u JOIN household_memberships hm ON {join}
        WHERE hm.household_id=:owner AND {active}
        ORDER BY u.id
    """, owner)
    if len(rows) > (200 if existing_household else 2):
        raise ValueError("membership evidence limit exceeded")
    members = {}
    for row in rows:
        uid = str(row["user_id"] or "")
        mid = str(row["membership_id"] or "")
        key = digest([owner, uid])
        if not uid or not mid or key in members:
            raise ValueError("ambiguous practice membership")
        role = resolve_effective_household_role(
            conn, household_id=owner, membership_id=mid, legacy_role=row["role"],
        )
        state = read_store_onboarding(conn, owner, user_id=uid)
        ah_proof = personal_ah_sync_proof(conn, owner, uid)
        members[key] = {
            "membership_key": digest([owner, mid]), "role": role,
            "onboarding": {k: state.get(k) for k in ("available", "personal", "pending", "selected", "results")},
            "ah_sync_confirmed": (ah_proof or {}).get("status") == "success",
            "ah_initial_history_proof": ah_proof,
        }
    invitations = _rows(conn, """
        SELECT created_by_user_id, accepted_by_user_id
        FROM household_invitations
        WHERE household_id=:owner AND status='accepted'
          AND role_key='household.member' AND accepted_at IS NOT NULL
    """, owner)
    accepted = sorted({(digest([owner, str(row["created_by_user_id"])]),
                        digest([owner, str(row["accepted_by_user_id"])]))
                       for row in invitations if row["created_by_user_id"] and row["accepted_by_user_id"]})
    return members, [list(pair) for pair in accepted]


def _confirmed_ah_practice_result(result, proof):
    # The existing credential-bound service validates the durable proof. The
    # audit must still reject mismatched result and absent/invalid evidence.
    if not isinstance(proof, dict) or proof.get("status") != result:
        return False
    if result == "success":
        return True
    return (result == "partial" and type(proof.get("found")) is int
            and type(proof.get("failed")) is int
            and 0 < proof["failed"] < proof["found"])


def practice_onboarding_evidence(stage, members, personal, accepted, household_scope, previous=None):
    """Assess observable stage requirements; never assert external account ownership."""
    issues = []
    admins = [key for key, value in members.items() if value["role"] == "household.admin"]
    invited = [key for key, value in members.items() if value["role"] == "household.member"]
    two_members = stage in {"M3", "M4"}
    if len(admins) != 1 or len(invited) != int(two_members) or len(members) != (2 if two_members else 1):
        issues.append("unexpected_membership_or_role")
    admin = admins[0] if len(admins) == 1 else None
    if previous is not None:
        prior = previous.get("onboarding_evidence", {})
        prior_members = prior.get("members", {})
        prior_admin = prior.get("admin_key")
        if not admin or admin != prior_admin or (
            prior_members.get(admin, {}).get("membership_key") != members.get(admin, {}).get("membership_key")
        ):
            issues.append("first_admin_identity_changed_or_unproven")
        if stage == "M4" and {
            key: (value["membership_key"], value["role"]) for key, value in members.items()
        } != {
            key: (value["membership_key"], value["role"]) for key, value in prior_members.items()
        }:
            issues.append("membership_changed_since_m3")
    if two_members and (admin is None or len(invited) != 1 or [admin, invited[0]] not in accepted):
        issues.append("invitation_acceptance_not_proven")
    if household_scope:
        issues.append("legacy_household_store_scope_present")
    if set(personal) - set(members):
        issues.append("personal_store_state_without_active_membership")
    required = {} if stage == "M0" else {"ah": "finished"}
    ah_partial_results = []
    if stage in {"M2", "M3", "M4"}:
        required.update(jumbo="finished", lidl="finished")
    for key, member in members.items():
        state = member["onboarding"]
        results = state.get("results") or {}
        selected = state.get("selected") or []
        if state.get("available") is not True or state.get("personal") is not True:
            issues.append("personal_onboarding_missing")
        if stage == "M0":
            if results or state.get("pending") is not True or key in personal or member["ah_sync_confirmed"]:
                issues.append("onboarding_not_at_initial_state")
            continue
        if set(selected) != set(PROVIDERS) or set(results) != set(required):
            issues.append("unexpected_store_selection_or_result")
        if state.get("pending") is not (stage == "M1"):
            issues.append("unexpected_onboarding_completion_state")
        for provider in required:
            value = results.get(provider)
            proof = personal.get(key, {}).get(provider, {})
            if provider == "ah":
                initial = member.get("ah_initial_history_proof")
                confirmed = _confirmed_ah_practice_result(value, initial)
                if not confirmed or not proof:
                    issues.append("personal_ah_sync_not_proven")
                outcome = proof.get("latest_outcome") or {}
                if confirmed and value == "partial":
                    observed = (outcome.get("status") == "partial"
                                and type(outcome.get("receipts_failed")) is int
                                and outcome["receipts_failed"] == initial["failed"]
                                and (outcome.get("scan_counts") or {}).get("receipts_found") == initial["found"])
                    ah_partial_results.append({
                        "member_key": key, "found": initial["found"],
                        "received": initial["found"] - initial["failed"],
                        "rejected": initial["failed"],
                        "matching_latest_outcome_observed": observed,
                        "complete_source_history_proven": False,
                    })
                    if not observed:
                        issues.append("personal_ah_partial_outcome_not_proven")
                elif outcome.get("status") != "completed" or outcome.get("receipts_failed") != 0:
                    issues.append("personal_ah_outcome_not_cleanly_observed")
            else:
                if (value not in {"success", "empty"} or proof.get("available") is not True
                        or proof.get("scan_complete") is not True or proof.get("queue_completed") is not True
                        or proof.get("review_required") != 0 or proof.get("processed") != proof.get("total")
                        or (value == "success" and not proof.get("total"))
                        or (value == "empty" and proof.get("total") != 0)):
                    issues.append("personal_" + provider + "_history_not_proven")
        if stage == "M1" and any(
            proof.get("scan_complete") or proof.get("total") or proof.get("processed")
            or proof.get("review_required")
            for provider, proof in personal.get(key, {}).items() if provider != "ah"
        ):
            issues.append("later_store_history_already_present")
    return {
        "members": members, "admin_key": admin,
        "accepted_invitation_pairs": accepted,
        "issues": sorted(set(issues)), "stage_requirements_observed": not issues,
        "ah_partial_results": ah_partial_results,
        "distinct_external_store_accounts_proven": False,
        "actual_browser_sequence_proven": False,
        "repeat_sync_execution_proven": False,
    }



def read_practice_defaults(conn, owner):
    """Observe actual settings; do not invoke any default-setting writer."""
    from app.services.household_onboarding_service import (
        resolve_household_onboarding_state, ONBOARDING_STATUS_COMPLETED,
        NEW_HOUSEHOLD_REPURCHASE_MODE,
    )
    from app.services.household_product_configuration_service import (
        resolve_household_product_configuration,
    )
    from app.services.receipt_historical_import_policy import read_household_cutover
    state = resolve_household_onboarding_state(conn, owner)
    config = resolve_household_product_configuration(conn, owner)
    settings = {row["setting_key"]: row["setting_value"] for row in _rows(conn, """
        SELECT setting_key, setting_value FROM household_settings
        WHERE household_id=:owner AND setting_key IN (
            'consumable_auto_deduction_mode', 'almost_out_prediction_enabled',
            'almost_out_prediction_days'
        )
    """, owner)}
    cutover = read_household_cutover(conn, owner)
    observed = {
        "household_onboarding_status": state.onboarding_status,
        "primary_use_case": state.primary_use_case,
        "inventory_tracking_level": config.inventory_tracking_level,
        "location_tracking_level": config.location_tracking_level,
        "receipt_processing_enabled": config.receipt_processing_enabled,
        "almost_out_enabled": config.almost_out_enabled,
        "shopping_enabled": config.shopping_enabled,
        "repurchase_mode": settings.get("consumable_auto_deduction_mode"),
        "prediction_enabled": settings.get("almost_out_prediction_enabled"),
        "prediction_days": settings.get("almost_out_prediction_days"),
        "historical_cutover": cutover.isoformat() if cutover else None,
    }
    expected = {
        "household_onboarding_status": ONBOARDING_STATUS_COMPLETED,
        "primary_use_case": "wat_inhuis", "inventory_tracking_level": "quantity",
        "location_tracking_level": "none", "receipt_processing_enabled": True,
        "almost_out_enabled": True, "shopping_enabled": True,
        "repurchase_mode": NEW_HOUSEHOLD_REPURCHASE_MODE,
        "prediction_enabled": "true", "prediction_days": "30",
    }
    differences = sorted(key for key, value in expected.items() if observed[key] != value)
    if cutover is None:
        differences.append("historical_cutover")
    return {"observed": observed, "default_differences": differences,
            "expected_defaults_observed": not differences}


def database_context_evidence(conn):
    """Identify the logical database and schema without granting extra privileges."""
    row = conn.execute(text("""
        SELECT current_database() AS database_name, current_schema() AS schema_name,
               oid AS database_oid
        FROM pg_catalog.pg_database WHERE datname=current_database()
    """)).mappings().one()
    revisions = sorted(str(value) for value in conn.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalars().all())
    if not row["schema_name"] or not revisions:
        raise ValueError("database schema identity unavailable")
    # Database OIDs can repeat across clusters; a matching hash is not volume proof.
    return {"logical_database_key": digest([dict(row), revisions]),
            "alembic_revisions": revisions, "physical_database_identity_proven": False}



def summarize_repair_quality(*, metadata, mixed, purchase_issues, orphan_events,
                             processed_count, independent_stock):
    """Report observed defects, not an acceptance claim for an empty scan."""
    metadata_counts = Counter(row["repair_status"] for row in metadata)
    mixed_counts = Counter(row["repair_status"] for row in mixed)
    issues = Counter(issue for row in purchase_issues for issue in row["issues"])
    unresolved = sum(count for key, count in mixed_counts.items()
                     if key != "common_catalog_proven")
    blockers = {
        "metadata_or_price_review": len(metadata),
        "mixed_identity_allocation_review": unresolved,
        "purchase_chain_issue_rows": len(purchase_issues),
        "orphan_receipt_purchase_events": len(orphan_events),
    }
    independent_mismatch_keys = (
        "conditional_baseline_mismatches", "conditional_cadence_mismatches",
        "conditional_current_stock_mismatches", "conditional_event_ledger_mismatches",
        "conditional_minimum_threshold_mismatches",
    )
    for key in independent_mismatch_keys:
        value = independent_stock.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            blockers[key] = value
    return {
        "status": ("RESTPUNTEN" if any(blockers.values()) else
                   "GEEN_AANKOPEN_GEMETEN" if not processed_count else
                   "GEEN_AFWIJKING_IN_GECONTROLEERDE_SCOPE"),
        "processed_receipt_import_lines_examined": processed_count,
        "metadata_status_counts": dict(metadata_counts),
        "mixed_identity_status_counts": dict(mixed_counts),
        "purchase_chain_issue_counts": dict(issues),
        "blockers": blockers,
        "independent_stock_status": independent_stock.get("status", "NOT_PROVEN"),
        "full_repair_proven": False,
        "writes_database": False,
    }


def _purchase_chain_issues(row):
    """Check exact persisted associations, never a name or date fallback."""
    issues = []
    if not row["receipt_id"] or not row["receipt_line_id"] or not row["source_valid"]:
        issues.append("missing_or_inactive_receipt_source")
    if row["receipt_line_id"] and not row["physical_line"]:
        issues.append("nonphysical_processed_line")
    if not row["event_id"]:
        issues.append("missing_owned_purchase_event")
    else:
        if row["event_type"] != "purchase" or row["event_source"] != "store_import":
            issues.append("wrong_event_type_or_source")
        if (row["event_article"] != row["import_article"] or
                row["event_article"] != row["receipt_article"] or not row["own_article_id"]):
            issues.append("household_identity_disagreement")
        if row["event_reference"] != row["batch_reference"] or row["event_line_id"] != row["line_id"]:
            issues.append("event_provenance_disagreement")
        if row["event_reference_count"] != 1:
            issues.append("event_referenced_by_multiple_import_lines")
        if (str(row["event_sku"] or "") != str(row["receipt_sku"] or "") or
                str(row["import_sku"] or "") != str(row["receipt_sku"] or "")):
            issues.append("retailer_article_code_disagreement")
        if row["event_price"] != row["import_price"]:
            issues.append("event_import_amount_disagreement")
        from app.services.receipt_stock_review_service import checked_stock_quantity
        from decimal import Decimal
        qty = checked_stock_quantity(row["quantity_raw"], row["unit_raw"])
        receipt_qty = checked_stock_quantity(row["receipt_quantity"], row["receipt_unit"])
        if qty <= 0 or qty != receipt_qty or Decimal(str(row["event_quantity"] or 0)) != qty:
            issues.append("purchase_quantity_disagreement")
    if row["source_line_count"] != 1:
        issues.append("receipt_line_not_unique_in_import")
    return issues


def read_integrated_repair_quality(conn, *, household_id, independent_stock):
    """Existing-household diagnosis in the enclosing READ ONLY snapshot."""
    from app.services.canonical_inventory_identity_service import read_receipt_purchase_metadata_repair_candidates
    from app.services.receipt_stock_review_service import read_mixed_receipt_article_repair_candidates
    from app.maintenance.repair_mixed_receipt_article import (
        classify_partial_catalog_sources, read_mixed_allocation_detail, plan_proven_anchor_split,
    )
    owner = str(household_id)
    rows = _rows(conn, """
        SELECT pil.id AS line_id, b.id AS batch_id, b.source_reference AS batch_reference,
               rt.id AS receipt_id, rtl.id AS receipt_line_id,
               (rt.deleted_at IS NULL AND rr.id IS NOT NULL AND rr.deleted_at IS NULL
                AND rr.duplicate_of_raw_receipt_id IS NULL
                AND COALESCE(rtl.is_deleted,FALSE)=FALSE) AS source_valid,
               (rtl.line_role='product' AND CAST(rtl.inventory_eligible AS INTEGER)=1) AS physical_line,
               rtl.matched_article_id AS receipt_article, pil.matched_household_article_id AS import_article,
               ha.id AS own_article_id, e.id AS event_id, e.household_article_id AS event_article,
               e.event_type, e.source AS event_source, e.source_reference AS event_reference,
               e.source_line_id AS event_line_id, e.article_number AS event_sku,
               rtl.external_article_code AS receipt_sku, pil.external_article_code AS import_sku,
               e.price AS event_price, pil.line_price_raw AS import_price,
               e.quantity AS event_quantity, pil.quantity_raw, pil.unit_raw,
               COALESCE(rtl.corrected_quantity,rtl.quantity) AS receipt_quantity,
               COALESCE(rtl.corrected_unit,rtl.unit) AS receipt_unit,
               (SELECT COUNT(*) FROM purchase_import_lines other
                 WHERE other.processed_event_id=e.id) AS event_reference_count,
               (SELECT COUNT(*) FROM purchase_import_lines other
                 JOIN purchase_import_batches ob ON ob.id=other.batch_id
                 WHERE ob.household_id=:owner AND ob.source_type='receipt'
                   AND ob.source_reference=b.source_reference
                   AND other.external_line_ref=pil.external_line_ref) AS source_line_count
        FROM purchase_import_lines pil
        JOIN purchase_import_batches b ON b.id=pil.batch_id
        LEFT JOIN receipt_tables rt ON b.source_reference='receipt:' || rt.id
                                   AND rt.household_id=b.household_id
        LEFT JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=b.household_id
        LEFT JOIN receipt_table_lines rtl ON rtl.receipt_table_id=rt.id
                                         AND pil.external_line_ref='receipt-line:' || rtl.id
        LEFT JOIN inventory_events e ON e.id=pil.processed_event_id AND e.household_id=b.household_id
        LEFT JOIN household_articles ha ON ha.id=e.household_article_id AND ha.household_id=b.household_id
                                        AND COALESCE(ha.status,'active')='active'
        WHERE b.household_id=:owner AND b.source_type='receipt' AND pil.processing_status='processed'
        ORDER BY pil.id LIMIT :limit
    """, owner, limit=MAX_LINES+1)
    if len(rows) > MAX_LINES:
        raise ValueError("purchase repair evidence limit exceeded")
    purchase_issues = []
    for row in rows:
        issues = _purchase_chain_issues(row)
        if issues:
            purchase_issues.append({"line_id": row["line_id"], "event_id": row["event_id"],
                                    "receipt_line_id": row["receipt_line_id"], "issues": issues})
    orphans = [dict(row) for row in _rows(conn, """
        SELECT e.id AS event_id, e.source_reference, e.source_line_id
        FROM inventory_events e
        WHERE e.household_id=:owner AND e.event_type='purchase' AND e.source='store_import'
          AND e.source_reference LIKE 'receipt:%'
          AND NOT EXISTS (
              SELECT 1 FROM purchase_import_lines pil
              JOIN purchase_import_batches b ON b.id=pil.batch_id
              WHERE b.household_id=e.household_id AND b.source_type='receipt'
                AND pil.processing_status='processed' AND pil.processed_event_id=e.id
          )
        ORDER BY e.id LIMIT :limit
    """, owner, limit=MAX_LINES+1)]
    if len(orphans) > MAX_LINES:
        raise ValueError("orphan purchase evidence limit exceeded")
    metadata = read_receipt_purchase_metadata_repair_candidates(conn, household_id=owner)
    mixed = read_mixed_receipt_article_repair_candidates(conn, household_id=owner)
    for item in mixed:
        partial = classify_partial_catalog_sources(item["sources"])
        item["partial_catalog_repair_possible"] = partial is not None
        item["unsupported_catalog_source_count"] = (
            sum(bool(row["persisted_catalog_id"]) for row in partial["unproven"]) if partial else None)
        item["allocation_proven"] = item["repair_status"] == "common_catalog_proven"
        if not item["allocation_proven"]:
            item["allocation_detail"] = read_mixed_allocation_detail(
                conn, household_id=owner, article_id=item["article_id"])
            if partial:
                try:
                    item["split_preview"] = plan_proven_anchor_split(
                        conn, household_id=owner, article_id=item["article_id"])
                except ValueError as exc:
                    item["split_blocker"] = str(exc)
    return {
        **summarize_repair_quality(metadata=metadata, mixed=mixed, purchase_issues=purchase_issues,
                                   orphan_events=orphans, processed_count=len(rows),
                                   independent_stock=independent_stock),
        "metadata_candidates": metadata,
        "mixed_identities": mixed,
        "purchase_chain_issues": purchase_issues,
        "orphan_events": orphans,
        "limitations": [
            "Current stored evidence; no claim that previous repairs were actually applied.",
            "A cleared source Catalogus claim does not prove a mixed household allocation was resolved.",
            "Full historical stock, missing provider receipts and physical database identity require separate proof.",
        ],
    }


def summarize_ah_review_resolution(observations):
    """Separate proven payment-only cases from historical warning snapshots.

    This summary consumes evidence from the same household read transaction;
    never changes parser status or authorizes approval, import or inventory.
    """
    counts = Counter()
    for entry in observations:
        if entry.get("provider") != "ah":
            continue
        source = entry.get("financial_source_reconciliation") or {}
        current = source.get("current_parser_quality") or {}
        original = entry.get("original_import_quality") or {}
        settlement = source.get("financial_only_settlement") or {}
        if entry.get("stored_parser_status") == "review_needed":
            if (source.get("status") == "conditional_match"
                    and settlement.get("kind") == "exclusive_ah_stamp_redemption"
                    and settlement.get("review_status_retained") is True
                    and settlement.get("original_payment_block_verified") is True
                    and settlement.get("downstream_transactions_absent") is True):
                counts["verified_financial_only_review_retained"] += 1
            else:
                counts["other_stored_review_requires_assessment"] += 1
        elif (entry.get("stored_parser_status") in {"parsed", "approved"}
              and original.get("financial_check") == "not_proven"):
            if (source.get("status") == "conditional_match"
                    and current.get("parser_status") == "approved"
                    and current.get("financial_check") == "canonical_ah_reconciled"):
                counts["historical_warning_current_replay_reconciled"] += 1
            else:
                counts["historical_warning_current_replay_unresolved"] += 1
    return {"counts": dict(sorted(counts.items())), "writes_receipts": False,
            "writes_inventory": False,
            "limitations": ["Original import quality and PDF comparison remain unchanged.",
                            "Financial-only proof is not authorization to approve or create purchase or loyalty transactions."]}


_UNLINKED_SCOPE_FIELDS = (
    "purchase_scope", "workflow", "parser", "explicit_approval",
    "explicit_review", "source_comparison", "link", "inventory_event",
)


def unlinked_stored_product_scope(row, receipt_lines, source, purchase_scope):
    """Explain scope of the existing provider counter, not historical eligibility.

    Count the same stored, non-deleted, inventory-eligible product lines.
    An unapproved current receipt is not evidence of a failed historical write.
    An absent or foreign-reference anchor is never silently treated as a match.
    """
    counts = Counter()
    for line in receipt_lines:
        if (line["is_deleted"] or line["line_role"] != "product"
                or not line["inventory_eligible"] or line["own_article_id"]):
            continue
        counts[(
            purchase_scope if purchase_scope in {"historical", "current", "legacy", "review_required"} else "unverified",
            row["workflow_state"] if row["workflow_state"] in {"active", "archived"} else "other",
            row["parse_status"] if row["parse_status"] in {"approved", "parsed", "review_needed", "failed"} else "other",
            row["approved_at"] is not None, row["reviewed_at"] is not None,
            source.get("status") if source.get("status") in {"conditional_match", "review_difference"} else "not_proven",
            "unresolved_reference" if line["matched_article_id"] else "no_reference",
            bool(line["event_count"]),
        )] += 1
    return counts


def summarize_unlinked_stored_products(scopes, provider_counts):
    """Fail closed if the breakdown no longer covers the original counter."""
    report = {}
    for provider, counts in scopes.items():
        total = sum(counts.values())
        if total != provider_counts[provider].get("unlinked_physical_lines", 0):
            raise ValueError("unlinked stored product scope count mismatch")
        report[provider] = {
            "total": total,
            "groups": [{**dict(zip(_UNLINKED_SCOPE_FIELDS, key)), "count": count}
                       for key, count in sorted(counts.items())],
        }
    return {"providers": report, "writes_database": False,
            "limitations": ["Stored product scope, not the independent historical source population.",
                            "Source comparison is conditional; no approval, inventory or writer execution inferred."]}


def summarize_current_financial_evidence(observations):
    """Keep retained original warnings separate from current conditional evidence."""
    counts = {provider: Counter() for provider in PROVIDERS}
    for entry in observations:
        provider = entry.get("provider")
        if provider not in counts:
            continue
        source = entry.get("financial_source_reconciliation") or {}
        current = source.get("current_parser_quality") or {}
        original = entry.get("original_import_quality") or {}
        stored = entry.get("stored_parser_status")
        if stored == "review_needed":
            if provider == "ah" and verified_financial_action(source) is not None:
                outcome = "verified_financial_only_review_retained"
            elif source.get("status") == "conditional_match" and current.get("parser_status") == "approved":
                outcome = "stored_review_current_replay_approved_requires_assessment"
            else:
                outcome = "stored_review_requires_assessment"
        elif (stored in {"parsed", "approved"} and source.get("status") == "conditional_match"
              and current.get("parser_status") == "approved"
              and current.get("financial_check") == ("canonical_ah_reconciled" if provider == "ah"
                                                     else "conditional_arithmetic_match")):
            outcome = ("original_warning_current_replay_reconciled"
                       if original.get("financial_check") == "not_proven"
                       else "current_replay_reconciled")
        else:
            outcome = "current_financial_evidence_unproven"
        counts[provider][outcome] += 1
    return {"providers": {provider: dict(sorted(values.items())) for provider, values in counts.items()},
            "writes_database": False,
            "limitations": ["Current replay is conditional evidence; original import quality remains unchanged.",
                            "No parser status or receipt approval is authorized by this summary."]}


def identity_workqueue_route_evidence(details, overview_rows):
    """Observe actual ED2 rows for only the already reported local tuples.

    Follow the ED2 presentation tuple (chain, exact displayed text, original
    number), not the separate normalized central matching key.
    Never export platform source IDs, product IDs, other household names,
    barcodes or the platform-wide list. Route evidence is not a match decision.
    """
    from app.services.catalog_retailer_identity_keys import canonical_catalog_retailer
    from app.services.external_article_product_link_service import normalize_external_link_receipt_text

    def key(store, label, number):
        # ED2 intentionally presents literal source variants separately,
        # even if they share the normalized central lookup key.
        return (canonical_catalog_retailer(store), str(label or ""), str(number or ""))

    def normalized_key(identity):
        store, label, number = identity
        return (store, normalize_external_link_receipt_text(label), number)

    wanted = {key(group["retailer"], variant["receipt_label"], group["retailer_article_number"])
              for group in details for variant in group.get("variants", ())}
    wanted_normalized = {normalized_key(identity) for identity in wanted}
    normalized_visible = set()
    rows_by_key = {}
    for item in overview_rows:
        identity = key(item.get("retailer_code"), item.get("receipt_line_text"),
                       item.get("receipt_article_number"))
        if identity in wanted:
            rows_by_key.setdefault(identity, []).append(item)
        normalized = normalized_key(identity)
        if normalized in wanted_normalized:
            normalized_visible.add(normalized)
    counts = Counter()
    groups = []
    for group in details:
        variants = []
        for variant in group.get("variants", ()):
            identity = key(group["retailer"], variant["receipt_label"],
                           group["retailer_article_number"])
            rows = rows_by_key.get(identity, ())
            if not rows:
                # A merely normalized equivalent is not proof of the requested
                # row or its route. Do not select or merge another variant.
                route = ("normalized_only_projection" if normalized_key(identity) in normalized_visible
                         else "not_visible")
            elif len(rows) != 1:
                route = "ambiguous_source_projection"
            else:
                item = rows[0]
                status = item.get("identity_status")
                explicit = item.get("identity_catalog_product_id")
                central = item.get("catalog_product_id")
                pending = item.get("link_status") == "classification_pending" or item.get("pending_global_product_id")
                conflict = ((explicit and central and explicit != central)
                            or (item.get("manual_barcode") and item.get("article_code")
                                and item["manual_barcode"] != item["article_code"]))
                if pending or conflict or status in {"review", "saved_only"}:
                    route = "identification_review"
                elif status == "catalog_linked" and (explicit or central):
                    route = "catalog_link_visible"
                elif status == "not_identified":
                    route = ("manual_matching" if item.get("automatic_match_review_reason")
                             and not any(item.get(field) for field in ("article_code", "manual_barcode",
                                          "identity_catalog_product_id", "catalog_product_id"))
                             else "identification")
                else:
                    route = "unverified_projection"
            counts[route] += 1
            variants.append({**variant, "observed_articlebeheer_route": route})
        groups.append({**group, "variants": variants})
    return {"groups": groups, "route_counts": dict(sorted(counts.items())),
            "writes_database": False, "matching_authorized": False,
            "limitations": ["Observed platform read projection, not browser or human confirmation.",
                            "A normalized-only match is not exact presentation-route evidence.",
                            "No Catalogus or household link has been changed."]}


def snapshot(conn, *, household_id, stage, roots, previous=None,
             include_identity_review_details=False, compare_runtime_projection=False):
    from app.maintenance.ah_duplicate_audit import _identity_evidence
    from app.maintenance.ah_pdf_comparison import _read_bounded
    from app.services.ah_import_outcomes import read_ah_outcome
    from app.services.personal_retailer_history_service import read_personal_history_progress
    from app.services.store_onboarding_progress_service import read_store_onboarding
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("regular household required")
    if not _rows(conn, "SELECT id FROM household_registry WHERE id=:owner", owner):
        raise ValueError("unknown household")
    database_context = database_context_evidence(conn)
    if previous is not None and previous.get("database_context") != database_context:
        raise ValueError("different logical database or schema")
    existing_household = stage == "A"
    observed = stage_result(stage, {}, previous) if existing_household else None
    members, accepted = (read_practice_members(conn, owner, existing_household=True)
                         if existing_household else read_practice_members(conn, owner))
    defaults = read_practice_defaults(conn, owner)
    counts = {k:int(v) for k,v in _rows(conn, _COUNTS, owner)[0].items()}
    rows = _rows(conn, _RECEIPTS, owner, limit=MAX_RECEIPTS+1)
    lines = _rows(conn, _LINES, owner, limit=MAX_LINES+1)
    if len(rows)>MAX_RECEIPTS or len(lines)>MAX_LINES:
        raise ValueError("evidence limit exceeded")
    by_receipt = {}
    for line in lines:
        by_receipt.setdefault(str(line["receipt_id"]), []).append(dict(line))
    observations = []
    identities = Counter()
    fingerprints = []
    provider_counts = {p:Counter() for p in (*PROVIDERS,"other")}
    # Count review transitions and current reasons separately from the original
    # persisted import observations. Every stored review receipt stays in scope,
    # even when source replay or its original quality cannot be read.
    review_quality = {p: {"statuses": Counter(), "issues": Counter()} for p in PROVIDERS}
    verified_financial_only_review_receipts = set()
    unlinked_scopes = {provider: Counter() for provider in provider_counts}
    from app.services.receipt_historical_import_policy import classify_purchase_date, read_household_cutover
    financial_cutover = read_household_cutover(conn, owner)
    for row in rows:
        provider = row["provider"] if row["provider"] in PROVIDERS else "other"
        bucket = provider_counts[provider]
        bucket["active_sources"] += 1
        rid = str(row["receipt_id"] or "")
        receipt_lines = by_receipt.get(rid, [])
        issues = []
        if not rid:
            issues.append("missing_receipt_table")
        else:
            bucket["receipt_tables"] += 1
            if row["parse_status"] not in {"parsed","approved"}:
                issues.append("parser_review_or_failure")
            if row["purchase_at"] is None or row["purchase_at_source"] == "import_default":
                issues.append("purchase_date_unverified")
            if row["total_amount"] is None:
                issues.append("total_missing")
            if row["line_count"] != len(receipt_lines):
                issues.append("stored_line_count_difference")
            active = [line for line in receipt_lines if not line["is_deleted"]]
            bucket["active_lines"] += len(active)
            # Observations, not a second financial or article authority.
            # A positive Lidl summary can duplicate already-net line metadata.
            # Negative separate financial rows are not necessarily discounts.
            from decimal import Decimal
            header_discount = Decimal(str(row["discount_total"] or 0))
            item_discounts = [Decimal(str(line["discount_amount"] or 0))
                              for line in active if line["line_role"] == "product"]
            has_item_discount = any(item_discounts)
            bucket["receipts_with_header_discount"] += int(bool(header_discount))
            bucket["receipts_with_item_discount"] += int(has_item_discount)
            bucket["receipts_with_header_without_item_discount"] += int(bool(header_discount) and not has_item_discount)
            bucket["product_lines_with_item_discount"] += sum(bool(value) for value in item_discounts)
            bucket["negative_separate_financial_lines"] += sum(
                line["line_role"] == "financial" and Decimal(str(line["line_total"] or 0)) < 0
                for line in active)
            for line in active:
                if line["line_role"] == "product" and line["inventory_eligible"]:
                    bucket["physical_lines"] += 1
                    if not line["own_article_id"]:
                        bucket["unlinked_physical_lines"] += 1
                    # A receipt reference and a household Catalogus anchor
                    # are distinct from a task in the central workqueue.
                    if line["matched_global_product_id"]:
                        bucket["physical_lines_with_catalog_reference"] += 1
                        if line["own_article_id"] and str(line["own_catalog_product_id"] or "") != str(line["matched_global_product_id"]):
                            bucket["catalog_reference_household_disagreement"] += 1
                    else:
                        bucket["physical_lines_without_catalog_reference"] += 1
                        if not line["own_article_id"]:
                            bucket["catalog_missing_without_household_article"] += 1
                        elif line["own_catalog_product_id"]:
                            bucket["catalog_missing_line_projection_only"] += 1
                        else:
                            bucket["catalog_missing_at_household_article"] += 1
                    if str(line["external_article_code"] or "").strip():
                        bucket["physical_lines_with_retailer_number"] += 1
                    if str(line["barcode"] or "").strip():
                        bucket["physical_lines_with_source_barcode"] += 1
                if line["matched_article_id"] and not line["own_article_id"]:
                    issues.append("article_outside_household_or_missing")
                if line["line_role"] in {"financial","loyalty"} and line["event_count"]:
                    issues.append("nonphysical_line_has_inventory_event")
                if line["line_role"] in {"product","financial","loyalty"} and line["line_total"] is None:
                    issues.append("line_amount_missing")
                if line["line_role"] in {None,"unknown"}:
                    issues.append("uncertain_line_role")
        source_comparison = {"status":"not_proven"}
        pdf_state = None
        try:
            if provider == "ah":
                external_id, _, pdf_state, _ = _identity_evidence(row, roots)
                identities[(provider,external_id)] += 1
                bucket["pdf_"+pdf_state] += 1
                if pdf_state != "verified_sha256":
                    issues.append("original_pdf_digest_not_proven")
            else:
                path = Path(str(row["storage_path"] or ""))
                root = next(r for r in roots if path.resolve().is_relative_to(r.resolve()))
                data = _read_bounded(path, root)
                if hashlib.sha256(data).hexdigest() != str(row["sha256_hash"]):
                    raise ValueError("source hash")
                if provider in PROVIDERS:
                    envelope = json.loads(data)
                    external_id = envelope.get("external_receipt_id")
                    if envelope.get("provider") != provider or not isinstance(external_id,str) or not external_id.strip():
                        raise ValueError("source identity")
                    identities[(provider,external_id)] += 1
            bucket["source_verified"] += 1
            if provider in PROVIDERS and rid:
                path = Path(str(row["storage_path"] or ""))
                root = next(r for r in roots if path.resolve().is_relative_to(r.resolve()))
                raw = _read_bounded(path,root)
                pdf = None
                if provider == "ah" and pdf_state == "verified_sha256":
                    from app.integrations.retailer_receipts.source_document_evidence import observe_original_pdf
                    state, observed = observe_original_pdf(path, root, json.loads(raw)["receipt"], str(row["sha256_hash"]))
                    if state == "verified_sha256":
                        pdf = observed
                if provider == "ah" and pdf is not None:
                    from app.services.receipt_discount_aliases import read_discount_aliases
                    aliases = read_discount_aliases(conn, household_id=owner, provider="ah",
                                                    exclude_receipt_id=rid)
                else:
                    aliases = None
                dependencies = None
                if provider == "ah" and pdf is not None:
                    payload = json.loads(raw)["receipt"]
                    if (payload.get("_ah_pdf_fallback_source") == "authenticated_original_pdf_v1"
                            and payload.get("products") == [] and len(receipt_lines) == 2):
                        dependencies = _exclusive_redemption_dependencies(conn, owner, rid)
                source_comparison = compare_source(raw,row,receipt_lines,provider,original_ah_pdf=pdf,
                                                   discount_aliases=aliases,
                                                   exclusive_redemption_dependencies=dependencies)
                bucket["source_comparison_"+source_comparison["status"]] += 1
                if source_comparison.get("financial_only_settlement"):
                    bucket["source_comparison_verified_financial_only"] += 1
                    if row["parse_status"] == "review_needed":
                        verified_financial_only_review_receipts.add(rid)
                if source_comparison["status"] != "conditional_match":
                    issues.append("source_comparison_requires_review")
        except (ValueError,TypeError,KeyError,OSError,StopIteration,AttributeError):
            issues.append("source_unverified")
        if provider in PROVIDERS and row["parse_status"] == "review_needed":
            replay = source_comparison.get("current_parser_quality")
            if replay is None:
                review_quality[provider]["statuses"]["source_unverified"] += 1
                review_quality[provider]["issues"].update(source_comparison.get("reasons") or ["source_unverified"])
            else:
                review_quality[provider]["statuses"][replay["parser_status"]] += 1
                review_quality[provider]["issues"].update(set(replay["issues"]))
        original_quality = None
        if provider in PROVIDERS:
            if row["retailer_import_quality_json"] is None:
                issues.append("original_import_quality_not_recorded")
            else:
                original_quality = json.loads(row["retailer_import_quality_json"])
                if (not isinstance(original_quality,dict) or original_quality.get("schema")!=1
                        or original_quality.get("provider")!=provider):
                    raise ValueError("invalid original import evidence")
                bucket["original_quality_recorded"] += 1
                bucket["financial_"+original_quality["financial_check"]] += 1
                issues.extend(original_quality["issues"])
        if existing_household and bucket.get("unlinked_physical_lines", 0):
            unlinked_scopes[provider].update(unlinked_stored_product_scope(
                row, receipt_lines, source_comparison, classify_purchase_date(
                    row["purchase_at"], purchase_at_source=row["purchase_at_source"],
                    first_current_purchase_date=financial_cutover,
                ),
            ))
        if issues:
            bucket["receipts_with_observations"] += 1
        fingerprint = digest([str(row["raw_id"]),rid,str(row["sha256_hash"]),
                              str(row["total_amount"]),str(row["discount_total"]),
                              row["parse_status"],row["workflow_state"],receipt_lines])
        fingerprints.append(fingerprint)
        observations.append({"receipt_key":digest([owner,rid,str(row["raw_id"])]),
                             "provider":provider,"issues":sorted(set(issues)),
                             "stored_parser_status":row["parse_status"],
                             **({"original_pdf_integrity": pdf_state or "source_unverified"}
                                if provider == "ah" else {}),
                             "original_import_quality":original_quality,
                             "financial_source_reconciliation":source_comparison,
                             **({"financial_receipt_scope": classify_purchase_date(
                                 row["purchase_at"], purchase_at_source=row["purchase_at_source"],
                                 first_current_purchase_date=financial_cutover,
                             )} if source_comparison.get("financial_only_settlement") else {})})
    for (provider,_), count in identities.items():
        if count>1:
            provider_counts[provider]["extra_external_identity_records"] += count-1
    personal = {}
    for row in _rows(conn, _PERSONAL_AH, owner):
        uid = str(row["user_id"])
        personal.setdefault(digest([owner,uid]),{})["ah"] = {
            "known_receipts":len(_array(row["known_receipt_ids_json"] or "[]")),
            "last_sync_at":str(row["last_sync_at"] or ""),
            "latest_outcome":read_ah_outcome(conn,owner,uid),
            "onboarding":read_store_onboarding(conn,owner,user_id=uid)}
    for row in _rows(conn, _PERSONAL_RUNS, owner):
        uid, provider = str(row["user_id"]),row["provider"]
        if provider not in {"jumbo","lidl"}:
            raise ValueError("unknown personal provider")
        result = read_personal_history_progress(conn,owner,uid,provider)
        personal.setdefault(digest([owner,uid]),{})[provider] = {
            k:result[k] for k in ("available","scan_complete","total","processed","review_required","queue_completed")}
        personal[digest([owner,uid])][provider]["run_fingerprint"] = digest(str(row["run_id"]))
    # Legacy administrator scope remains distinct from each personal account.
    household_scope = {}
    for row in _rows(conn, """SELECT known_receipt_ids_json,last_sync_at
        FROM retailer_account_credentials WHERE household_id=:owner AND provider='ah'""",owner):
        household_scope["ah"] = {"known_receipts":len(_array(row["known_receipt_ids_json"] or "[]")),
            "last_sync_at":str(row["last_sync_at"] or ""),"latest_outcome":read_ah_outcome(conn,owner),
            "onboarding":read_store_onboarding(conn,owner)}
    for row in _rows(conn, """SELECT run_id,scan_complete,queue_ids
        FROM household_jumbo_import_runs WHERE household_id=:owner""",owner):
        from app.services.jumbo_history_import_service import _queue_completed
        ids = row["queue_ids"]
        if not isinstance(ids,list) or len(set(ids))!=len(ids):
            raise ValueError("invalid household Jumbo queue")
        household_scope["jumbo"] = {"scan_complete":bool(row["scan_complete"]),
            "total":len(ids),"queue_completed":bool(row["scan_complete"] and _queue_completed(conn,owner,ids)),
            "run_fingerprint":digest(str(row["run_id"]))}
    for row in _rows(conn, """SELECT setting_value FROM household_settings
        WHERE household_id=:owner AND setting_key='lidl_browser_import_run_v1'""",owner):
        from app.services.lidl_browser_import_service import _queue_completed
        state=json.loads(row["setting_value"])
        ids=state["queue_ids"]
        if not isinstance(ids,list) or len(set(ids))!=len(ids):
            raise ValueError("invalid household Lidl queue")
        household_scope["lidl"]={"scan_complete":state["scan_complete"] is True,
            "total":len(ids),"queue_completed":bool(state["scan_complete"] and _queue_completed(conn,owner,ids)),
            "run_fingerprint":digest(str(state["run_id"]))}
    # No names, receipt payloads, tokens or source paths in report.
    stock = {}
    for table in ("inventory","inventory_events","household_articles",
                  "household_historical_auto_stock_baselines","household_historical_purchase_cadences",
                  "loyalty_stamp_transactions"):
        stock_rows = _rows(
            conn,f"SELECT * FROM {table} WHERE household_id=:owner LIMIT :limit",owner,limit=MAX_LINES+1)
        if len(stock_rows)>MAX_LINES:
            raise ValueError("stock evidence limit")
        stock[table] = sorted(digest(dict(row)) for row in stock_rows)
        if existing_household and table == "household_articles":
            article_field_fingerprints = household_article_field_fingerprints(stock_rows)
    onboarding_evidence = ({
        "members": members, "accepted_invitation_pairs": accepted,
        "stage_requirements_observed": False,
        "issues": ["existing_household_diagnosis_not_clean_practice"],
        "distinct_external_store_accounts_proven": False,
        "actual_browser_sequence_proven": False,
        "repeat_sync_execution_proven": False,
    } if existing_household else practice_onboarding_evidence(
        stage, members, personal, accepted, household_scope, previous,
    ))
    if stage == "M0" and not defaults["expected_defaults_observed"]:
        onboarding_evidence["issues"].append("initial_household_defaults_not_observed")
        onboarding_evidence["stage_requirements_observed"] = False
    observed = stage_result(stage, counts, previous)
    if stage == "M0" and not onboarding_evidence["stage_requirements_observed"]:
        observed = "not_clean"
    report = {"schema":2,"household_id":owner,"stage":stage,"counts":counts,
              "database_context":database_context,"onboarding_evidence":onboarding_evidence,
              "household_defaults":defaults,
              "stage_result":observed,
              "providers":{k:dict(v) for k,v in provider_counts.items()},
              "current_review_quality": {p: {"statuses": dict(v["statuses"]), "issues": dict(v["issues"])}
                                         for p, v in review_quality.items()},
              "queue":[dict(row) for row in _rows(conn,_QUEUE,owner)],
              "personal":personal,"household_scope":household_scope,"observations":observations,
              "receipt_fingerprints":sorted(fingerprints),"stock_fingerprint":digest(stock),
              "complete_provider_history_proven":False,"financial_source_reconciliation_proven":False,
              "writes_database":False,"writes_source_files":False}
    report["independent_stock"] = independent_stock_evidence(
        conn, household_id=owner, roots=roots,
        **({"compare_runtime_projection": True} if compare_runtime_projection else {}),
    )
    if existing_household:
        report["stock_component_fingerprints"] = stock_component_fingerprints(stock)
        report["household_article_field_fingerprints"] = article_field_fingerprints
        report["unlinked_stored_product_scope"] = summarize_unlinked_stored_products(unlinked_scopes, provider_counts)
        report["current_financial_evidence"] = summarize_current_financial_evidence(observations)
        from app.services.household_consumable_review import read_consumable_quality_evidence
        report["consumable_classification_evidence"] = read_consumable_quality_evidence(
            conn, household_id=owner,
        )
        report["integrated_repair_quality"] = read_integrated_repair_quality(
            conn, household_id=owner, independent_stock=report["independent_stock"],
        )
        from app.maintenance.ah_pdf_comparison import audit as audit_ah_pdf, parse_original_pdf
        from app.services.historical_household_stock_source import load_automatic_historical_stock
        report["ah_review_pdf_evidence"] = audit_ah_pdf(
            conn, household_id=owner, roots=roots, parse_pdf=parse_original_pdf, review_only=True,
            verified_financial_only_receipts=verified_financial_only_review_receipts,
        )
        report["ah_review_resolution"] = summarize_ah_review_resolution(observations)
        report["financial_action_scope"] = summarize_financial_action_scope(observations)
        # Existing canonical diagnostic projection only; not independent stock proof.
        projection = load_automatic_historical_stock(
            conn, household_id=owner, include_identity_proof=True,
            **({"include_review_details": True} if include_identity_review_details else {}),
        )
        report["historical_identity_review"] = projection.get("repair_evidence", {})
        if include_identity_review_details:
            details = report["historical_identity_review"].get("sku_description_conflict_review_details", [])
            # Complete existing ED2 projection is necessary: do not infer
            # a unique anchor from a filtered subset of platform sources.
            if details:
                from app.services.external_unlinked_articles_service import list_all_external_articles
                overview_rows = list_all_external_articles(conn=conn)["items"]
            else:
                overview_rows = []
            report["identity_workqueue_route_evidence"] = identity_workqueue_route_evidence(details, overview_rows)
        report["historical_identity_review_limitations"] = [
            "Current stored identity observations, not proof of variant equivalence.",
            "Rejected AH originals may never have been stored; latest personal outcomes remain separate.",
        ]
    if previous is not None:
        report["comparison"] = compare(previous,report)
    report["snapshot_sha256"] = digest(report)
    return report


class M1NotObserved(ValueError):
    """The AH-only evidence window was not observed; never label a later snapshot M1."""


def m1_window(conn, owner):
    from app.services.store_onboarding_progress_service import (
        read_store_onboarding, personal_ah_sync_proof,
    )
    # A browser may already have opened Jumbo; only actual later receipt data
    # or queues close the AH-only evidence window, not a browser transition.
    other_data = conn.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM raw_receipts rr
            LEFT JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rr.household_id
            WHERE rr.household_id=:owner AND COALESCE(rs.source_path,'') <> 'ah'
        ) OR EXISTS (
            SELECT 1 FROM retailer_import_queue
            WHERE household_id=:owner AND provider <> 'ah'
        )
    """), {"owner": owner}).scalar_one()
    if other_data:
        raise M1NotObserved("Non-AH receipt data already present")
    accounts = _rows(conn, _PERSONAL_AH, owner)
    if len(accounts) > 1:
        raise M1NotObserved("More than one personal AH account present")
    if not accounts:
        return False
    uid = str(accounts[0]["user_id"])
    state = read_store_onboarding(conn, owner, user_id=uid)
    return (
        state.get("personal") is True
        and _confirmed_ah_practice_result(
            state.get("results", {}).get("ah"), personal_ah_sync_proof(conn, owner, uid)
        )
    )


def watch_m1(engine, *, previous, roots, timeout=1800):
    """Read-only operator observation, started after M0; no onboarding hold."""
    import time
    if (not previous or previous.get("stage") != "M0"
            or previous.get("stage_result") != "clean_observed"
            or previous.get("snapshot_sha256") != digest({
                k: v for k, v in previous.items() if k != "snapshot_sha256"})):
        raise ValueError("Verified clean M0 required")
    owner = previous["household_id"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if m1_window(conn, owner):
                # Window check and report use the SAME database snapshot.
                report = snapshot(conn, household_id=owner, stage="M1", roots=roots, previous=previous)
                conn.rollback()
                return report
            conn.rollback()
        time.sleep(1)
    raise M1NotObserved("Timed out before confirmed AH-only observation")


def main():
    import os
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    parser = argparse.ArgumentParser(description="Inhuis schoon huishouden: kwaliteitsmeting")
    parser.add_argument("--list-households",action="store_true")
    parser.add_argument("--household-id")
    parser.add_argument("--stage",choices=(*STAGES, "A"))
    parser.add_argument("--previous-stdin",action="store_true")
    parser.add_argument("--household-name")
    parser.add_argument("--watch-m1", action="store_true")
    parser.add_argument("--identity-review-details", action="store_true",
                        help="Exact unresolved source labels and SKU for local stage A review only")
    parser.add_argument("--almost-out-projection", action="store_true",
                        help="Compare source forecasts to the read-only backend projection in stage A")
    args = parser.parse_args()
    try:
        if args.almost_out_projection:
            # The former CLI import of app.main ran application initialization.
            # Fail closed and direct the operator to the authenticated live route.
            print(json.dumps({"status": "BLOCKED_LIVE_BACKEND_REQUIRED",
                              "writes_database": False}))
            raise SystemExit(2)
        if (args.identity_review_details or args.almost_out_projection) and (
                args.stage != "A" or args.list_households or args.watch_m1 or args.previous_stdin):
            raise ValueError("Extended diagnostics require explicit local stage A")
        if DATASTORE_KIND!="postgresql" or get_runtime_datastore_info().get("policy")!="postgresql-only":
            raise ValueError("PostgreSQL required")
        if args.watch_m1:
            if (args.stage != "M1" or not args.previous_stdin or args.list_households
                    or args.household_id or args.household_name):
                raise ValueError("M1 watch requires only stage M1 and previous M0")
            import sys
            roots = (Path("/app/data"), Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT", "/app/data/retailer-receipts/raw")))
            report = watch_m1(engine, previous=json.load(sys.stdin), roots=roots)
            print(json.dumps(report, ensure_ascii=True, default=str, indent=2))
            return
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if args.list_households:
                report={"households":[dict(row) for row in conn.execute(text(
                    "SELECT id,naam FROM household_registry WHERE id<>'0' ORDER BY naam,id"
                )).mappings().all()]}
            else:
                import sys
                previous=json.load(sys.stdin) if args.previous_stdin else None
                roots=(Path("/app/data"),Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT","/app/data/retailer-receipts/raw")))
                owner=args.household_id
                if args.household_name is not None:
                    if owner or previous is not None:
                        raise ValueError("ambiguous household selection")
                    choices=conn.execute(text("SELECT id FROM household_registry WHERE naam=:name AND id<>\'0\'"),{"name":args.household_name}).scalars().all()
                    if len(choices)!=1:
                        raise ValueError("household name not unique")
                    owner=str(choices[0])
                if previous is not None:
                    if owner and owner!=previous["household_id"]:
                        raise ValueError("household mismatch")
                    owner=previous["household_id"]
                if args.stage == "M1":
                    if previous is None or not m1_window(conn, owner):
                        raise M1NotObserved("Confirmed AH-only observation unavailable")
                report=snapshot(conn,household_id=owner,stage=args.stage,roots=roots,previous=previous,
                                include_identity_review_details=args.identity_review_details,
                                compare_runtime_projection=args.almost_out_projection)
            conn.rollback()
        print(json.dumps(report,ensure_ascii=True,default=str,indent=2))
        if report.get("stage_result")=="not_clean":
            raise SystemExit(3)
    except M1NotObserved as exc:
        print(json.dumps({"status":"M1_NOT_OBSERVED","reason":str(exc),"writes_database":False}))
        raise SystemExit(4) from None
    except Exception as exc:
        print(json.dumps({"status":"BLOCKED","error_type":type(exc).__name__,"writes_database":False}))
        raise SystemExit(2) from None


if __name__=="__main__":
    main()

"""Read-only AH duplicate evidence: group only by verified external receipt ID.

No automatic survivor, repairs, receipt/stock writes or filename-only matching.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import sys

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from app.maintenance.ah_pdf_comparison import _read_bounded

MAX_SOURCES = 5000

_AH_SOURCES = """
SELECT rr.id AS raw_id, rr.storage_path, rr.sha256_hash, rr.original_filename,
       rr.deleted_at AS raw_deleted_at, rr.duplicate_of_raw_receipt_id,
       rt.id AS receipt_id, rt.parse_status, rt.workflow_state,
       rt.deleted_at AS receipt_deleted_at, rt.approved_at, rt.purchase_at,
       rt.total_amount, rt.discount_total,
       (SELECT COUNT(*) FROM receipt_table_lines rtl
        WHERE rtl.receipt_table_id=rt.id AND COALESCE(rtl.is_deleted,FALSE)=FALSE
          AND (COALESCE(rtl.is_validated,FALSE)=TRUE
               OR rtl.corrected_raw_label IS NOT NULL
               OR rtl.corrected_quantity IS NOT NULL
               OR rtl.corrected_unit IS NOT NULL
               OR rtl.corrected_line_total IS NOT NULL)) AS protected_lines,
       (SELECT COUNT(*) FROM receipt_table_lines rtl
        WHERE rtl.receipt_table_id=rt.id AND COALESCE(rtl.is_deleted,FALSE)=FALSE
          AND rtl.matched_article_id IS NOT NULL) AS matched_lines,
       (SELECT COUNT(*) FROM receipt_table_lines rtl
        WHERE rtl.receipt_table_id=rt.id AND COALESCE(rtl.is_deleted,FALSE)=FALSE
          AND rtl.inventory_eligible=1) AS inventory_candidates
FROM raw_receipts rr
JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rr.household_id
LEFT JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id AND rt.household_id=rr.household_id
WHERE rr.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='ah'
ORDER BY rr.id, rt.id LIMIT :limit
"""


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("invalid_source_json")
        result[key] = value
    return result


def _reject_json_constant(value):
    raise ValueError("invalid_source_json")


def _identity_evidence(row, roots):
    path = Path(str(row["storage_path"] or ""))
    root = next((root for root in roots if path.resolve().is_relative_to(root.resolve())), None)
    if root is None:
        raise ValueError("outside_storage")
    raw = _read_bounded(path, root)
    if hashlib.sha256(raw).hexdigest() != str(row["sha256_hash"]):
        raise ValueError("source_hash_mismatch")
    try:
        envelope = json.loads(raw, object_pairs_hook=_unique_json_object,
                              parse_constant=_reject_json_constant)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("invalid_source_json") from exc
    if not isinstance(envelope, dict) or envelope.get("provider") != "ah":
        raise ValueError("source_not_ah")
    external_id = envelope.get("external_receipt_id")
    if not isinstance(external_id, str) or not external_id.strip() or len(external_id) > 240:
        raise ValueError("external_identity_unverified")
    receipt = envelope.get("receipt")
    if not isinstance(receipt, dict):
        raise ValueError("receipt_source_unverified")
    companion = Path(str(path) + ".source-preview.pdf")
    if companion.exists() or companion.is_symlink():
        try:
            pdf = _read_bounded(companion, root)
            if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
                pdf_state = "invalid"
            elif receipt.get("_ah_pdf_fallback_source") == "authenticated_original_pdf_v1":
                pdf_state = ("verified_sha256" if hashlib.sha256(pdf).hexdigest() == receipt.get("_ah_pdf_sha256")
                             else "integrity_conflict")
            else:
                pdf_state = "present_without_source_digest"
        except (ValueError, OSError):
            pdf_state = "unverified"
    else:
        pdf_state = "missing"
    # Full envelope equality ignores only JSON serialization whitespace/key order.
    # Never discard provider fields, amounts, metadata or array ordering.
    canonical = json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return external_id, receipt, pdf_state, hashlib.sha256(canonical.encode()).hexdigest()


_STOCK_EVIDENCE = """
SELECT rt.id AS receipt_id, rtl.id AS line_id, rtl.line_role,
       rtl.inventory_eligible, rtl.is_deleted,
       ha.id AS household_article_id,
       e.id AS event_id, e.event_type, e.quantity AS event_quantity,
       b.household_article_id AS baseline_article_id,
       c.household_article_id AS cadence_article_id
FROM receipt_tables rt
JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
JOIN receipt_table_lines rtl ON rtl.receipt_table_id=rt.id
LEFT JOIN household_articles ha ON ha.id=rtl.matched_article_id AND ha.household_id=rt.household_id
LEFT JOIN inventory_events e ON e.source_line_id=rtl.id AND e.household_id=rt.household_id
LEFT JOIN household_historical_auto_stock_baselines b
  ON b.household_article_id=ha.id AND b.household_id=rt.household_id
LEFT JOIN household_historical_purchase_cadences c
  ON c.household_article_id=ha.id AND c.household_id=rt.household_id
WHERE rt.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='ah'
ORDER BY rt.id, rtl.id, e.id LIMIT :limit
"""
MAX_EVIDENCE_ROWS = 100000


def _stock_evidence(rows):
    """Distinguish persisted event evidence from merely related projections.

    A baseline/cadence on the same article does not prove that this receipt
    contributed to it. Never infer a reversible stock delta from these links.
    """
    by_receipt = defaultdict(lambda: {
        "events": {}, "financial_events": set(), "articles": set(),
        "baseline_articles": set(), "cadence_articles": set(),
    })
    for row in rows:
        record = by_receipt[str(row["receipt_id"])]
        article = row.get("household_article_id")
        if article:
            record["articles"].add(str(article))
        if row.get("baseline_article_id"):
            record["baseline_articles"].add(str(row["baseline_article_id"]))
        if row.get("cadence_article_id"):
            record["cadence_articles"].add(str(row["cadence_article_id"]))
        event = row.get("event_id")
        if event:
            record["events"][str(event)] = str(row.get("event_type") or "unknown")
            if row.get("line_role") == "financial" or row.get("inventory_eligible") == 0:
                record["financial_events"].add(str(event))
    return by_receipt


def _group_stock_evidence(entries, evidence):
    events = {}
    financial = set()
    articles = set()
    baseline = set()
    cadence = set()
    event_receipts = 0
    for entry in entries:
        found = evidence.get(entry["receipt_table_id"], {})
        linked = found.get("events", {})
        event_receipts += bool(linked)
        events.update(linked)
        financial.update(found.get("financial_events", ()))
        articles.update(found.get("articles", ()))
        baseline.update(found.get("baseline_articles", ()))
        cadence.update(found.get("cadence_articles", ()))
        entry["linked_inventory_event_count"] = len(linked)
        entry["linked_financial_event_count"] = len(found.get("financial_events", ()))
    return {
        "linked_inventory_event_count": len(events),
        "event_types": dict(Counter(events.values())),
        "receipts_with_linked_events": event_receipts,
        "linked_financial_event_count": len(financial),
        "affected_household_article_count": len(articles),
        "related_historical_baseline_count": len(baseline),
        "related_purchase_cadence_count": len(cadence),
        "actual_stock_effect": ("linked_events_present_net_effect_unproven" if events
                                else "no_direct_line_events_found_indirect_effect_unproven"),
        "safe_to_reverse": False,
    }


def _compare_current_ledger(events, *, baseline_before, baseline_after, excluded_ids):
    """Conditional signed-ledger replay, not an instruction to mutate stock."""
    from decimal import Decimal
    from app.services.temporal_inventory_service import replay_running_balances, EVENT_PRIORITY
    if not events:
        return {"status": "blocked_no_ledger"}
    if any(row.get("event_type") not in EVENT_PRIORITY
           or row.get("quantity") is None for row in events):
        return {"status": "blocked_unknown_or_manual_event"}
    baseline = [row for row in events if row["event_type"] == "baseline"]
    if len(baseline) != 1 or baseline[0].get("source") != "historical_auto_stock":
        return {"status": "blocked_baseline_identity"}
    if Decimal(str(baseline[0]["quantity"])) != Decimal(str(baseline_before)):
        return {"status": "blocked_baseline_mismatch"}
    if any(str(row["id"]) in excluded_ids and row["event_type"] not in {"purchase", "auto_repurchase"}
           for row in events):
        return {"status": "blocked_non_purchase_exclusion"}
    before = replay_running_balances(events)
    if any(row.get("stored_old") is None or row.get("stored_new") is None
           or Decimal(str(row["stored_old"])) != row["old_quantity"]
           or Decimal(str(row["stored_new"])) != row["new_quantity"] for row in before):
        return {"status": "blocked_incomplete_ledger"}
    proposed = []
    for row in events:
        if str(row["id"]) in excluded_ids:
            continue
        proposed.append({**row, "quantity": baseline_after} if row is baseline[0] else dict(row))
    after = replay_running_balances(proposed)
    if any(row["new_quantity"] < 0 for row in after):
        return {"status": "blocked_negative_replay"}
    return {"status": "conditional_signed_replay",
            "before": str(before[-1]["new_quantity"]),
            "after": str(after[-1]["new_quantity"]),
            "preserved_event_count": len(proposed) - 1,
            "safe_to_apply": False}


def _current_scenario(conn, owner, baseline, alternative, rid):
    from app.services.historical_household_stock_writer import _project_historical_purchase_cadences
    linked = conn.execute(text("""
        SELECT e.id, e.event_type, e.household_article_id
        FROM inventory_events e
        JOIN receipt_table_lines rtl ON rtl.id=e.source_line_id
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id AND rt.household_id=e.household_id
        WHERE e.household_id=:owner AND rt.id=:rid
        LIMIT 20001
    """), {"owner": owner, "rid": rid}).mappings().all()
    if len(linked) > 20000:
        return {"status": "blocked_event_limit", "safe_to_apply": False}
    excluded = frozenset(str(r["id"]) for r in linked
                         if r["event_type"] in {"purchase", "auto_repurchase"})
    before, _ = _project_historical_purchase_cadences(conn, owner=owner, calculated=baseline)
    after, _ = _project_historical_purchase_cadences(
        conn, owner=owner, calculated=alternative, diagnostic_excluded_events=excluded)
    cadence = [{"household_article_id": aid, "before": before.get(aid), "after": after.get(aid)}
               for aid in sorted(set(before) | set(after)) if before.get(aid) != after.get(aid)]
    quantities_before, quantities_after = baseline["quantities"], alternative["quantities"]
    affected = {aid for aid in set(quantities_before) | set(quantities_after)
                if quantities_before.get(aid, 0) != quantities_after.get(aid, 0)}
    affected.update(str(row["household_article_id"]) for row in linked if row["household_article_id"])
    if len(affected) > 100:
        return {"status": "blocked_article_limit", "safe_to_apply": False}
    comparisons = []
    for aid in sorted(affected):
        events = conn.execute(text("""
            SELECT id, event_type, quantity, source, old_quantity AS stored_old,
                   new_quantity AS stored_new
            FROM inventory_events
            WHERE household_id=:owner AND COALESCE(household_article_id,article_id)=:aid
            ORDER BY effective_at, event_priority, COALESCE(source_reference,''),
                     COALESCE(source_line_id,''), id
            LIMIT 20001
        """), {"owner": owner, "aid": aid}).mappings().all()
        result = ({"status": "blocked_event_limit"} if len(events) > 20000 else
                  _compare_current_ledger(events, baseline_before=quantities_before.get(aid,0),
                                          baseline_after=quantities_after.get(aid,0),
                                          excluded_ids=excluded))
        comparisons.append({"household_article_id": aid, **result})
    return {"status": "conditional_comparison", "stock": comparisons, "cadence": cadence,
            "linked_non_purchase_events": len(linked)-len(excluded),
            "safe_to_apply": False,
            "note": "Recorded movements are held fixed; dependent automatic consumption and manual corrections require separate proof."}


def _compare_historical_scenarios(conn, owner, groups, rejected, *, compare_current=False):
    """Compare alternatives, never select a survivor or authorize a write."""
    from app.services.historical_household_stock_source import _load_automatic_historical_stock
    active_groups = []
    for group in groups:
        active = [r for r in group["records"] if not r["archived_or_deleted"]
                  and r["workflow_state"] in (None, "active") and r["receipt_table_id"]]
        if len(active) > 1:
            active_groups.append(active)
    if not active_groups:
        return {"status": "no_active_duplicate_groups", "writes_inventory": False}
    if rejected:
        return {"status": "blocked_incomplete_identity_evidence", "writes_inventory": False}
    # Each scenario excludes one verified duplicate record only. No Cartesian
    # product or cumulative correction is implied; the alternatives may overlap.
    if sum(len(g) for g in active_groups) > 20:
        return {"status": "scenario_limit", "writes_inventory": False}
    baseline = _load_automatic_historical_stock(conn, household_id=owner)
    if baseline.get("status") != "calculated":
        return {"status": baseline.get("status", "blocked"), "writes_inventory": False}
    scenarios = []
    for group in active_groups:
        for record in group:
            rid = record["receipt_table_id"]
            alternative = _load_automatic_historical_stock(
                conn, household_id=owner, diagnostic_exclusions=frozenset({rid}),
            )
            if alternative.get("status") != "calculated":
                return {"status": "blocked_incomplete_replay", "writes_inventory": False}
            before, after = baseline["quantities"], alternative["quantities"]
            days_before = baseline["purchase_days_by_article"]
            days_after = alternative["purchase_days_by_article"]
            changes = []
            for aid in sorted(set(before) | set(after) | set(days_before) | set(days_after)):
                qty_before, qty_after = before.get(aid, 0), after.get(aid, 0)
                old_days, new_days = days_before.get(aid, []), days_after.get(aid, [])
                if qty_before != qty_after or old_days != new_days:
                    changes.append({
                        "household_article_id": aid,
                        "opening_quantity_before": qty_before,
                        "opening_quantity_after": qty_after,
                        "historical_purchase_days_before": old_days,
                        "historical_purchase_days_after": new_days,
                        "historical_cadence_before": baseline["purchase_cadences"].get(aid),
                        "historical_cadence_after": alternative["purchase_cadences"].get(aid),
                    })
            scenarios.append({"hypothetically_excluded_receipt_id": rid,
                              "source_line_count_before": baseline["source_line_count"],
                              "source_line_count_after": alternative["source_line_count"],
                              "changes": changes,
                              "current_comparison": (_current_scenario(conn, owner, baseline, alternative, rid)
                                                     if compare_current else {"status": "not_requested"})})
    return {"status": "calculated_historical_alternatives", "scenarios": scenarios,
            "current_stock_effect_proven": False, "current_cadence_effect_proven": False,
            "safe_to_apply": False, "writes_inventory": False,
            "note": "Historical opening stock only; current events and live cadence are not replayed. Alternatives are not additive."}


def audit(conn, *, household_id, roots, compare_history=False, compare_current=False):
    if not household_id or str(household_id) == "0":
        raise ValueError("regular household required")
    rows = conn.execute(text(_AH_SOURCES),
                        {"owner": household_id, "limit": MAX_SOURCES + 1}).mappings().all()
    if len(rows) > MAX_SOURCES:
        raise ValueError("source_limit")
    groups = defaultdict(dict)
    rejected = Counter()
    collisions = defaultdict(set)
    for row in rows:
        try:
            external_id, payload, pdf_state, payload_sha = _identity_evidence(row, roots)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            code = str(exc) if isinstance(exc, ValueError) and str(exc) in {
                "outside_storage", "missing_or_oversized_source", "oversized_source",
                "source_hash_mismatch", "invalid_source_json", "source_not_ah",
                "external_identity_unverified", "receipt_source_unverified",
            } else "unverified_source"
            rejected[code] += 1
            continue
        collisions[str(row.get("original_filename") or "")].add(external_id)
        source_id = str(row.get("raw_id") or "")
        if source_id in groups[external_id]:
            rejected["multiple_table_rows_for_source"] += 1
            continue
        groups[external_id][source_id] = {
            "raw_receipt_id": source_id,
            "receipt_table_id": str(row.get("receipt_id") or ""),
            "source_sha256": str(row.get("sha256_hash") or ""),
            "source_pdf": pdf_state,
            "canonical_payload_sha256": payload_sha,
            "parse_status": row.get("parse_status"),
            "workflow_state": row.get("workflow_state"),
            "archived_or_deleted": bool(row.get("raw_deleted_at") or row.get("receipt_deleted_at")
                                        or row.get("duplicate_of_raw_receipt_id")),
            "purchase_date": str(row.get("purchase_at") or "")[:10] or None,
            "total_amount": str(row.get("total_amount")) if row.get("total_amount") is not None else None,
            "discount_total": str(row.get("discount_total")) if row.get("discount_total") is not None else None,
            "approved": row.get("approved_at") is not None,
            "protected_lines": int(row.get("protected_lines") or 0),
            "matched_lines": int(row.get("matched_lines") or 0),
            "inventory_candidates": int(row.get("inventory_candidates") or 0),
            "api_has_discounts": "discounts" in payload or "discountTotal" in payload,
            "api_has_payments": "payments" in payload,
            "api_has_return_payment": "returnPayment" in payload,
        }
    evidence_rows = conn.execute(text(_STOCK_EVIDENCE),
                                 {"owner": household_id, "limit": MAX_EVIDENCE_ROWS + 1}).mappings().all()
    if len(evidence_rows) > MAX_EVIDENCE_ROWS:
        raise ValueError("stock_evidence_limit")
    evidence = _stock_evidence(evidence_rows)
    duplicates = []
    for external_id, matched in sorted(groups.items()):
        entries = list(matched.values())
        if len(entries) < 2:
            continue
        duplicates.append({
            "external_receipt_id": external_id,
            "source_count": len(entries),
            "conflicting_source_payloads": len({x["canonical_payload_sha256"] for x in entries}) > 1,
            "conflicting_totals": len({x["total_amount"] for x in entries}) > 1,
            "conflicting_purchase_dates": len({x["purchase_date"] for x in entries}) > 1,
            "protected_user_data": any(x["approved"] or x["protected_lines"] for x in entries),
            "article_matches_exist": any(x["matched_lines"] for x in entries),
            "potential_stock_inputs": any(x["inventory_candidates"] for x in entries),
            **_group_stock_evidence(entries, evidence),
            "safe_survivor": None,
            "records": entries,
        })
    return {
        "status": "read_only",
        "scope": "verified_household_ah_external_identity",
        "sources_examined": len(rows),
        "sources_with_verified_identity": sum(len(g) for g in groups.values()),
        "exact_duplicate_groups": len(duplicates),
        "extra_records_in_exact_groups": sum(g["source_count"] - 1 for g in duplicates),
        "filename_collisions_with_different_identities": sum(len(ids) > 1 for ids in collisions.values()),
        "unverified_source_counts": dict(rejected),
        "exact_duplicates": duplicates,
        "historical_comparison": (_compare_historical_scenarios(conn, household_id, duplicates, rejected, compare_current=compare_current)
                                  if compare_history else {"status": "not_requested"}),
        "stock_evidence_rows_examined": len(evidence_rows),
        "duplicate_groups_with_linked_events": sum(g["linked_inventory_event_count"] > 0 for g in duplicates),
        "duplicate_groups_with_related_cadences": sum(g["related_purchase_cadence_count"] > 0 for g in duplicates),
        "safe_to_auto_merge": False,
        "writes_receipts": False,
        "writes_inventory": False,
        "limitations": [
            "Unverified sources and same-filename entries are never assumed to be the same purchase.",
            "Direct line-linked events are recorded evidence, not proof of a reversible net stock effect.",
            "Historical baselines and cadence links are article-level associations only; indirect effects require canonical replay.",
            "No canonical survivor is chosen; user corrections and approvals are protected.",
        ],
    }


def main():
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    from app.maintenance.pr732_independent_stock_audit import list_audit_households
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise SystemExit("STOP: PostgreSQL runtime vereist")
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            choices = list_audit_households(conn)
            if sys.argv[1:] == ["--list-households"]:
                for index, option in enumerate(choices, 1):
                    print(f"{index}. {option['name']} ({option['receipts']} bonnen)")
                return
            if len(sys.argv) != 2 or not sys.argv[1].startswith("--household-index="):
                raise ValueError("explicit household choice required")
            index = int(sys.argv[1].split("=", 1)[1])
            if not 1 <= index <= len(choices):
                raise ValueError("invalid household choice")
            selected = choices[index - 1]
            roots = (Path("/app/data"), Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT", "/app/data/retailer-receipts/raw")))
            report = audit(conn, household_id=selected["id"], roots=roots, compare_history=True, compare_current=True)
            report["household_name"] = selected["name"]
            conn.rollback()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except Exception as exc:
        # Never export SQL text, connection URLs, parameters or source data.
        diagnostic = {"status": "BLOCKED", "reason": "Leescontrole niet volledig; data ongewijzigd.",
                      "error_type": type(exc).__name__}
        if isinstance(exc, DBAPIError):
            sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
            if isinstance(sqlstate, str) and len(sqlstate) == 5 and sqlstate.isascii() and sqlstate.isalnum():
                diagnostic["sqlstate"] = sqlstate
        print(json.dumps(diagnostic))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

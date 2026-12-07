"""Explicit, conservative AH duplicate disposition; never a background writer.

Preview and apply use the same evidence. Apply is restricted to identical,
unapproved observations; all files and receipt lines remain.
Only untouched, proven historical baselines may additionally be revised;
current purchase or manual event histories remain excluded.
"""
from __future__ import annotations

import hashlib
import json
from sqlalchemy import text
from app.maintenance.ah_duplicate_audit import audit
from app.services.receipt_duplicate_guard import archive_verified_duplicate_pair


def _eligible_group(group, *, historical=False):
    records = group["records"]
    if len(records) != 2 or group["conflicting_source_payloads"] or group["conflicting_totals"] or group["conflicting_purchase_dates"]:
        return None
    if group["protected_user_data"] or (group["article_matches_exist"] and not historical) or group["linked_inventory_event_count"]:
        return None
    if any(r["archived_or_deleted"] or r["workflow_state"] != "active"
           or not r["receipt_table_id"] or r["source_pdf"] != "missing"
           or r["parse_status"] not in {"parsed", "review_needed", "partial"}
           for r in records):
        return None
    return sorted(records, key=lambda r: r["raw_receipt_id"])


def _dependency_evidence(conn, owner, record, *, historical=False):
    rid = record["receipt_table_id"]
    # Preserve all line facts, including corrected/deleted/matched data, and
    # compare the stored observation, not just its raw source hash.
    rows = conn.execute(text("""
        SELECT to_jsonb(rtl) - ARRAY['id','receipt_table_id','logical_line_key','created_at','updated_at'] AS facts
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        WHERE rt.household_id=:owner AND rt.id=:rid
        ORDER BY rtl.line_index, rtl.id
        LIMIT 5001
    """), {"owner": owner, "rid": rid}).mappings().all()
    if not rows or len(rows) > 5000:
        return None
    facts = [row["facts"] for row in rows]
    if any(f.get("is_deleted") or f.get("is_validated") or
           (not historical and (f.get("matched_article_id") or f.get("matched_global_product_id") or
           f.get("article_match_status") not in (None, "unmatched"))) or
           any(v is not None for k,v in f.items() if k.startswith("corrected_"))
           for f in facts):
        return None
    dependencies = conn.execute(text("""
        SELECT (
          EXISTS (SELECT 1 FROM inventory_events e
                  WHERE e.household_id=:owner AND
                    (e.source_reference=:ref OR e.source_line_id IN
                       (SELECT id FROM receipt_table_lines WHERE receipt_table_id=:rid)))
          OR EXISTS (SELECT 1 FROM purchase_import_batches b
                     WHERE b.household_id=:owner AND b.source_reference=:ref)
          OR EXISTS (SELECT 1 FROM loyalty_stamp_transactions l
                     WHERE l.household_id=:owner AND l.receipt_table_id=:rid)
          OR EXISTS (SELECT 1 FROM raw_receipts rr
                     WHERE rr.household_id=:owner AND rr.duplicate_of_raw_receipt_id=:raw)
        ) AS dependent
    """), {"owner": owner, "rid": rid, "ref": "receipt:"+rid,
           "raw": record["raw_receipt_id"]}).scalar_one()
    return None if dependencies else facts


def _historical_effect(conn, owner, keeper, duplicate, facts):
    """Only untouched, already-owned historical baseline rows are eligible."""
    from app.services.historical_household_stock_source import _load_automatic_historical_stock
    from app.services.historical_household_stock_writer import (
        _owned_baselines, _block_existing_business_history, MAX_AUTO_STOCK_PER_ARTICLE,
    )
    from app.services.synonym_auto_consume_identity import confirmed_household_synonym_group
    before = _load_automatic_historical_stock(conn, household_id=owner)
    if before.get("status") != "calculated":
        return None
    cutoff = before["first_current_purchase_date"]
    if not keeper["purchase_date"] or keeper["purchase_date"] >= cutoff:
        return None
    after = _load_automatic_historical_stock(conn, household_id=owner,
        diagnostic_exclusions=frozenset({duplicate["receipt_table_id"]}))
    if after.get("status") != "calculated":
        return None
    # Never bootstrap missing identities or expire existing article records here.
    old, new = before["quantities"], after["quantities"]
    if set(old) != set(new):
        return None
    affected = {str(f["matched_article_id"]) for f in facts if f.get("matched_article_id")}
    affected.update(aid for aid in old if old[aid] != new[aid])
    if not affected or not affected.issubset(old):
        return None
    members = set(affected)
    for aid in affected:
        members.update(confirmed_household_synonym_group(conn, owner, aid))
    if _block_existing_business_history(conn, owner, sorted(members)):
        return None
    owned = _owned_baselines(conn, owner)
    changes = []
    for aid in sorted(affected):
        baseline = owned.get(aid)
        if (not baseline or int(baseline["quantity"]) != old[aid]
                or str(baseline["first_current_purchase_date"])[:10] != cutoff
                or baseline["source_fingerprint"] != before["source_fingerprint"]
                or not 0 <= new[aid] <= MAX_AUTO_STOCK_PER_ARTICLE):
            return None
        changes.append({"article_id": aid, "before": old[aid], "after": new[aid],
                        "baseline_event_id": str(baseline["inventory_event_id"])})
    return {"changes": changes, "cutoff": cutoff,
            "before_fingerprint": before["source_fingerprint"],
            "after_fingerprint": after["source_fingerprint"]}


def build_repair_plan(conn, *, household_id, roots):
    report = audit(conn, household_id=household_id, roots=roots)
    actions = []
    if not report["unverified_source_counts"]:
        for group in report["exact_duplicates"]:
            historical = bool(group["article_matches_exist"])
            pair = _eligible_group(group, historical=historical)
            if pair is None:
                continue
            keeper, duplicate = pair
            first = _dependency_evidence(conn, household_id, keeper, historical=historical)
            second = _dependency_evidence(conn, household_id, duplicate, historical=historical)
            if first is None or second is None or first != second:
                continue
            effect = _historical_effect(conn, household_id, keeper, duplicate, first) if historical else None
            if historical and effect is None:
                continue
            actions.append({"historical_effect": effect, "keeper_raw_id": keeper["raw_receipt_id"],
                            "duplicate_raw_id": duplicate["raw_receipt_id"],
                            "duplicate_table_id": duplicate["receipt_table_id"],
                            "source_sha256": duplicate["source_sha256"],
                            "line_facts_sha256": hashlib.sha256(json.dumps(first, sort_keys=True,
                                separators=(",", ":"), default=str).encode()).hexdigest()})
    # Independent scenarios cannot be safely combined: process one historical
    # repair per plan and recalculate before the next.
    if any(action["historical_effect"] is not None for action in actions):
        actions = [next(action for action in actions if action["historical_effect"] is not None)]
    payload = {"household_id": household_id, "actions": actions,
               "blocked_groups": report["exact_duplicate_groups"] - len(actions)}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True,
                            separators=(",", ":")).encode()).hexdigest()
    return {**payload, "plan_sha256": digest, "writes_inventory": False,
            "would_revise_historical_inventory": any(a["historical_effect"] is not None for a in actions)}


def apply_repair_plan(engine, *, household_id, roots, expected_plan_sha256):
    """Explicit operator-only call, atomic and stale-plan safe.

    No endpoint or scheduler invokes this function. Table locks are fail-fast
    and deliberately reserved for this separately authorized maintenance action.
    """
    if engine.dialect.name != "postgresql" or not household_id or household_id == "0":
        raise ValueError("PostgreSQL en regulier huishouden vereist")
    if not isinstance(expected_plan_sha256, str) or len(expected_plan_sha256) != 64:
        raise ValueError("Exact herstelplan vereist")
    with engine.begin() as conn:
        conn.exec_driver_sql("LOCK TABLE raw_receipts, receipt_sources, receipt_tables, "
                             "receipt_table_lines, inventory_events, purchase_import_batches, "
                             "loyalty_stamp_transactions, inventory, household_articles, "
                             "household_historical_auto_stock_baselines, household_historical_purchase_cadences "
                             "IN SHARE ROW EXCLUSIVE MODE NOWAIT")
        plan = build_repair_plan(conn, household_id=household_id, roots=roots)
        if plan["plan_sha256"] != expected_plan_sha256:
            raise ValueError("Herstelplan gewijzigd; nieuwe diagnose vereist")
        for action in plan["actions"]:
            archive_verified_duplicate_pair(conn, household_id=household_id,
                duplicate_raw_id=action["duplicate_raw_id"],
                duplicate_table_id=action["duplicate_table_id"],
                keeper_raw_id=action["keeper_raw_id"])
            if action["historical_effect"] is not None:
                _apply_historical_effect(conn, household_id, action["historical_effect"])
        return {"archived_count": len(plan["actions"]), "plan_sha256": expected_plan_sha256,
                "writes_inventory": plan["would_revise_historical_inventory"]}


def _apply_historical_effect(conn, owner, effect):
    from app.services.historical_household_stock_source import load_automatic_historical_stock
    from app.services.historical_household_stock_writer import (
        _owned_baselines, _revise_baseline, _sync_historical_purchase_cadences,
    )
    calculated = load_automatic_historical_stock(conn, household_id=owner)
    if (calculated.get("status") != "calculated"
            or calculated["source_fingerprint"] != effect["after_fingerprint"]):
        raise ValueError("Historisch herstelbewijs gewijzigd; transactie afgebroken")
    owned = _owned_baselines(conn, owner)
    for change in effect["changes"]:
        aid = change["article_id"]
        baseline = owned[aid]
        if (str(baseline["inventory_event_id"]) != change["baseline_event_id"]
                or int(baseline["quantity"]) != change["before"]
                or calculated["quantities"].get(aid) != change["after"]):
            raise ValueError("Historische baseline gewijzigd; transactie afgebroken")
        _revise_baseline(conn, owner=owner, article_id=aid, qty=change["after"],
                         baseline=baseline, fingerprint=effect["after_fingerprint"],
                         cutoff=effect["cutoff"])
    _sync_historical_purchase_cadences(conn, owner=owner, calculated=calculated)

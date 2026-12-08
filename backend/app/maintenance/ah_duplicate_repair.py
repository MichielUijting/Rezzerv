"""Explicit, conservative AH duplicate disposition; never a background writer.

Preview and apply use the same evidence. Apply is restricted to identical,
unapproved observations; all files and receipt lines remain.
Only untouched, proven historical baselines may additionally be revised;
current purchase histories are admitted only with complete ledger proof.
Ambiguous manual events and policy-dependent surviving deductions remain excluded.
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
                            "keeper_source_sha256": keeper["source_sha256"],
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


def _pure_purchase_projection(events, excluded, current):
    from decimal import Decimal
    from app.services.temporal_inventory_service import replay_running_balances
    if not events or not excluded or any(
        e.get("event_type") != "purchase" or e.get("location_id") is not None
        or e.get("quantity") is None or Decimal(str(e["quantity"])) <= 0
        for e in events
    ):
        return None
    ids = {str(e["id"]) for e in events}
    if not excluded <= ids or len(ids) != len(events):
        return None
    before = replay_running_balances(events)
    if any(e.get("stored_old") is None or e.get("stored_new") is None
           or Decimal(str(e["stored_old"])) != e["old_quantity"]
           or Decimal(str(e["stored_new"])) != e["new_quantity"] for e in before):
        return None
    if before[-1]["new_quantity"] != Decimal(str(current)):
        return None
    after = replay_running_balances([e for e in events if str(e["id"]) not in excluded])
    if not after:
        return None
    return {"before": str(before[-1]["new_quantity"]), "after": str(after[-1]["new_quantity"])}


def _automatic_day_projection(events, excluded, current):
    """Prove surviving automatic consumption needs no change under either mode.

    Historical policy settings are not versioned in this ledger. Require both
    supported active modes to yield the same recorded day deduction, before
    and after exclusion. Otherwise leave the entire repair blocked.
    """
    from decimal import Decimal
    from collections import defaultdict
    from app.services.product_day_auto_consume_service import (
        AUTO_CONSUME_PURCHASED_QUANTITY, AUTO_CONSUME_ALL_EXISTING,
        desired_product_day_deduction, _canonical_purchase_day,
    )
    from app.services.temporal_inventory_service import replay_running_balances
    ids = {str(e["id"]) for e in events}
    if not excluded or not excluded <= ids or len(ids) != len(events):
        return None
    if not any(e.get("event_type") == "auto_repurchase" for e in events):
        return None
    for e in events:
        kind = e.get("event_type")
        if (e.get("location_id") is not None or not e.get("source_reference")
                or not e.get("source_line_id") or not _canonical_purchase_day(e.get("purchase_date"))
                or e.get("quantity") is None):
            return None
        q = Decimal(str(e["quantity"]))
        if not q.is_finite() or q != q.to_integral_value():
            return None
        if kind == "purchase" and e.get("source") == "store_import" and q > 0:
            continue
        if kind == "auto_repurchase" and e.get("source") == "auto_repurchase" and q < 0:
            continue
        return None
    def validate(rows):
        replay = replay_running_balances(rows)
        if not replay or any(e["new_quantity"] < 0 for e in replay):
            return None
        days = defaultdict(list)
        previous = ""
        for e in replay:
            day = _canonical_purchase_day(e["purchase_date"])
            if day < previous:
                return None
            previous = day
            days[day].append(e)
        for group in days.values():
            start = group[0]["old_quantity"]
            purchased = sum((Decimal(str(e["quantity"])) for e in group if e["event_type"] == "purchase"), Decimal(0))
            consumed = -sum((Decimal(str(e["quantity"])) for e in group if e["event_type"] == "auto_repurchase"), Decimal(0))
            purchases = {(e["source_reference"], e["source_line_id"]) for e in group if e["event_type"] == "purchase"}
            if any((e["source_reference"], e["source_line_id"]) not in purchases
                   for e in group if e["event_type"] == "auto_repurchase"):
                return None
            if purchased <= 0 or any(desired_product_day_deduction(mode, start, purchased) != consumed
                for mode in (AUTO_CONSUME_PURCHASED_QUANTITY, AUTO_CONSUME_ALL_EXISTING)):
                return None
        return replay
    before = validate(events)
    if before is None or any(e.get("stored_old") is None or e.get("stored_new") is None
            or Decimal(str(e["stored_old"])) != e["old_quantity"]
            or Decimal(str(e["stored_new"])) != e["new_quantity"] for e in before):
        return None
    if before[-1]["new_quantity"] != Decimal(str(current)):
        return None
    after = validate([e for e in events if str(e["id"]) not in excluded])
    if after is None:
        return None
    return {"before": str(before[-1]["new_quantity"]), "after": str(after[-1]["new_quantity"])}


def _current_pair(conn, owner, group):
    # Approved receipts are preserved as approved facts, even after archival.
    if (group["conflicting_source_payloads"] or group["conflicting_totals"]
            or group["conflicting_purchase_dates"] or len(group["records"]) != 2):
        return None
    pair = sorted(group["records"], key=lambda r: r["raw_receipt_id"])
    if any(r["archived_or_deleted"] or r["workflow_state"] != "active"
           or not r["approved"] or not r["receipt_table_id"]
           or r["source_pdf"] != "missing" for r in pair):
        return None
    from app.services.receipt_historical_import_policy import read_household_cutover
    from app.services.synonym_auto_consume_identity import confirmed_household_synonym_group
    from app.services.historical_household_stock_source import load_automatic_historical_stock
    from app.services.historical_household_stock_writer import _project_historical_purchase_cadences
    cutoff = read_household_cutover(conn, owner)
    if cutoff is None or any(not r["purchase_date"] or r["purchase_date"] < str(cutoff)[:10] for r in pair):
        return None
    observations = []
    for record in pair:
        rid = record["receipt_table_id"]
        params = {"owner": owner, "rid": rid, "ref": "receipt:"+rid, "raw":record["raw_receipt_id"]}
        lines = conn.execute(text("""
            SELECT rtl.id, to_jsonb(rtl) - ARRAY['id','receipt_table_id','logical_line_key','created_at','updated_at'] AS facts
            FROM receipt_table_lines rtl JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
            WHERE rt.household_id=:owner AND rt.id=:rid ORDER BY rtl.line_index, rtl.id LIMIT 5001
        """), params).mappings().all()
        if not lines or len(lines)>5000:
            return None
        facts = [r["facts"] for r in lines]
        if any(f.get("is_deleted") or any(v is not None for k,v in f.items() if k.startswith("corrected_"))
               or f.get("line_role") != "product" or not f.get("inventory_eligible")
               or not f.get("matched_article_id") for f in facts):
            return None
        batches = conn.execute(text("""
            SELECT id, import_status FROM purchase_import_batches
            WHERE household_id=:owner AND source_reference=:ref
        """), params).mappings().all()
        if len(batches)!=1 or batches[0]["import_status"] != "processed":
            return None
        if conn.execute(text("""
            SELECT EXISTS(SELECT 1 FROM loyalty_stamp_transactions WHERE household_id=:owner AND receipt_table_id=:rid)
            OR EXISTS(SELECT 1 FROM raw_receipts WHERE household_id=:owner AND duplicate_of_raw_receipt_id=:raw)
        """), params).scalar_one():
            return None
        events = conn.execute(text("""
            SELECT e.id, e.event_type, e.quantity, e.household_article_id, e.source_reference,
                   e.source_line_id, e.location_id, e.source, rtl.line_index
            FROM inventory_events e LEFT JOIN receipt_table_lines rtl
              ON rtl.id=e.source_line_id AND rtl.receipt_table_id=:rid
            WHERE e.household_id=:owner AND (e.source_reference=:ref OR e.source_line_id IN
                  (SELECT id FROM receipt_table_lines WHERE receipt_table_id=:rid))
            ORDER BY rtl.line_index,e.id LIMIT 5001
        """), params).mappings().all()
        purchases = [e for e in events if e["event_type"] == "purchase"]
        if len(events)>5000 or len(purchases)!=len(lines) or len({e["source_line_id"] for e in purchases})!=len(lines):
            return None
        by_line = {str(r["id"]):r["facts"] for r in lines}
        if any(e["source_reference"]!=params["ref"] or e["event_type"] not in {"purchase","auto_repurchase"}
               or (e["event_type"] == "auto_repurchase" and e["source"] != "auto_repurchase")
               or e["location_id"] is not None or str(e["source_line_id"]) not in by_line
               or str(e["household_article_id"])!=str(by_line[str(e["source_line_id"])]["matched_article_id"])
               for e in events):
            return None
        observations.append((facts, events, str(batches[0]["id"])))
    first, second = observations
    def signature(events):
        return [(e["line_index"],str(e["household_article_id"]),str(e["quantity"])) for e in events if e["event_type"] == "purchase"]
    if first[0]!=second[0] or signature(first[1])!=signature(second[1]):
        return None
    changes = []
    excluded = {str(e["id"]) for e in second[1]}
    for aid in sorted({str(e["household_article_id"]) for e in second[1]}):
        if set(confirmed_household_synonym_group(conn, owner, aid)) != {aid}:
            return None
        params = {"owner":owner,"aid":aid}
        stock = conn.execute(text("""
            SELECT id,aantal,space_id,sublocation_id,status FROM inventory
            WHERE household_id=:owner AND household_article_id=:aid
        """),params).mappings().all()
        if len(stock)!=1 or stock[0]["space_id"] is not None or stock[0]["sublocation_id"] is not None or stock[0]["status"]!="active":
            return None
        ledger = conn.execute(text("""
            SELECT id,event_type,quantity,location_id,source,source_reference,source_line_id,purchase_date,
                   old_quantity AS stored_old,new_quantity AS stored_new
            FROM inventory_events WHERE household_id=:owner AND COALESCE(household_article_id,article_id)=:aid
            ORDER BY effective_at,event_priority,COALESCE(source_reference,''),COALESCE(source_line_id,''),id LIMIT 20001
        """),params).mappings().all()
        if len(ledger)>20000:
            return None
        local_excluded = excluded & {str(e["id"]) for e in ledger}
        result = _pure_purchase_projection(ledger, local_excluded, stock[0]["aantal"])
        if result is None:
            result = _automatic_day_projection(ledger, local_excluded, stock[0]["aantal"])
        if result is None:
            return None
        changes.append({"article_id":aid, **result, "inventory_id":str(stock[0]["id"]),
                        "ledger_sha256":hashlib.sha256(json.dumps([dict(e) for e in ledger],sort_keys=True,default=str).encode()).hexdigest()})
    calculated = load_automatic_historical_stock(conn, household_id=owner)
    if calculated.get("status")!="calculated":
        return None
    cadence, fingerprint = _project_historical_purchase_cadences(conn, owner=owner, calculated=calculated,
        diagnostic_excluded_events=frozenset(excluded))
    return {"keeper_raw_id":pair[0]["raw_receipt_id"],"duplicate_raw_id":pair[1]["raw_receipt_id"],
            "duplicate_table_id":pair[1]["receipt_table_id"],"batch_id":second[2],
            "event_ids":sorted(excluded),"changes":changes,"cadence_fingerprint":fingerprint,
            "source_sha256":pair[1]["source_sha256"],
            "keeper_source_sha256":pair[0]["source_sha256"]}


def build_current_repair_plan(conn, *, household_id, roots):
    report = audit(conn, household_id=household_id, roots=roots)
    action = None
    if not report["unverified_source_counts"]:
        for group in report["exact_duplicates"]:
            action = _current_pair(conn, household_id, group)
            if action is not None:
                break
    payload = {"household_id": household_id,"action":action,"writes_inventory":False}
    return {**payload,"plan_sha256":hashlib.sha256(json.dumps(payload,sort_keys=True,default=str).encode()).hexdigest()}


def apply_current_repair_plan(engine, *, household_id, roots, expected_plan_sha256):
    """Explicit operator-only; no background execution. Roll back on any mismatch."""
    from app.services.receipt_lifecycle_foundation_service import apply_unpack_receipt_lifecycle_action
    from app.services.receipt_inventory_lifecycle_service import remove_receipt_inventory_events
    from app.services.historical_household_stock_source import load_automatic_historical_stock
    from app.services.historical_household_stock_writer import _project_historical_purchase_cadences, _sync_historical_purchase_cadences
    if engine.dialect.name!="postgresql" or not household_id or household_id=="0":
        raise ValueError("PostgreSQL en regulier huishouden vereist")
    with engine.begin() as conn:
        conn.exec_driver_sql("LOCK TABLE raw_receipts, receipt_sources, receipt_tables, receipt_table_lines, "
            "inventory_events, inventory, household_articles, purchase_import_batches, purchase_import_lines, "
            "loyalty_stamp_transactions, household_historical_auto_stock_baselines, "
            "household_historical_purchase_cadences IN SHARE ROW EXCLUSIVE MODE NOWAIT")
        plan = build_current_repair_plan(conn, household_id=household_id, roots=roots)
        if plan["plan_sha256"]!=expected_plan_sha256:
            raise ValueError("Actueel herstelplan gewijzigd")
        action = plan["action"]
        if action is None:
            return {"archived_count":0,"writes_inventory":False}
        disposition = apply_unpack_receipt_lifecycle_action(conn, batch_id=action["batch_id"],
            household_id=household_id, action="archive")
        if disposition["receipt_table_id"]!=action["duplicate_table_id"]:
            raise ValueError("Afwijkende bonidentiteit")
        result = remove_receipt_inventory_events(conn, receipt_table_id=action["duplicate_table_id"],household_id=household_id)
        if result["removed_event_count"]!=len(action["event_ids"]) or set(result["affected_articles"])!={c["article_id"] for c in action["changes"]}:
            raise ValueError("Afwijkende voorraadbewegingen")
        for change in action["changes"]:
            from decimal import Decimal
            qty = conn.execute(text("SELECT aantal FROM inventory WHERE id=:id AND household_id=:owner"),
                {"id":change["inventory_id"],"owner":household_id}).scalar_one()
            if Decimal(str(qty))!=Decimal(change["after"]):
                raise ValueError("Afwijkende eindvoorraad")
        raw = conn.execute(text("""
            UPDATE raw_receipts SET duplicate_of_raw_receipt_id=:keeper,raw_status='duplicate',deleted_at=CURRENT_TIMESTAMP
            WHERE household_id=:owner AND id=:raw AND deleted_at IS NULL AND duplicate_of_raw_receipt_id IS NULL
        """),{"owner":household_id,"keeper":action["keeper_raw_id"],"raw":action["duplicate_raw_id"]})
        if raw.rowcount!=1:
            raise ValueError("Bronbon gewijzigd")
        calculated = load_automatic_historical_stock(conn,household_id=household_id)
        if calculated.get("status")!="calculated":
            raise ValueError("Onvolledige historische bron")
        _, fingerprint = _project_historical_purchase_cadences(conn,owner=household_id,calculated=calculated)
        if fingerprint!=action["cadence_fingerprint"]:
            raise ValueError("Koopritme gewijzigd")
        _sync_historical_purchase_cadences(conn,owner=household_id,calculated=calculated)
        return {"archived_count":1,"writes_inventory":True,"removed_event_count":len(action["event_ids"])}


def _parse_operator_args(argv):
    import argparse
    import re
    parser = argparse.ArgumentParser(description="Inhuis AH-duplicaten: controle en expliciet herstel")
    parser.add_argument("--household-id", required=True)
    parser.add_argument("--mode", choices=("historical", "current"), required=True)
    parser.add_argument("--apply-plan-sha256")
    args = parser.parse_args(argv)
    if not args.household_id.strip() or args.household_id == "0":
        parser.error("Een regulier huishouden is vereist")
    if args.apply_plan_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", args.apply_plan_sha256):
        parser.error("Exacte SHA-256 van het herstelplan vereist")
    return args


def _operator_run(engine, args, roots):
    from app.maintenance.pr732_independent_stock_audit import list_audit_households
    from app.services.maintenance_postgres_admission import admit_operation, complete_operation
    owner = args.household_id
    builder, applier = ((build_repair_plan, apply_repair_plan) if args.mode == "historical"
                        else (build_current_repair_plan, apply_current_repair_plan))
    if engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL vereist")
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if not any(str(h["id"]) == owner for h in list_audit_households(conn)):
            raise ValueError("Onbekend regulier huishouden")
        if args.apply_plan_sha256 is None:
            plan = builder(conn, household_id=owner, roots=roots)
            return {"status": "preview_only", "mode": args.mode, "plan": plan}
    # Register with the canonical maintenance write barrier BEFORE any write.
    # An unexpected failure deliberately leaves the admission unresolved, as
    # required by the existing maintenance crash-recovery contract.
    with engine.begin() as conn:
        operation = admit_operation(conn, kind="maintenance:ah_duplicate_repair")
    result = applier(engine, household_id=owner, roots=roots,
                     expected_plan_sha256=args.apply_plan_sha256)
    with engine.begin() as conn:
        complete_operation(conn, operation_id=operation)
    return {"status": "applied", "mode": args.mode, "result": result}


def main(argv=None):
    import os
    from pathlib import Path
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    args = _parse_operator_args(argv)
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise SystemExit("STOP: PostgreSQL runtime vereist")
    roots = (Path("/app/data"), Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT",
                                               "/app/data/retailer-receipts/raw")))
    try:
        report = _operator_run(engine, args, roots)
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    except Exception as exc:
        # Never disclose connection strings, SQL parameters or source contents.
        print(json.dumps({"status": "BLOCKED", "error_type": type(exc).__name__,
                          "message": "Herstel niet bevestigd; controleer onderhoudsstatus en maak een nieuw herstelplan."}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

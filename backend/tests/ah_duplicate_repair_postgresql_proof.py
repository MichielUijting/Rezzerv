"""Real PostgreSQL AH duplicate repair proof inside the canonical CI rollback.

No mock of SQL, replay, plan, archival or inventory mutation. The transaction
adapter gives the production apply functions a real savepoint, never a commit
outside the parent synthetic CI transaction.
"""
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import text

from app.maintenance import ah_duplicate_repair as repair
from app.maintenance.ah_reimport_readiness import build_readonly_snapshot
from app.services.canonical_inventory_identity_service import apply_inventory_purchase_by_identity
from app.services.historical_household_stock_writer import refresh_automatic_historical_stock
from app.services.receipt_historical_import_policy import (
    activate_cutover_for_new_onboarding, read_household_cutover,
)
from app.services.historical_household_purchase_cadence import read_historical_household_purchase_cadence


class SavepointEngine:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self, conn):
        self.conn = conn

    @contextmanager
    def begin(self):
        with self.conn.begin_nested():
            yield self.conn


def prove_ah_duplicate_repair(conn, *, seed_household, seed_provider, seed_receipt, new_id):
    """Call both production plan/apply paths using only newly seeded households."""
    engine = SavepointEngine(conn)

    def home():
        owner = seed_household(conn)
        assert activate_cutover_for_new_onboarding(conn, household_id=owner)
        provider, connection = seed_provider(conn, owner)
        return owner, provider, connection, read_household_cutover(conn, owner)

    def article(owner):
        aid = new_id()
        conn.execute(text("""
            INSERT INTO household_articles (id, household_id, naam, consumable, status)
            VALUES (:id,:owner,'CI AH duplicate proof',0,'active')
        """), {"id": aid, "owner": owner})
        return aid

    def receipt(ctx, root, external, day, *, aid=None, approved=False, keep_batch=False):
        owner, provider, connection, _ = ctx
        rid, batch = seed_receipt(
            conn, household_id=owner, provider_id=provider,
            connection_id=connection, store="Albert Heijn", purchase_date=day,
            approved=approved, with_line=True,
        )
        raw = str(conn.execute(text("SELECT raw_receipt_id FROM receipt_tables WHERE id=:rid"),
                               {"rid": rid}).scalar_one())
        payload = json.dumps({"provider": "ah", "external_receipt_id": external,
                              "receipt": {"products": [{"name": "CI product", "quantity": 1}],
                                          "totalAmount": 2}}, sort_keys=True).encode()
        path = root / (raw + ".json")
        payload += b" " * (1 + len(list(root.glob("*.json"))))
        path.write_bytes(payload)
        conn.execute(text("""
            UPDATE raw_receipts SET storage_path=:path,sha256_hash=:digest WHERE id=:raw
        """), {"path": str(path), "digest": sha256(payload).hexdigest(), "raw": raw})
        conn.execute(text("""
            UPDATE receipt_sources SET source_path='ah'
            WHERE id=(SELECT source_id FROM raw_receipts WHERE id=:raw)
        """), {"raw": raw})
        line = str(conn.execute(text("""
            UPDATE receipt_table_lines SET line_role='product', inventory_eligible=1,
              matched_article_id=:aid, article_match_status=:status
            WHERE receipt_table_id=:rid RETURNING id
        """), {"aid": aid, "status": "matched" if aid else "unmatched", "rid": rid}).scalar_one())
        if keep_batch:
            conn.execute(text("UPDATE purchase_import_batches SET import_status='processed' WHERE id=:batch"),
                         {"batch": batch})
        else:
            conn.execute(text("DELETE FROM purchase_import_batches WHERE id=:batch"), {"batch": batch})
        return {"raw": raw, "rid": rid, "line": line, "batch": batch, "path": path, "day": day}

    def snapshot(owner):
        tables = ("raw_receipts", "receipt_tables", "inventory", "inventory_events",
                  "purchase_import_batches", "household_historical_auto_stock_baselines",
                  "household_historical_purchase_cadences", "household_articles")
        result = {table: conn.execute(text(
            f"SELECT to_jsonb(t)::text FROM {table} t WHERE household_id=:owner ORDER BY to_jsonb(t)::text"
        ), {"owner": owner}).scalars().all() for table in tables}
        result["lines"] = conn.execute(text("""
            SELECT to_jsonb(l)::text FROM receipt_table_lines l
            JOIN receipt_tables r ON r.id=l.receipt_table_id
            WHERE r.household_id=:owner ORDER BY to_jsonb(l)::text
        """), {"owner": owner}).scalars().all()
        return result

    def stock(owner, aid):
        return conn.execute(text("""
            SELECT aantal FROM inventory WHERE household_id=:owner AND household_article_id=:aid
        """), {"owner": owner, "aid": aid}).scalar_one()

    def cadence(owner, aid):
        return read_historical_household_purchase_cadence(
            conn, household_id=owner, household_article_id=aid)

    def archived(pair, owner):
        keeper, duplicate = sorted(pair, key=lambda x: x["raw"])
        rows = conn.execute(text("""
            SELECT rr.id,rr.duplicate_of_raw_receipt_id,rr.deleted_at,rt.workflow_state
            FROM raw_receipts rr JOIN receipt_tables rt ON rt.raw_receipt_id=rr.id
            WHERE rr.household_id=:owner AND rr.id IN (:keeper,:duplicate)
        """), {"owner": owner, "keeper": keeper["raw"], "duplicate": duplicate["raw"]}).mappings().all()
        by_id = {str(r["id"]): r for r in rows}
        assert by_id[keeper["raw"]]["deleted_at"] is None
        assert by_id[keeper["raw"]]["workflow_state"] == "active"
        assert str(by_id[duplicate["raw"]]["duplicate_of_raw_receipt_id"]) == keeper["raw"]
        assert by_id[duplicate["raw"]]["deleted_at"] is not None
        assert by_id[duplicate["raw"]]["workflow_state"] == "archived"
        for item in pair:
            assert item["path"].is_file()
            assert conn.execute(text("SELECT count(*) FROM receipt_table_lines WHERE id=:id"),
                                {"id": item["line"]}).scalar_one() == 1

    with TemporaryDirectory(prefix="pr742-ah-ci-") as directory:
        root = Path(directory)
        ctx = home()
        owner, _, _, cutoff = ctx
        aid = article(owner)
        pair = [receipt(ctx, root, "same-history", cutoff-timedelta(days=20), aid=aid)
                for _ in range(2)]
        receipt(ctx, root, "earlier-history", cutoff-timedelta(days=40), aid=aid)
        foreign = home()
        foreign_pair = [receipt(foreign, root, "same-history", cutoff-timedelta(days=20))
                        for _ in range(2)]
        protected = home()
        protected_pair = [receipt(protected, root, "protected-history", cutoff-timedelta(days=20))
                          for _ in range(2)]
        conn.execute(text("UPDATE receipt_table_lines SET corrected_quantity=2 WHERE id=:id"),
                     {"id": protected_pair[1]["line"]})
        assert refresh_automatic_historical_stock(conn, household_id=owner)["status"] == "applied"
        before = snapshot(owner)
        foreign_before = snapshot(foreign[0])
        protected_before = snapshot(protected[0])
        original_stock = stock(owner, aid)
        original_cadence = cadence(owner, aid)
        readiness = build_readonly_snapshot(conn, household_id=owner, roots=(root,))
        assert readiness["status"] == "read_only_incomplete"
        assert readiness["duplicate_groups"] == 1
        assert readiness["verified_external_receipt_count"] == 2
        assert readiness["safe_to_apply"] is False
        assert readiness["writes_receipts"] is False and readiness["writes_inventory"] is False
        assert any("historical_stock_or_cadence_dependencies" in item["blockers"]
                   for group in readiness["receipt_groups"] for item in group["observations"])
        assert snapshot(owner) == before, "AH reimport baseline wrote data"
        print("PR742_AH_POSTGRESQL_READONLY_REIMPORT_BASELINE_GREEN")
        plan = repair.build_repair_plan(conn, household_id=owner, roots=(root,))
        assert snapshot(owner) == before, "preview wrote data"
        assert len(plan["actions"]) == 1, plan
        assert plan["actions"][0]["historical_effect"] is not None, plan
        # Different source bytes, identical full JSON: historical replay counts both.
        assert original_stock == 3, original_stock
        assert original_cadence["purchase_day_count"] == 2, original_cadence
        try:
            repair.apply_repair_plan(engine, household_id=owner, roots=(root,),
                                     expected_plan_sha256="0"*64)
        except ValueError:
            pass
        else:
            raise AssertionError("stale plan was accepted")
        assert snapshot(owner) == before
        # Inject failure AFTER the actual archival and historical writes.
        real_effect = repair._apply_historical_effect
        def fail_after_write(*args, **kwargs):
            real_effect(*args, **kwargs)
            raise RuntimeError("CI rollback proof")
        with patch.object(repair, "_apply_historical_effect", side_effect=fail_after_write):
            try:
                repair.apply_repair_plan(engine, household_id=owner, roots=(root,),
                                         expected_plan_sha256=plan["plan_sha256"])
            except RuntimeError as exc:
                assert str(exc) == "CI rollback proof"
            else:
                raise AssertionError("injected failure did not propagate")
        assert snapshot(owner) == before, "partial historical write escaped rollback"
        result = repair.apply_repair_plan(engine, household_id=owner, roots=(root,),
                                          expected_plan_sha256=plan["plan_sha256"])
        assert result["archived_count"] == 1
        archived(pair, owner)
        assert stock(owner, aid) == 2
        assert cadence(owner, aid)["purchase_day_count"] == 2
        after = snapshot(owner)
        again = repair.build_repair_plan(conn, household_id=owner, roots=(root,))
        assert not again["actions"], again
        assert repair.apply_repair_plan(engine, household_id=owner, roots=(root,),
                                        expected_plan_sha256=again["plan_sha256"])["archived_count"] == 0
        assert snapshot(owner) == after
        assert not repair.build_repair_plan(conn, household_id=protected[0], roots=(root,))["actions"]
        assert snapshot(protected[0]) == protected_before
        assert snapshot(foreign[0]) == foreign_before
        print("PR742_AH_POSTGRESQL_HISTORICAL_REPAIR_GREEN")

        ctx = home()
        owner, _, _, cutoff = ctx
        aid = article(owner)
        pair = [receipt(ctx, root, "same-current", cutoff+timedelta(days=1),
                        aid=aid, approved=True, keep_batch=True) for _ in range(2)]
        later = receipt(ctx, root, "later-current", cutoff+timedelta(days=15),
                        aid=aid, approved=True, keep_batch=True)
        for index, item in enumerate(sorted(pair, key=lambda x: x["rid"])+[later]):
            apply_inventory_purchase_by_identity(conn, household_id=owner,
                household_article_id=aid, quantity=1, space_id=None, sublocation_id=None)
            conn.execute(text("""
                INSERT INTO inventory_events (
                  id,household_id,article_id,household_article_id,article_name,
                  event_type,quantity,old_quantity,new_quantity,source,source_reference,
                  source_line_id,purchase_date,effective_at,recorded_at,
                  effective_at_precision,event_priority,created_at
                ) VALUES (:id,:owner,:aid,:aid,'CI AH duplicate proof','purchase',1,:old,:new,
                    'store_import',:ref,:line,:day,:moment,CURRENT_TIMESTAMP,'date',10,CURRENT_TIMESTAMP)
            """), {"id": new_id(), "owner": owner, "aid": aid, "old": index, "new": index+1,
                   "ref": "receipt:"+item["rid"], "line": item["line"],
                   "day": item["day"].isoformat(), "moment": item["day"].isoformat()+"T00:00:00+00:00"})
        # The inventory writer reconciles against events already present at
        # invocation time. Our synthetic fixture inserts its event afterward;
        # reconcile the complete ledger before testing the repair, just as
        # the production temporal projection does.
        from app.services.temporal_inventory_service import reconcile_inventory_total
        projection = reconcile_inventory_total(conn, household_id=owner,
                                               household_article_id=aid)
        assert projection["event_count"] == 3, projection
        assert projection["current_quantity"] == 3, projection
        assert stock(owner, aid) == 3, projection
        before = snapshot(owner)
        plan = repair.build_current_repair_plan(conn, household_id=owner, roots=(root,))
        assert snapshot(owner) == before
        assert plan["action"] is not None, plan
        from decimal import Decimal
        assert Decimal(plan["action"]["changes"][0]["after"]) == 2, plan
        real_remove = __import__("app.services.receipt_inventory_lifecycle_service",
                                 fromlist=["remove_receipt_inventory_events"])
        original = real_remove.remove_receipt_inventory_events
        def fail_after_remove(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("CI current rollback proof")
        with patch.object(real_remove, "remove_receipt_inventory_events", side_effect=fail_after_remove):
            try:
                repair.apply_current_repair_plan(engine, household_id=owner, roots=(root,),
                                                 expected_plan_sha256=plan["plan_sha256"])
            except RuntimeError as exc:
                assert str(exc) == "CI current rollback proof"
            else:
                raise AssertionError("current rollback not exercised")
        assert snapshot(owner) == before
        result = repair.apply_current_repair_plan(engine, household_id=owner, roots=(root,),
                                                  expected_plan_sha256=plan["plan_sha256"])
        assert result["archived_count"] == result["removed_event_count"] == 1
        archived(pair, owner)
        assert stock(owner, aid) == 2
        assert cadence(owner, aid)["purchase_day_count"] == 2
        assert cadence(owner, aid)["average_repurchase_interval_days"] == 14
        assert conn.execute(text("""
            SELECT count(*) FROM inventory_events WHERE household_id=:owner AND source_line_id=:line
        """), {"owner": owner, "line": later["line"]}).scalar_one() == 1
        after = snapshot(owner)
        again = repair.build_current_repair_plan(conn, household_id=owner, roots=(root,))
        assert again["action"] is None
        assert repair.apply_current_repair_plan(engine, household_id=owner, roots=(root,),
                                                expected_plan_sha256=again["plan_sha256"])["archived_count"] == 0
        assert snapshot(owner) == after
        assert snapshot(foreign[0]) == foreign_before
        print("PR742_AH_POSTGRESQL_CURRENT_REPAIR_GREEN")

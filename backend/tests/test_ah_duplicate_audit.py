"""Pure read-only duplicate classification; no deletion or mutation."""
import hashlib
import json

from app.maintenance.ah_duplicate_audit import audit


class FakeConn:
    def __init__(self, rows, evidence=()):
        self.rows = rows
        self.evidence = evidence
    def execute(self, query, params):
        assert str(query).lstrip().startswith("SELECT")
        assert params["owner"] == "household"
        self.selected = self.evidence if "e.source_line_id=rtl.id" in str(query) else self.rows
        return self
    def mappings(self):
        return self
    def all(self):
        return self.selected


def row(tmp_path, name, external, *, approved=False, total="2.00"):
    path = tmp_path / (name + ".json")
    raw = json.dumps({"provider": "ah", "external_receipt_id": external,
                      "receipt": {"products": [], "totalAmount": 2}}).encode()
    path.write_bytes(raw)
    return {
        "raw_id": name, "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest(),
        "original_filename": "ah-collision.inhuis-receipt.json",
        "receipt_id": "table-" + name, "parse_status": "review_needed",
        "workflow_state": "active", "approved_at": "2026-01-03" if approved else None,
        "purchase_at": "2026-01-02T10:00", "total_amount": total, "discount_total": 0,
        "protected_lines": 1 if approved else 0,
        "matched_lines": 1 if approved else 0, "inventory_candidates": 1,
    }


def test_only_same_verified_external_identity_counts_as_exact_duplicate(tmp_path):
    a = row(tmp_path, "one", "AH-100", approved=True)
    b = row(tmp_path, "two", "AH-100", total="3.00")
    different = row(tmp_path, "three", "AH-200")
    result = audit(FakeConn([a, b, different]), household_id="household", roots=(tmp_path,))
    assert result["exact_duplicate_groups"] == 1
    assert result["extra_records_in_exact_groups"] == 1
    assert result["filename_collisions_with_different_identities"] == 1
    group = result["exact_duplicates"][0]
    assert group["external_receipt_id"] == "AH-100"
    assert group["conflicting_totals"] is True
    assert group["protected_user_data"] is True
    assert group["safe_survivor"] is None
    assert result["safe_to_auto_merge"] is False
    assert result["writes_receipts"] is False and result["writes_inventory"] is False


def test_corrupt_source_does_not_block_report_on_other_exact_duplicates(tmp_path):
    corrupt = row(tmp_path, "corrupt", "AH-100")
    (tmp_path / "corrupt.json").write_text("damaged")
    a = row(tmp_path, "one", "AH-100")
    b = row(tmp_path, "two", "AH-100")
    result = audit(FakeConn([corrupt, a, b]), household_id="household", roots=(tmp_path,))
    assert result["unverified_source_counts"]["source_hash_mismatch"] == 1
    assert result["exact_duplicate_groups"] == 1
    assert result["sources_with_verified_identity"] == 2


def test_audit_query_uses_integer_inventory_flag_and_boolean_validation():
    from app.maintenance.ah_duplicate_audit import _AH_SOURCES
    # PostgreSQL migration converts is_validated/is_deleted to boolean,
    # but inventory_eligible remains an integer (receipt persistence writes 0/1).
    assert "rtl.inventory_eligible=1" in _AH_SOURCES
    assert "rtl.inventory_eligible=TRUE" not in _AH_SOURCES
    assert "COALESCE(rtl.is_validated,FALSE)=TRUE" in _AH_SOURCES
    assert "COALESCE(rtl.is_deleted,FALSE)=FALSE" in _AH_SOURCES


def test_duplicate_stock_evidence_distinguishes_direct_events_and_indirect_cadence(tmp_path):
    a = row(tmp_path, "one", "AH-100")
    b = row(tmp_path, "two", "AH-100")
    def evidence(receipt, event, role="product"):
        return {"receipt_id": receipt, "line_id": "line-"+receipt,
                "line_role": role, "inventory_eligible": int(role == "product"),
                "household_article_id": "article", "event_id": event,
                "event_type": "purchase", "baseline_article_id": "article",
                "cadence_article_id": "article"}
    result = audit(FakeConn([a,b], [evidence("table-one", "event-a"),
                                    evidence("table-one", "event-a"),
                                    evidence("table-two", "event-b", "financial")]),
                   household_id="household", roots=(tmp_path,))
    group = result["exact_duplicates"][0]
    assert group["linked_inventory_event_count"] == 2
    assert group["receipts_with_linked_events"] == 2
    assert group["linked_financial_event_count"] == 1
    assert group["related_purchase_cadence_count"] == 1
    assert group["related_historical_baseline_count"] == 1
    assert group["safe_to_reverse"] is False
    assert group["actual_stock_effect"] == "linked_events_present_net_effect_unproven"
    assert result["writes_inventory"] is False


def test_no_direct_events_does_not_prove_no_stock_or_prediction_effect(tmp_path):
    result = audit(FakeConn([row(tmp_path,"one","AH-100"), row(tmp_path,"two","AH-100")]),
                   household_id="household", roots=(tmp_path,))
    group = result["exact_duplicates"][0]
    assert group["linked_inventory_event_count"] == 0
    assert group["actual_stock_effect"] == "no_direct_line_events_found_indirect_effect_unproven"
    assert group["safe_to_reverse"] is False


def test_historical_alternatives_reuse_canonical_replay_without_choosing_survivor(monkeypatch, tmp_path):
    from app.services import historical_household_stock_source as source
    calls = []
    def replay(conn, *, household_id, diagnostic_exclusions=frozenset()):
        assert household_id == "household"
        calls.append(diagnostic_exclusions)
        qty = 2 if not diagnostic_exclusions else 1
        return {"status": "calculated", "quantities": {"article": qty},
                "purchase_days_by_article": {"article": ["2026-01-02"]},
                "purchase_cadences": {}, "source_line_count": qty}
    monkeypatch.setattr(source, "_load_automatic_historical_stock", replay)
    result = audit(FakeConn([row(tmp_path, "one", "AH-100"), row(tmp_path, "two", "AH-100")]),
                   household_id="household", roots=(tmp_path,), compare_history=True)
    comparison = result["historical_comparison"]
    assert calls == [frozenset(), frozenset({"table-one"}), frozenset({"table-two"})]
    assert comparison["status"] == "calculated_historical_alternatives"
    assert comparison["safe_to_apply"] is False
    assert comparison["current_stock_effect_proven"] is False
    assert comparison["scenarios"][0]["changes"][0]["opening_quantity_after"] == 1
    assert result["exact_duplicates"][0]["safe_survivor"] is None


def test_historical_comparison_blocks_incomplete_identity_evidence():
    from app.maintenance.ah_duplicate_audit import _compare_historical_scenarios
    group = {"records": [
        {"receipt_table_id": "a", "archived_or_deleted": False, "workflow_state": "active"},
        {"receipt_table_id": "b", "archived_or_deleted": False, "workflow_state": "active"},
    ]}
    result = _compare_historical_scenarios(None, "household", [group], {"source_hash_mismatch": 1})
    assert result["status"] == "blocked_incomplete_identity_evidence"
    assert result["writes_inventory"] is False


def test_current_ledger_preserves_later_purchases_and_consumption():
    from app.maintenance.ah_duplicate_audit import _compare_current_ledger
    events = [
        {"id":"base","event_type":"baseline","source":"historical_auto_stock","quantity":4,"stored_old":0,"stored_new":4},
        {"id":"duplicate","event_type":"purchase","quantity":2,"stored_old":4,"stored_new":6},
        {"id":"later","event_type":"purchase","quantity":3,"stored_old":6,"stored_new":9},
        {"id":"used","event_type":"consume","quantity":1,"stored_old":9,"stored_new":8},
        {"id":"correction","event_type":"adjustment","quantity":-1,"stored_old":8,"stored_new":7},
    ]
    result = _compare_current_ledger(events, baseline_before=4, baseline_after=3,
                                     excluded_ids={"duplicate"})
    assert result["status"] == "conditional_signed_replay"
    assert result["before"] == "7"
    assert result["after"] == "4"
    assert result["preserved_event_count"] == 3
    assert result["safe_to_apply"] is False
    events[-1]["stored_old"] = 99
    assert _compare_current_ledger(events, baseline_before=4, baseline_after=3,
                                   excluded_ids={"duplicate"})["status"] == "blocked_incomplete_ledger"


def test_current_ledger_does_not_assume_manual_absolute_correction_is_delta():
    from app.maintenance.ah_duplicate_audit import _compare_current_ledger
    result = _compare_current_ledger([{"id":"manual","event_type":"manual_adjustment","quantity":2}],
                                    baseline_before=4, baseline_after=3, excluded_ids=set())
    assert result["status"] == "blocked_unknown_or_manual_event"


def test_repair_eligibility_rejects_protected_or_different_sources():
    from app.maintenance.ah_duplicate_repair import _eligible_group
    records = [{"raw_receipt_id": rid, "receipt_table_id": rid+"-table",
                "archived_or_deleted": False, "workflow_state": "active",
                "source_pdf": "missing", "parse_status": "parsed"} for rid in ("b","a")]
    group = {"records": records, "conflicting_source_payloads": False,
             "conflicting_totals": False, "conflicting_purchase_dates": False,
             "protected_user_data": False, "article_matches_exist": False,
             "linked_inventory_event_count": 0}
    assert [r["raw_receipt_id"] for r in _eligible_group(group)] == ["a","b"]
    for field in ("conflicting_source_payloads","protected_user_data","article_matches_exist","linked_inventory_event_count"):
        assert _eligible_group({**group, field: True}) is None
    records[0]["source_pdf"] = "verified_sha256"
    assert _eligible_group(group) is None


def test_repair_plan_changed_blocks_before_archive(monkeypatch):
    from app.maintenance import ah_duplicate_repair as repair
    from contextlib import contextmanager
    from types import SimpleNamespace
    import pytest
    class Conn:
        def exec_driver_sql(self, sql):
            assert "NOWAIT" in sql
    class Engine:
        dialect = SimpleNamespace(name="postgresql")
        @contextmanager
        def begin(self):
            yield Conn()
    monkeypatch.setattr(repair, "build_repair_plan", lambda *a, **k: {"plan_sha256":"b"*64})
    monkeypatch.setattr(repair, "archive_verified_duplicate_pair", lambda *a, **k: pytest.fail("stale plan wrote"))
    with pytest.raises(ValueError, match="gewijzigd"):
        repair.apply_repair_plan(Engine(), household_id="home", roots=(), expected_plan_sha256="a"*64)


def test_historical_repair_does_not_admit_direct_inventory_events():
    from app.maintenance.ah_duplicate_repair import _eligible_group
    records = [{"raw_receipt_id": rid, "receipt_table_id": rid+"-table",
                "archived_or_deleted": False, "workflow_state": "active",
                "source_pdf": "missing", "parse_status": "parsed"} for rid in ("a","b")]
    group = {"records": records, "conflicting_source_payloads": False,
             "conflicting_totals": False, "conflicting_purchase_dates": False,
             "protected_user_data": False, "article_matches_exist": True,
             "linked_inventory_event_count": 0}
    assert _eligible_group(group) is None
    assert _eligible_group(group, historical=True) is not None
    group["linked_inventory_event_count"] = 1
    assert _eligible_group(group, historical=True) is None


def test_current_repair_pure_purchase_ledger_and_later_purchase():
    from app.maintenance.ah_duplicate_repair import _pure_purchase_projection
    events = [{"id":str(i),"event_type":"purchase","quantity":2,"stored_old":i*2,
               "stored_new":i*2+2,"location_id":None} for i in range(3)]
    assert _pure_purchase_projection(events, {"1"}, 6) == {"before":"6","after":"4"}
    assert _pure_purchase_projection(events, {"1"}, 7) is None
    events[2]["event_type"]="consume"
    assert _pure_purchase_projection(events, {"1"}, 6) is None
    events[2]["event_type"]="manual_adjustment"
    assert _pure_purchase_projection(events, {"1"}, 6) is None


def test_automatic_day_projection_preserves_proven_surviving_deduction():
    from app.maintenance.ah_duplicate_repair import _automatic_day_projection
    def event(id, day, kind, qty, old, ref):
        return {"id":id,"purchase_date":day,"event_type":kind,"quantity":qty,
                "stored_old":old,"stored_new":old+qty,"location_id":None,
                "source":"store_import" if kind=="purchase" else "auto_repurchase",
                "source_reference":ref,"source_line_id":ref}
    events = [
        event("initial","2026-01-01","purchase",2,0,"initial"),
        event("keep","2026-01-02","purchase",3,2,"keep"),
        event("deduct","2026-01-02","auto_repurchase",-2,5,"keep"),
        event("duplicate","2026-01-02","purchase",3,3,"duplicate"),
    ]
    assert _automatic_day_projection(events, {"duplicate"}, 6) == {"before":"6","after":"3"}
    # A later deduction may depend on the duplicated quantity. No speculative fix.
    events.extend([event("later","2026-01-03","purchase",6,6,"later"),
                   event("later-deduction","2026-01-03","auto_repurchase",-6,12,"later")])
    assert _automatic_day_projection(events, {"duplicate"}, 6) is None


def test_automatic_day_projection_blocks_unlinked_deduction():
    from app.maintenance.ah_duplicate_repair import _automatic_day_projection
    events = [{"id":"a","event_type":"purchase","quantity":2,"purchase_date":"2026-01-01",
               "source":"store_import","source_reference":"a","source_line_id":"a",
               "stored_old":0,"stored_new":2,"location_id":None},
              {"id":"b","event_type":"auto_repurchase","quantity":-1,"purchase_date":"2026-01-01",
               "source":"auto_repurchase","source_reference":"b","source_line_id":"b",
               "stored_old":2,"stored_new":1,"location_id":None}]
    assert _automatic_day_projection(events, {"a"}, 1) is None


def test_operator_requires_explicit_regular_household_and_exact_apply_digest():
    from app.maintenance.ah_duplicate_repair import _parse_operator_args
    import pytest
    args = _parse_operator_args(["--household-id","home","--mode","historical"])
    assert args.apply_plan_sha256 is None
    for extra in (["--household-id","0","--mode","historical"],
                  ["--household-id","home","--mode","current","--apply-plan-sha256","bad"]):
        with pytest.raises(SystemExit):
            _parse_operator_args(extra)


def test_operator_preview_is_read_only_and_never_admits_writer(monkeypatch):
    from app.maintenance import ah_duplicate_repair as repair
    from app.maintenance import pr732_independent_stock_audit as stock
    from app.services import maintenance_postgres_admission as admission
    from contextlib import contextmanager
    from types import SimpleNamespace
    import pytest
    class Conn:
        def exec_driver_sql(self, sql):
            assert sql.endswith("READ ONLY")
    class Engine:
        dialect = SimpleNamespace(name="postgresql")
        @contextmanager
        def connect(self):
            yield Conn()
    monkeypatch.setattr(stock, "list_audit_households", lambda conn: [{"id":"home"}])
    monkeypatch.setattr(repair, "build_repair_plan", lambda conn, **kw: {"plan_sha256":"a"*64})
    monkeypatch.setattr(admission, "admit_operation", lambda *a, **k: pytest.fail("preview admitted writer"))
    monkeypatch.setattr(repair, "apply_repair_plan", lambda *a, **k: pytest.fail("preview mutated data"))
    args = repair._parse_operator_args(["--household-id","home","--mode","historical"])
    assert repair._operator_run(Engine(), args, ())["status"] == "preview_only"


def test_full_json_equality_ignores_only_serialization(tmp_path):
    a = row(tmp_path, "one", "AH-100")
    b = row(tmp_path, "two", "AH-100")
    path = tmp_path / "two.json"
    def replace_bytes(raw):
        path.write_bytes(raw)
        b["sha256_hash"] = hashlib.sha256(raw).hexdigest()
    replace_bytes(json.dumps(json.loads(path.read_bytes()), indent=2, sort_keys=True).encode())
    group = audit(FakeConn([a,b]), household_id="household", roots=(tmp_path,))["exact_duplicates"][0]
    assert a["sha256_hash"] != b["sha256_hash"]
    assert group["conflicting_source_payloads"] is False
    payload = json.loads(path.read_bytes())
    payload["receipt"]["totalAmount"] = 3
    replace_bytes(json.dumps(payload).encode())
    group = audit(FakeConn([a,b]), household_id="household", roots=(tmp_path,))["exact_duplicates"][0]
    assert group["conflicting_source_payloads"] is True
    replace_bytes(b'{"provider":"ah","provider":"ah","external_receipt_id":"AH-100","receipt":{}}')
    report = audit(FakeConn([a,b]), household_id="household", roots=(tmp_path,))
    assert report["unverified_source_counts"]["invalid_source_json"] == 1

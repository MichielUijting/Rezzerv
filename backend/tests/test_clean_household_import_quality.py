from copy import deepcopy
import pytest
from app.maintenance.clean_household_import_quality import compare, digest, stage_result


def evidence(stage, counts=None):
    result={"schema":1,"household_id":"house-a","stage":stage,
            "stage_result":"clean_observed" if stage=="M0" else "observations_only",
            "counts":counts or {"receipts":0,"articles":0},
            "receipt_fingerprints":[],"stock_fingerprint":"stock"}
    result["snapshot_sha256"]=digest(result)
    return result


def test_clean_is_not_assumed():
    assert stage_result("M0",{"receipts":0,"articles":0})=="clean_observed"
    assert stage_result("M0",{"receipts":0,"articles":1})=="not_clean"
    assert stage_result("M0",{})=="not_clean"


def test_next_stage_requires_previous():
    with pytest.raises(ValueError):
        stage_result("M1",{"receipts":1})


def test_compare_delta():
    old=evidence("M0")
    new=evidence("M1",{"receipts":2,"articles":3})
    assert compare(old,new)["count_delta"]=={"receipts":2,"articles":3}


@pytest.mark.parametrize("change",["owner","stage","digest","dirty"])
def test_fail_closed(change):
    old,new=evidence("M0"),evidence("M1")
    if change=="owner":
        new["household_id"]="house-b"
    elif change=="stage":
        new["stage"]="M3"
    elif change=="digest":
        old["counts"]["receipts"]=7
    else:
        old["stage_result"]="not_clean"
        old["snapshot_sha256"]=digest({k:v for k,v in old.items() if k!="snapshot_sha256"})
    with pytest.raises(ValueError):
        compare(old,new)


def test_repeat_requires_stock_and_receipt_facts_not_just_counts():
    old,new=evidence("M3"),evidence("M4")
    assert compare(old,new)["repeat_unchanged"] is True
    new["stock_fingerprint"]="changed"
    assert compare(old,new)["repeat_unchanged"] is False
    new["stock_fingerprint"]="stock"
    new["receipt_fingerprints"]=["changed"]
    assert compare(old,new)["repeat_unchanged"] is False

def chained_evidence(previous, stage, counts=None):
    current = evidence(stage, counts)
    current["comparison"] = compare(previous, current)
    current["snapshot_sha256"] = digest({k:v for k,v in current.items() if k != "snapshot_sha256"})
    return current


def test_missing_m1_remains_unproven_through_m4():
    # Keep collecting observations without interrupting the automatic browser
    # transition. Missing required evidence is never silently accepted later.
    m0 = evidence("M0")
    m2 = chained_evidence(m0, "M2")
    m3 = chained_evidence(m2, "M3")
    m4 = chained_evidence(m3, "M4")
    assert m2["comparison"]["m1_not_separately_observed"] is True
    assert m4["comparison"]["missing_required_stages"] == ["M1"]
    assert m4["comparison"]["all_required_measurements_observed"] is False
    assert m4["comparison"]["repeat_business_facts_unchanged"] is True


def test_all_five_observations_are_traced_to_previous_snapshot():
    previous = evidence("M0")
    for stage in ("M1", "M2", "M3", "M4"):
        current = chained_evidence(previous, stage)
        assert current["comparison"]["previous_snapshot_sha256"] == previous["snapshot_sha256"]
        assert current["comparison"]["missing_required_stages"] == []
        previous = current
    assert previous["comparison"]["observed_stages"] == ["M0", "M1", "M2", "M3", "M4"]
    assert previous["comparison"]["all_required_measurements_observed"] is True


def test_resync_bookkeeping_is_not_a_physical_change():
    old = evidence("M3", {"receipts": 2, "articles": 3, "queue_items": 2, "personal_runs": 1})
    new = evidence("M4", {"receipts": 2, "articles": 3, "queue_items": 4, "personal_runs": 2})
    result = compare(old, new)
    assert result["repeat_unchanged"] is False
    assert result["repeat_business_facts_unchanged"] is True
    assert result["sync_bookkeeping_count_delta"] == {"queue_items": 2, "personal_runs": 1}
    new["counts"]["articles"] += 1
    assert compare(old, new)["repeat_business_facts_unchanged"] is False
    new["counts"]["articles"] -= 1
    new["stock_fingerprint"] = "changed"
    assert compare(old, new)["repeat_business_facts_unchanged"] is False

def test_source_replay_detects_missing_product_and_total():
    import hashlib,json
    from app.maintenance.clean_household_import_quality import compare_source
    raw=json.dumps({"provider":"ah","external_receipt_id":"synthetic",
        "receipt":{"purchaseAt":"2026-01-01T10:00:00","totalAmount":"2.00",
        "items":[{"name":"Test","quantity":1,"unitPrice":"2.00","totalPrice":"2.00"}]}}).encode()
    row={"sha256_hash":hashlib.sha256(raw).hexdigest(),"total_amount":9,"discount_total":None}
    result=compare_source(raw,row,[],"ah")
    assert result["status"]=="review_difference",result
    assert "total_amount" in result["differences"]
    assert "product_facts" in result["differences"]
    row["sha256_hash"]="wrong"
    assert compare_source(raw,row,[],"ah")["status"]=="not_proven"


def test_correction_fields_do_not_assert_manual_provenance():
    from app.maintenance.clean_household_import_quality import correction_field_evidence
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label

    # Derive a matching example from the existing supported suffix contract.
    raw = "Appels 2,49 A"
    normalized, _, _, _ = clean_lidl_transaction_label(raw)
    assert normalized == "Appels"
    result = correction_field_evidence([
        {"raw_label": raw, "corrected_raw_label": normalized},
        {"raw_label": raw, "corrected_raw_label": normalized, "corrected_quantity": 2},
        {"raw_label": raw, "corrected_raw_label": "Andere naam"},
        {"raw_label": raw, "corrected_raw_label": normalized, "is_deleted": True},
        {"raw_label": raw},
    ], "lidl")
    assert result["populated_lines"] == 3
    assert result["field_counts"] == {"corrected_raw_label": 3, "corrected_quantity": 1,
                                      "corrected_unit": 0, "corrected_line_total": 0}
    assert result["lidl_label_only_consistent_with_historical_normalization"] == 1
    assert result["other_populated_lines"] == 2
    assert result["correction_origin_proven"] is False
    assert correction_field_evidence([{"raw_label": raw, "corrected_raw_label": normalized}],
                                     "ah")["other_populated_lines"] == 1


def test_independent_stock_evidence_missing_cutover_is_not_proof(monkeypatch):
    from app.maintenance.clean_household_import_quality import independent_stock_evidence
    from app.services import receipt_historical_import_policy as policy
    monkeypatch.setattr(policy, "read_household_cutover", lambda conn, owner: None)
    assert independent_stock_evidence(None, household_id="home", roots=()) == {
        "status": "NOT_PROVEN_NO_HISTORICAL_CUTOVER"
    }


def test_independent_stock_evidence_rejects_other_household(monkeypatch):
    from app.maintenance.clean_household_import_quality import independent_stock_evidence
    from app.maintenance import pr732_independent_stock_audit as stock_audit
    from app.services import receipt_historical_import_policy as policy
    monkeypatch.setattr(policy, "read_household_cutover", lambda conn, owner: "2026-12-09")
    monkeypatch.setattr(stock_audit, "audit", lambda *args, **kwargs: {"household_id": "other"})
    with pytest.raises(ValueError, match="household mismatch"):
        independent_stock_evidence(None, household_id="home", roots=())


@pytest.mark.parametrize("later_data,accounts,state,sync,expected", [
    (True, [], {}, False, "missed"),
    (False, [], {}, False, False),
    (False, [{"user_id": "one"}, {"user_id": "two"}], {}, False, "missed"),
    (False, [{"user_id": "one"}], {"personal": True, "results": {"ah": "failed"}}, False, False),
    (False, [{"user_id": "one"}], {"personal": True, "results": {"ah": "success"}}, False, False),
    (False, [{"user_id": "one"}], {"personal": True, "results": {"ah": "success"}}, True, True),
])
def test_m1_requires_confirmed_personal_ah_only(monkeypatch, later_data, accounts, state, sync, expected):
    from app.maintenance import clean_household_import_quality as quality
    from app.services import store_onboarding_progress_service as onboarding
    class Result:
        def scalar_one(self):
            return later_data
    class Connection:
        def execute(self, query, params):
            assert params == {"owner": "home"}
            return Result()
    monkeypatch.setattr(quality, "_rows", lambda conn, query, owner: accounts)
    monkeypatch.setattr(onboarding, "read_store_onboarding", lambda *a, **k: state)
    monkeypatch.setattr(onboarding, "personal_ah_sync_confirmed", lambda *a: sync)
    if expected == "missed":
        with pytest.raises(quality.M1NotObserved):
            quality.m1_window(Connection(), "home")
    else:
        assert quality.m1_window(Connection(), "home") is expected


def test_m1_watch_rejects_nonclean_or_changed_m0_before_opening_database():
    from app.maintenance.clean_household_import_quality import watch_m1
    old = evidence("M0")
    old["counts"]["receipts"] = 1
    with pytest.raises(ValueError, match="Verified clean M0"):
        watch_m1(None, previous=old, roots=())

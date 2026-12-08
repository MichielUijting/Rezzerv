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

def test_m1_is_optional_when_automatic_onboarding_continues():
    assert compare(evidence("M0"),evidence("M2"))["m1_not_separately_observed"] is True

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

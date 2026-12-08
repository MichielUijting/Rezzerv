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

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


def test_stock_component_fingerprints_localize_same_count_changes():
    from app.maintenance.clean_household_import_quality import stock_component_fingerprints

    stock = {
        "inventory": sorted([digest({"quantity": 1}), digest({"quantity": 2})]),
        "household_articles": [digest({"updated_at": "before"})],
        "loyalty_stamp_transactions": [],
    }
    legacy = digest(stock)
    before = stock_component_fingerprints(stock)
    assert digest(stock) == legacy
    assert before["inventory"] == {
        "row_count": 2, "sha256": digest(stock["inventory"]),
    }
    assert before["loyalty_stamp_transactions"] == {
        "row_count": 0, "sha256": digest([]),
    }
    after_stock = deepcopy(stock)
    after_stock["household_articles"] = [digest({"updated_at": "after"})]
    after = stock_component_fingerprints(after_stock)
    assert digest(after_stock) != legacy
    assert before["inventory"] == after["inventory"]
    assert before["loyalty_stamp_transactions"] == after["loyalty_stamp_transactions"]
    assert before["household_articles"]["row_count"] == after["household_articles"]["row_count"]
    assert before["household_articles"]["sha256"] != after["household_articles"]["sha256"]
    assert all(set(component) == {"row_count", "sha256"} for component in before.values())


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
    (False, [{"user_id": "one"}], {"personal": True, "results": {"ah": "partial"}}, {"status": "partial", "found": 431, "failed": 8}, True),
    (False, [{"user_id": "one"}], {"personal": True, "results": {"ah": "partial"}}, True, False),
    (False, [{"user_id": "one"}], {"personal": True, "results": {"ah": "partial"}}, {"status": "partial", "found": 8, "failed": 8}, False),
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
    monkeypatch.setattr(onboarding, "personal_ah_sync_proof", lambda *a: sync if isinstance(sync, dict) else ({"status": "success"} if sync else None))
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


def _practice_member(role, key, *, stage="M2"):
    providers = ["ah", "jumbo", "lidl"]
    results = {} if stage == "M0" else {"ah": "success"} if stage == "M1" else dict.fromkeys(providers, "success")
    return {"role": role, "membership_key": key, "ah_sync_confirmed": stage != "M0",
            "ah_initial_history_proof": None if stage == "M0" else {"status": "success"},
            "onboarding": {"available": True, "personal": True, "pending": stage in {"M0", "M1"},
                           "selected": [] if stage == "M0" else providers, "results": results}}


def _practice_personal(stage="M2"):
    if stage == "M0":
        return {}
    result = {"ah": {"latest_outcome": {"status": "completed", "receipts_failed": 0}}}
    if stage != "M1":
        result.update({provider: {"available": True, "scan_complete": True, "queue_completed": True,
                                  "processed": 2, "total": 2, "review_required": 0}
                       for provider in ("jumbo", "lidl")})
    return result


def test_practice_checkpoints_require_the_same_admin_and_own_store_proof():
    from app.maintenance.clean_household_import_quality import practice_onboarding_evidence as check
    m0 = check("M0", {"a": _practice_member("household.admin", "ma", stage="M0")}, {}, [], {})
    assert m0["stage_requirements_observed"]
    m1 = check("M1", {"a": _practice_member("household.admin", "ma", stage="M1")},
               {"a": _practice_personal("M1")}, [], {}, {"onboarding_evidence": m0})
    assert m1["stage_requirements_observed"]
    m2 = check("M2", {"a": _practice_member("household.admin", "ma")},
               {"a": _practice_personal()}, [], {}, {"onboarding_evidence": m1})
    assert m2["stage_requirements_observed"]
    members = {"a": _practice_member("household.admin", "ma"), "b": _practice_member("household.member", "mb")}
    personal = {"a": _practice_personal(), "b": _practice_personal()}
    m3 = check("M3", members, personal, [["a", "b"]], {}, {"onboarding_evidence": m2})
    assert m3["stage_requirements_observed"]
    assert m3["distinct_external_store_accounts_proven"] is False
    m4 = check("M4", members, personal, [["a", "b"]], {}, {"onboarding_evidence": m3})
    assert m4["stage_requirements_observed"]
    assert m4["repeat_sync_execution_proven"] is False
    # The second member cannot borrow the administrator's import evidence.
    missing = check("M3", members, {"a": personal["a"]}, [["a", "b"]], {}, {"onboarding_evidence": m2})
    assert not missing["stage_requirements_observed"]
    assert "personal_ah_sync_not_proven" in missing["issues"]
    assert "personal_jumbo_history_not_proven" in missing["issues"]
    assert "personal_lidl_history_not_proven" in missing["issues"]


def test_practice_checkpoint_detects_changed_membership_invitation_and_partial_import():
    from app.maintenance.clean_household_import_quality import practice_onboarding_evidence as check
    prior = {"onboarding_evidence": {"admin_key": "a", "members": {"a": _practice_member("household.admin", "old")}}}
    members = {"a": _practice_member("household.admin", "new"), "b": _practice_member("household.member", "mb")}
    personal = {"a": _practice_personal(), "b": _practice_personal()}
    personal["b"]["lidl"]["queue_completed"] = False
    personal["b"]["ah"]["latest_outcome"]["receipts_failed"] = 1
    result = check("M3", members, personal, [], {"ah": {}}, prior)
    assert not result["stage_requirements_observed"]
    assert set(result["issues"]) >= {"first_admin_identity_changed_or_unproven", "invitation_acceptance_not_proven",
                                     "personal_lidl_history_not_proven", "personal_ah_outcome_not_cleanly_observed",
                                     "legacy_household_store_scope_present"}


def test_missing_stage_requirement_is_not_erased_by_later_success():
    previous = evidence("M0")
    previous["onboarding_evidence"] = {"stage_requirements_observed": True}
    previous["snapshot_sha256"] = digest({k: v for k, v in previous.items() if k != "snapshot_sha256"})
    for stage in ("M1", "M2", "M3", "M4"):
        current = evidence(stage)
        current["onboarding_evidence"] = {"stage_requirements_observed": stage != "M2"}
        current["comparison"] = compare(previous, current)
        current["snapshot_sha256"] = digest({k: v for k, v in current.items() if k != "snapshot_sha256"})
        previous = current
    assert previous["comparison"]["all_required_measurements_observed"]
    assert not previous["comparison"]["all_onboarding_measurement_requirements_observed"]
    assert previous["comparison"]["stage_requirement_results"]["M2"] is False


def test_database_context_change_blocks_comparison():
    old, new = evidence("M0"), evidence("M1")
    old["database_context"] = {"logical_database_key": "first"}
    old["snapshot_sha256"] = digest({k: v for k, v in old.items() if k != "snapshot_sha256"})
    new["database_context"] = {"logical_database_key": "other"}
    with pytest.raises(ValueError, match="different logical database"):
        compare(old, new)


def test_m1_is_not_invalidated_by_automatic_jumbo_opening():
    from app.maintenance.clean_household_import_quality import practice_onboarding_evidence as check
    m0 = check("M0", {"a": _practice_member("household.admin", "ma", stage="M0")}, {}, [], {})
    members = {"a": _practice_member("household.admin", "ma", stage="M1")}
    personal = {"a": _practice_personal("M1")}
    personal["a"]["jumbo"] = {"available": True, "scan_complete": False, "total": 0,
                               "processed": 0, "review_required": 0, "queue_completed": False}
    assert check("M1", members, personal, [], {}, {"onboarding_evidence": m0})["stage_requirements_observed"]
    personal["a"]["jumbo"]["scan_complete"] = True
    result = check("M1", members, personal, [], {}, {"onboarding_evidence": m0})
    assert "later_store_history_already_present" in result["issues"]


def test_practice_defaults_read_actual_settings_without_writers(monkeypatch):
    from datetime import date
    from types import SimpleNamespace
    from app.maintenance import clean_household_import_quality as quality
    from app.services import household_onboarding_service as onboarding
    from app.services import household_product_configuration_service as configuration
    from app.services import receipt_historical_import_policy as history
    monkeypatch.setattr(onboarding, "resolve_household_onboarding_state",
                        lambda *a: SimpleNamespace(onboarding_status="completed", primary_use_case="wat_inhuis"))
    monkeypatch.setattr(configuration, "resolve_household_product_configuration",
                        lambda *a: SimpleNamespace(inventory_tracking_level="quantity", location_tracking_level="none",
                                                   receipt_processing_enabled=True, almost_out_enabled=True,
                                                   shopping_enabled=True))
    monkeypatch.setattr(history, "read_household_cutover", lambda *a: date(2026, 12, 9))
    stored = {"consumable_auto_deduction_mode": "consume_all_existing_before_purchase",
              "almost_out_prediction_enabled": "true", "almost_out_prediction_days": "30"}
    def rows(conn, query, owner):
        assert query.strip().startswith("SELECT")
        assert owner == "home"
        return [{"setting_key": key, "setting_value": value} for key, value in stored.items()]
    monkeypatch.setattr(quality, "_rows", rows)
    assert quality.read_practice_defaults(None, "home")["expected_defaults_observed"]
    stored["almost_out_prediction_days"] = "0"
    del stored["consumable_auto_deduction_mode"]
    result = quality.read_practice_defaults(None, "home")
    assert result["default_differences"] == ["prediction_days", "repurchase_mode"]
    assert not result["expected_defaults_observed"]


def test_unlinked_physical_evidence_is_aggregated_without_private_values():
    from app.maintenance.clean_household_import_quality import unlinked_physical_evidence
    base = {
        "in_initial_historical_window": True, "physical_stock_eligible": True,
        "household_article_id": None, "retailer": "lidl",
        "quantity_reason": "weight_volume_or_unknown_stock_unit",
        "identity_evidence_reason": "no_household_or_catalog_link",
        "source_file_check": "source_sha256_verified",
        "original_text": "private name", "retailer_sku": "private sku",
    }
    result = unlinked_physical_evidence([
        base, dict(base, original_text="another private name"),
        dict(base, quantity_reason="proven_count_of_packages"),
        dict(base, household_article_id="already-linked"),
        dict(base, physical_stock_eligible=False),
        dict(base, in_initial_historical_window=False),
        dict(base, retailer="private retailer", quantity_reason="private unit",
             identity_evidence_reason="private identity"),
    ])
    assert sum(row["count"] for row in result) == 4
    assert {row["quantity_evidence"]: row["count"] for row in result} == {
        "weight_volume_or_unknown_stock_unit": 2, "proven_count_of_packages": 1,
        "unverified": 1,
    }
    assert "private" not in repr(result)


def test_unproven_stock_evidence_preserves_counts_and_distinct_blockers():
    from app.maintenance.clean_household_import_quality import unproven_stock_evidence
    base = {"current_stock_reconciliation": "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE",
            "baseline_uncertainty_reasons": ["weight_volume_or_unknown_stock_unit",
                                             "legacy_false_consumable_provenance_unverified"],
            "household_article_id": "private article", "name": "private name"}
    result = unproven_stock_evidence([
        base, dict(base, household_article_id="another private article"),
        dict(base, baseline_uncertainty_reasons=["private value"]),
        dict(base, baseline_uncertainty_reasons=[]),
        dict(base, current_stock_reconciliation="NOT_PROVEN_BASELINE_EVENT",
             baseline_uncertainty_reasons=[]),
        dict(base, current_stock_reconciliation="CONDITIONAL_MATCH_BASELINE_ONLY"),
        dict(base, current_stock_reconciliation="CONDITIONAL_MISMATCH_BASELINE_ONLY"),
        dict(base, current_stock_reconciliation="NOT_PROVEN_private verdict"),
    ])
    assert sum(row["count"] for row in result) == 6
    assert any(row["count"] == 2 and row["baseline_reasons"] == [
        "legacy_false_consumable_provenance_unverified",
        "weight_volume_or_unknown_stock_unit",
    ] for row in result)
    assert any(row["count"] == 2 and row["baseline_reasons"] == [
        "other_unverified_source_evidence",
    ] for row in result)
    assert any(row["verdict"] == "NOT_PROVEN_BASELINE_EVENT" and
               row["baseline_reasons"] == [] for row in result)
    assert "private" not in repr(result)
    assert unproven_stock_evidence([]) == []


def _lidl_source_fixture():
    import hashlib
    import json
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result

    raw = json.dumps({
        "provider": "lidl", "external_receipt_id": "synthetic",
        "receipt": {"purchaseAt": "2026-01-01T10:00:00", "totalAmount": "4.98",
                    "items": [{"name": "Appels 2 x 2,49 4,98 A",
                               "quantity": 2, "unit": "stuk",
                               "unitPrice": "2.49", "lineTotal": "4.98"}]},
    }).encode()
    sha = hashlib.sha256(raw).hexdigest()
    parsed = canonical_to_receipt_parse_result(normalize_retailer_receipt(
        RetailerReceiptEnvelope.model_validate_json(raw), scan_id="synthetic",
        document_sha256=sha,
    ))
    row = {"sha256_hash": sha, "total_amount": parsed.total_amount,
           "discount_total": parsed.discount_total,
           "purchase_at": parsed.purchase_at, "purchase_at_source": "parsed"}
    assert len(parsed.lines) == 1
    stored = {**parsed.lines[0], "corrected_raw_label": "Appels"}
    assert stored["raw_label"] == "Appels 2 x 2,49 4,98 A"
    assert stored["normalized_label"] == "Appels"
    return raw, row, stored


def test_lidl_label_only_source_value_can_be_proven_not_authorship():
    from app.maintenance.clean_household_import_quality import compare_source
    raw, row, stored = _lidl_source_fixture()
    result = compare_source(raw, row, [stored], "lidl")
    evidence = result["correction_fields"]
    assert evidence["lidl_label_only_value_verified_against_retained_source"] == 1, result
    assert evidence["correction_values_not_proven"] == 0
    assert evidence["correction_origin_proven"] is False
    assert "correction_fields_present_origin_unverified" not in result["reasons"]
    assert result["differences"] == []
    assert result["status"] == "conditional_match", result
    assert result["independent_original_document_proven"] is False


@pytest.mark.parametrize("changes", [
    {"raw_label": "Appels 2 x 2,50 5,00 A"},
    {"corrected_raw_label": "Appels biologisch"},
    {"corrected_quantity": 3},
    {"corrected_unit": "kg"},
    {"corrected_line_total": 5},
    {"quantity": 3},
    {"unit_price": 2.50},
    {"line_total": 5},
    {"unit": "kg"},
    {"line_role": "financial", "inventory_eligible": False},
    {"normalized_label": "Appels biologisch"},
    {"discount_amount": 1},
])
def test_lidl_changed_source_facts_or_other_corrections_remain_unproven(changes):
    from app.maintenance.clean_household_import_quality import compare_source
    raw, row, stored = _lidl_source_fixture()
    result = compare_source(raw, row, [{**stored, **changes}], "lidl")
    assert result["correction_fields"]["lidl_label_only_value_verified_against_retained_source"] == 0, result
    assert result["correction_fields"]["correction_values_not_proven"] == 1
    assert result["correction_fields"]["correction_origin_proven"] is False
    assert "correction_fields_present_origin_unverified" in result["reasons"]
    assert result["status"] != "conditional_match"


def test_lidl_source_occurrences_cannot_be_reused_for_duplicate_corrections():
    from app.maintenance.clean_household_import_quality import compare_source
    raw, row, stored = _lidl_source_fixture()
    result = compare_source(raw, row, [stored, dict(stored)], "lidl")
    assert result["correction_fields"]["lidl_label_only_value_verified_against_retained_source"] == 0
    assert result["correction_fields"]["correction_values_not_proven"] == 2
    assert "product_facts" in result["differences"]
    assert result["status"] == "review_difference"
    # Deleted rows never consume a source occurrence or prove a correction.
    result = compare_source(raw, row, [stored, dict(stored, is_deleted=True)], "lidl")
    assert result["correction_fields"]["lidl_label_only_value_verified_against_retained_source"] == 1


def test_lidl_label_proof_requires_verified_source_hash_and_matching_suffix():
    from app.maintenance.clean_household_import_quality import compare_source, correction_field_evidence
    raw, row, stored = _lidl_source_fixture()
    assert compare_source(raw, {**row, "sha256_hash": "wrong"}, [stored], "lidl") == {
        "status": "not_proven", "reasons": ["source_hash_mismatch"],
    }
    result = correction_field_evidence([stored], "lidl")
    assert result["lidl_label_only_value_verified_against_retained_source"] == 0
    assert result["correction_values_not_proven"] == 1
    # Even identical stored/replayed facts cannot prove an inconsistent tail.
    # One cent is permitted by the existing transaction-tail contract.
    invalid = {**stored, "unit_price": 2.51}
    result = correction_field_evidence([invalid], "lidl", source_lines=[invalid])
    assert result["lidl_label_only_value_verified_against_retained_source"] == 0


def test_lidl_financial_label_proof_never_promotes_a_deposit_to_stock():
    from app.maintenance.clean_household_import_quality import correction_field_evidence
    original = {"raw_label": "Statiegeld 0,25 A", "normalized_label": "Statiegeld",
                "quantity": 1, "unit_price": 0.25, "line_total": 0.25,
                "line_type": "deposit"}
    stored = {**original, "line_role": "financial", "inventory_eligible": False,
              "corrected_raw_label": "Statiegeld"}
    evidence = correction_field_evidence([stored], "lidl", source_lines=[original])
    assert evidence["lidl_label_only_value_verified_against_retained_source"] == 1
    assert evidence["correction_origin_proven"] is False
    assert stored["inventory_eligible"] is False

@pytest.mark.parametrize("raw_label,digital_label,quantity,unit,price,net,discount,cleaned", [
    ("Synthetic fruit 2,50 B", "Synthetic fruit", 1, None, "2.50", "2.00", "0.50", "Synthetic fruit"),
    ("Synthetic drink 2 x 3,00 6,00 B", "Synthetic drink", 2, None, "3.00", "5.00", "1.00", "Synthetic drink"),
    ("Synthetic produce 1,53 B", "Synthetic produce", "0.613", "0.613 kg", "2.50", "1.53", None, "Synthetic produce"),
    ("Synthetic produce 1,53 B", "Synthetic produce", "0.613", "0.613 kg", "2.50", "1.03", "0.50", "Synthetic produce"),
    ("Synthetic oil 2 x 4,00 8,00 B", "Synthetic oil 500ml", 2, "500 ml", "4.00", "8.00", None, "Synthetic oil"),
])
def test_lidl_audit_supports_distinct_printed_and_structured_observations(
    raw_label, digital_label, quantity, unit, price, net, discount, cleaned
):
    from app.maintenance.clean_household_import_quality import correction_field_evidence
    original = {"raw_label": raw_label, "normalized_label": digital_label,
                "quantity": quantity, "unit": unit, "unit_price": price,
                "line_total": net, "discount_amount": discount,
                "line_type": "product", "inventory_eligible": True}
    stored = {**original, "corrected_raw_label": cleaned}
    evidence = correction_field_evidence([stored], "lidl", source_lines=[original])
    assert evidence["lidl_label_only_value_verified_against_retained_source"] == 1
    assert evidence["correction_values_not_proven"] == 0
    assert evidence["correction_origin_proven"] is False
    # A source-supported long name is not permission to invent one.
    for changes in ({"normalized_label": "Unsupported name"},
                    {"corrected_raw_label": "Unsupported name"},
                    {"discount_amount": "9.99"}, {"line_total": "99.99"},
                    {"quantity": 9}, {"unit_price": "99.99"}, {"unit": "unknown"}):
        assert correction_field_evidence([{**stored, **changes}], "lidl",
            source_lines=[original])["correction_values_not_proven"] == 1
    assert correction_field_evidence([stored, dict(stored)], "lidl",
        source_lines=[original])["correction_values_not_proven"] == 2
    assert correction_field_evidence([stored, dict(stored)], "lidl",
        source_lines=[original, dict(original)])["correction_values_not_proven"] == 0


@pytest.mark.parametrize("raw_label,quantity,unit,price,net,discount", [
    ("Synthetic fruit 2,50 B", 1, None, "2.50", "2.00", "0.20"),
    ("Synthetic fruit 2,50 B", 1, None, "2.50", "2.00", "unknown"),
    ("Synthetic fruit 2,50 B", 1, None, "2.50", "2.00", "-0.50"),
    ("Synthetic fruit 2,50 B", "0.5", "stuk", "5.00", "2.50", None),
    ("Synthetic fruit 2,50 B", "0.5", "0.6 kg", "5.00", "2.50", None),
    ("Synthetic fruit 2,50 B", "0.5", "0.5 kg", "9.00", "2.50", None),
    ("Synthetic fruit 2 x 1,25 2,50 B", "0.5", "0.5 kg", "5.00", "2.50", None),
    ("Synthetic fruit 2,50 B", "0.5", "0.5 kg", "6.00", "2.00", "0.50"),
])
def test_lidl_audit_rejects_unreconciled_amounts_even_when_replay_agrees(
    raw_label, quantity, unit, price, net, discount
):
    from app.maintenance.clean_household_import_quality import correction_field_evidence
    original = {"raw_label": raw_label, "normalized_label": "Synthetic fruit",
                "quantity": quantity, "unit": unit, "unit_price": price,
                "line_total": net, "discount_amount": discount, "line_type": "product"}
    stored = {**original, "corrected_raw_label": "Synthetic fruit"}
    result = correction_field_evidence([stored], "lidl", source_lines=[original])
    assert result["correction_values_not_proven"] == 1
    assert result["correction_origin_proven"] is False


@pytest.mark.parametrize("stage", ["M1", "M2", "M3", "M4"])
def test_practice_partial_ah_is_finished_but_rejected_receipts_remain_visible(stage):
    from app.maintenance.clean_household_import_quality import practice_onboarding_evidence as check
    members = {"a": _practice_member("household.admin", "ma", stage=stage)}
    personal = {"a": _practice_personal(stage)}
    accepted = []
    if stage in {"M3", "M4"}:
        members["b"] = _practice_member("household.member", "mb")
        personal["b"] = _practice_personal()
        accepted = [["a", "b"]]
    members["a"]["onboarding"]["results"]["ah"] = "partial"
    members["a"]["ah_sync_confirmed"] = False
    members["a"]["ah_initial_history_proof"] = {"status": "partial", "found": 431, "failed": 8}
    personal["a"]["ah"]["latest_outcome"] = {"status": "partial", "receipts_failed": 8,
                                            "scan_counts": {"receipts_found": 431}}
    result = check(stage, members, personal, accepted, {})
    assert result["stage_requirements_observed"]
    assert result["ah_partial_results"] == [{"member_key": "a", "found": 431, "received": 423,
        "rejected": 8, "matching_latest_outcome_observed": True, "complete_source_history_proven": False}]
    personal["a"]["ah"]["latest_outcome"]["receipts_failed"] = 7
    result = check(stage, members, personal, accepted, {})
    assert not result["stage_requirements_observed"]
    assert "personal_ah_partial_outcome_not_proven" in result["issues"]
    assert result["ah_partial_results"][0]["rejected"] == 8
    members["a"]["ah_initial_history_proof"] = None
    result = check(stage, members, personal, accepted, {})
    assert "personal_ah_sync_not_proven" in result["issues"]
    assert not result["stage_requirements_observed"]


def test_source_replay_detects_different_purchase_day_and_line_discount():
    from app.maintenance.clean_household_import_quality import compare_source
    raw, row, stored = _lidl_source_fixture()
    # Other receipt totals and line values remain exactly the same.
    changed_day = compare_source(raw, {**row, "purchase_at": "2026-01-02T10:00:00"}, [stored], "lidl")
    assert changed_day["status"] == "review_difference"
    assert "purchase_day" in changed_day["differences"]
    default_day = compare_source(raw, {**row, "purchase_at_source": "import_default"}, [stored], "lidl")
    assert default_day["status"] == "not_proven"
    assert "purchase_day_unverified" in default_day["reasons"]
    changed_discount = compare_source(raw, row, [{**stored, "discount_amount": 1}], "lidl")
    assert changed_discount["status"] == "review_difference"
    assert "product_facts" in changed_discount["differences"]
    original = compare_source(raw, row, [stored], "lidl")
    assert original["status"] == "conditional_match"
    assert original["current_parser_quality"]["provider"] == "lidl"
    assert original["current_parser_quality"]["original_document_independently_verified"] is False


def test_existing_household_diagnosis_never_counts_as_clean_practice():
    assert stage_result("A", {"receipts": 460}) == "existing_household_diagnosis_only"
    assert stage_result("A", {"receipts": 0}) == "existing_household_diagnosis_only"
    with pytest.raises(ValueError):
        stage_result("A", {"receipts": 460}, evidence("M0"))
    for prior, current in ((evidence("A"), evidence("M1")), (evidence("M0"), evidence("A"))):
        with pytest.raises(ValueError, match="not a practice checkpoint"):
            compare(prior, current)


def test_integrated_repair_quality_never_calls_empty_scan_full_proof():
    from app.maintenance.clean_household_import_quality import summarize_repair_quality
    args = dict(metadata=[], mixed=[], purchase_issues=[], orphan_events=[],
                processed_count=0, independent_stock={"status": "NOT_PROVEN"})
    result = summarize_repair_quality(**args)
    assert result["status"] == "GEEN_AANKOPEN_GEMETEN"
    assert result["full_repair_proven"] is False
    result = summarize_repair_quality(**{**args, "processed_count": 2})
    assert result["status"] == "GEEN_AFWIJKING_IN_GECONTROLEERDE_SCOPE"
    assert result["full_repair_proven"] is False
    result = summarize_repair_quality(**{**args,
        "metadata": [{"repair_status": "proven"}],
        "mixed": [{"repair_status": "common_catalog_proven"},
                  {"repair_status": "allocation_review_required"}],
        "purchase_issues": [{"issues": ["event_provenance_disagreement"]}],
        "orphan_events": [{"event_id": "orphan"}],
        "independent_stock": {"conditional_current_stock_mismatches": 1}})
    assert result["status"] == "RESTPUNTEN"
    assert result["blockers"]["mixed_identity_allocation_review"] == 1
    assert result["blockers"]["conditional_current_stock_mismatches"] == 1
    assert result["blockers"]["metadata_or_price_review"] == 1
    assert result["blockers"]["orphan_receipt_purchase_events"] == 1
    assert result["writes_database"] is False


def test_purchase_chain_audit_reports_wrong_source_and_duplicate_reference():
    from app.maintenance.clean_household_import_quality import _purchase_chain_issues
    row = dict(receipt_id="r", receipt_line_id="rl", source_valid=True, physical_line=True,
               event_id="e", event_type="purchase", event_source="store_import",
               event_article="a", import_article="a", receipt_article="a", own_article_id="a",
               event_reference="receipt:r", batch_reference="receipt:r",
               event_line_id="l", line_id="l", event_reference_count=1,
               event_sku="100", receipt_sku="100", import_sku="100",
               event_price=1, import_price=1, event_quantity=1,
               quantity_raw=1, unit_raw="", receipt_quantity=1, receipt_unit="",
               source_line_count=1)
    assert _purchase_chain_issues(row) == []
    issues = _purchase_chain_issues({**row, "event_line_id": "other", "event_reference_count": 2,
                                     "event_quantity": 2, "event_price": 3})
    assert set(issues) == {"event_provenance_disagreement", "event_referenced_by_multiple_import_lines",
                           "purchase_quantity_disagreement", "event_import_amount_disagreement"}
    assert "missing_owned_purchase_event" in _purchase_chain_issues({**row, "event_id": None})


def test_verified_exclusive_redemption_distinguishes_financial_proof_from_review(monkeypatch):
    import hashlib
    from decimal import Decimal
    from types import SimpleNamespace
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.maintenance import ah_pdf_comparison, clean_household_import_quality as quality
    from app.receipt_ingestion.service_parts import text_extraction

    pdf = b"%PDF-1.4\nsynthetic zero purchase\n%%EOF"
    pdf_text = ("AANTAL OMSCHRIJVING PRIJS BEDRAG\n0 SUBTOTAAL 0,00\nTOTAAL 0,00\n"
                "BETAALD MET:\nKOOPZEGELS 25,00\nTERUG:\nRETOUR PIN 25,00\nPOI: TEST")
    monkeypatch.setattr(text_extraction, "_extract_pdf_text", lambda _: pdf_text)
    monkeypatch.setattr(ah_pdf_comparison, "parse_original_pdf", lambda _: SimpleNamespace(
        is_receipt=True, store_name="Albert Heijn", purchase_at="2026-01-03T11:00:00"))
    payload = {"dateTime": "2026-01-03T11:00:00", "totalAmount": 0, "total": {"amount": 0},
               "products": [], "subtotalProducts": {"quantity": 0, "amount": {"amount": 0}},
               "returnPayment": {"method": "PIN", "amount": {"amount": 25}},
               "_ah_pdf_sha256": hashlib.sha256(pdf).hexdigest(),
               "_ah_pdf_fallback_source": "authenticated_original_pdf_v1",
               "_ah_pdf_fallback_lines": [
                   {"name": label, "rawText": label, "lineType": "payment", "lineTotal": "25"}
                   for label in ("Retourbetaling", "Koopzegels verzilverd")]}
    raw = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-settlement",
                                  receipt=payload).stable_json_bytes()
    row = dict(sha256_hash=hashlib.sha256(raw).hexdigest(), purchase_at="2026-01-03",
               purchase_at_source="detected", total_amount=0, discount_total=None,
               workflow_state="active", parse_status="review_needed", line_count=2)
    stored = [dict(raw_label=label, normalized_label=label, line_index=index,
                   line_role="financial", inventory_eligible=0, line_total=25, event_count=0)
              for index, label in enumerate(("Retourbetaling", "Koopzegels verzilverd"))]
    dependencies = dict(import_batches=0, direct_events=0, loyalty_transactions=0)
    def measure(lines=stored, header=row, document=pdf, deps=dependencies):
        return quality.compare_source(raw, header, lines, "ah", original_ah_pdf=document,
                                      exclusive_redemption_dependencies=deps)
    result = measure()
    assert result["status"] == "conditional_match", result
    settlement = result["financial_only_settlement"]
    assert Decimal(settlement["redeemed_amount"]) == Decimal("25.00")
    assert Decimal(settlement["refund_amount"]) == Decimal("25.00")
    assert Decimal(settlement["purchase_total"]) == Decimal("0.00")
    assert result["financial_only_settlement"]["review_status_retained"] is True
    assert result["current_parser_quality"]["parser_status"] == "review_needed"
    assert quality.verified_financial_action(result)["approval_authorized"] is False
    for altered in (
        measure(deps=None), measure(deps={**dependencies, "direct_events": 1}),
        measure(deps={**dependencies, "loyalty_transactions": 1}),
        measure(document=pdf+b" "), measure(header={**row, "purchase_at": "2026-01-04"}),
        measure([{**stored[0], "line_total": 24}, stored[1]]),
        measure([{**stored[0], "corrected_unit_price": 0}, stored[1]]),
        measure([{**stored[0], "inventory_eligible": 1}, stored[1]]),
        measure([{**stored[0], "is_deleted": True}, stored[1]]),
    ):
        assert altered["status"] != "conditional_match", altered
        assert "financial_only_settlement" not in altered
        assert quality.verified_financial_action(altered) is None


def test_baseline_event_review_reports_actual_blockers_without_changing_verdict():
    from app.maintenance.pr732_independent_stock_audit import baseline_event_review_reasons
    from app.maintenance.clean_household_import_quality import baseline_event_review_summary
    args = dict(stored=None, consistent=False, events=[], stock_rows=[], days=["2026-01-01"],
                history_start="2026-09-01", purchases=[], group_expected=False,
                synonym=True, non_older_source=False, cadence_blocked=False)
    reasons = baseline_event_review_reasons(**args)
    assert reasons == ["opening_baseline_absent", "synonym_component_present"]
    other = baseline_event_review_reasons(**dict(args, synonym=False, days=[],
                                                 stock_rows=[{}], events=[{}]))
    assert set(other) == {"opening_baseline_absent", "no_verified_purchase_calendar",
                          "stored_stock_rows_present", "stored_stock_events_present"}
    invalid = baseline_event_review_reasons(**dict(args, stored={"inventory_event_id": "private",
                                        "baseline_quantity": 1}, consistent=True))
    assert invalid == ["baseline_event_reference_not_unique_in_ledger"]
    rows = [{"current_stock_reconciliation": "NOT_PROVEN_BASELINE_EVENT",
             "baseline_event_review_reasons": r, "household_article_id": "private"}
            for r in (reasons, reasons, other, invalid)]
    report = baseline_event_review_summary(rows)
    assert sum(row["count"] for row in report) == 4
    assert "private" not in repr(report)


def test_ah_review_resolution_separates_current_financial_proof_from_old_warning():
    from app.maintenance.clean_household_import_quality import summarize_ah_review_resolution
    settlement = {"kind": "exclusive_ah_stamp_redemption", "review_status_retained": True,
                  "original_payment_block_verified": True, "downstream_transactions_absent": True}
    source = {"status": "conditional_match", "financial_only_settlement": settlement}
    base = {"provider": "ah", "stored_parser_status": "review_needed",
            "financial_source_reconciliation": source}
    old = {"provider": "ah", "stored_parser_status": "approved",
           "original_import_quality": {"financial_check": "not_proven"},
           "financial_source_reconciliation": {"status": "conditional_match",
               "current_parser_quality": {"parser_status": "approved",
                                           "financial_check": "canonical_ah_reconciled"}}}
    report = summarize_ah_review_resolution([
        base, dict(base, financial_source_reconciliation=dict(source,
            financial_only_settlement=dict(settlement, downstream_transactions_absent=False))),
        dict(base, provider="lidl"), old,
        dict(old, financial_source_reconciliation={"status": "not_proven"}),
    ])
    assert report["counts"] == {"verified_financial_only_review_retained": 1,
                                 "other_stored_review_requires_assessment": 1,
                                 "historical_warning_current_replay_reconciled": 1,
                                 "historical_warning_current_replay_unresolved": 1}
    assert not report["writes_receipts"] and not report["writes_inventory"]


def test_compare_almost_out_projection_compares_negative_signals_and_keeps_scope_gaps():
    from app.maintenance.clean_household_import_quality import compare_almost_out_projection
    forecast = {"forecast_evaluation_date": "2026-12-17", "forecast_horizon_days": 30,
                "forecast_threshold_quantity": "0", "forecast_threshold_basis": "implicit_zero",
                "predicted_quantity_at_horizon": "-0.200", "low_stock_at_horizon": True,
                "source_purchase_days": 3, "latest_source_purchase_date": "2026-12-01"}
    def row(aid, **updates):
        return {"household_article_id": aid, "conditional_expected_current_stock": "2",
                "predictive_bijna_op_evidence": {**forecast, **updates}}
    def actual(aid, **updates):
        return {"household_article_id": aid, "current_quantity": 2, "min_stock": None,
                "effective_prediction_days": 30, "data_state": "no_min_stock",
                "prediction_available": True, "policy_mode": "advisory",
                "prediction_basis": "confirmed_historical_replacement_and_untouched_opening_stock",
                "predicted_quantity_at_horizon": -0.2001, "prediction_triggered": True,
                "include_in_almost_out": True, "purchase_event_count": 3,
                "last_purchase_at": "2026-12-01T00:00:00+00:00", **updates}
    rows = [row("private-match"), row("private-negative", low_stock_at_horizon=False,
                                     predicted_quantity_at_horizon="0.200"),
            row("private-mismatch"), row("private-hidden"), row("private-group"),
            row("private-other-horizon"), row("private-no-runtime")]
    evaluations = [(actual("private-match"), False),
                   (actual("private-negative", predicted_quantity_at_horizon=.2,
                           prediction_triggered=False, include_in_almost_out=False), False),
                   (actual("private-mismatch", prediction_triggered=False), False),
                   (actual("representative", member_article_ids=["private-group"]), True),
                   (actual("private-other-horizon", effective_prediction_days=31), False),
                   (actual("private-no-runtime", prediction_available=False), False)]
    result = compare_almost_out_projection(rows, evaluations,
        [actual("private-match"), actual("private-mismatch")], evaluation_date="2026-12-17")
    assert result["source_forecasts_examined"] == 7
    assert result["outcome_counts"] == {
        "conditional_projection_match": 2, "conditional_projection_mismatch": 1,
        "different_evaluation_date_or_horizon": 1,
        "group_projection_requires_separate_proof": 1,
        "hidden_or_not_evaluated": 1, "runtime_forecast_missing": 1,
    }
    assert result["mismatch_reason_counts"] == {"forecast_trigger": 1}
    assert "private" not in repr(result)
    assert result["writes_database"] is False


def test_cli_projection_fails_before_audit_without_live_builder():
    from app.maintenance.clean_household_import_quality import independent_stock_evidence
    with pytest.raises(ValueError, match="authenticated live backend"):
        independent_stock_evidence(None, household_id="home", roots=(), compare_runtime_projection=True)


def test_live_projection_rejects_non_readonly_transaction():
    from app.maintenance.clean_household_import_quality import read_live_almost_out_projection
    class Result:
        def scalar_one(self): return "off"
    class Conn:
        def exec_driver_sql(self, sql):
            assert sql == "SHOW transaction_read_only"
            return Result()
    with pytest.raises(ValueError, match="Read-only repeatable-read"):
        read_live_almost_out_projection(Conn(), household_id="home", roots=(), projection_builder=None)


def test_live_projection_uses_injected_production_builder_and_only_aggregate(monkeypatch):
    from app.maintenance import clean_household_import_quality as quality
    class Result:
        def __init__(self, value): self.value = value
        def scalar_one(self): return self.value
    class Conn:
        def exec_driver_sql(self, sql):
            return Result({"SHOW transaction_read_only":"on", "SHOW transaction_isolation":"repeatable read"}[sql])
        def execute(self, query, params):
            assert params == {"owner":"home"}
            return Result(2)
    conn = Conn()
    builder = lambda *a, **k: []
    monkeypatch.setattr(quality, "_rows", lambda c, q, o: [{key:1 for key in ("raw_receipts", "receipts", "articles", "inventory_positions", "inventory_events", "baselines", "cadences")}])
    monkeypatch.setattr(quality, "database_context_evidence", lambda c: {"logical_database_key":"fixture"})
    def read(c, **kw):
        assert c is conn and kw == {"household_id":"home", "roots":(), "compare_runtime_projection":True, "projection_builder":builder}
        return {"almost_out_backend_projection":{"status":"READ_ONLY_BACKEND_PROJECTION_NOT_BROWSER_ACCEPTANCE", "writes_database":False}, "private_unrelated": "not exported"}
    monkeypatch.setattr(quality, "independent_stock_evidence", read)
    assert quality.read_live_almost_out_projection(conn, household_id="home", roots=(), projection_builder=builder) == {
        "status":"READ_ONLY_BACKEND_PROJECTION_NOT_BROWSER_ACCEPTANCE", "writes_database":False,
        "database_context":{"logical_database_key":"fixture"}}


def test_financial_action_is_presentation_only_and_requires_complete_proof():
    from app.maintenance.clean_household_import_quality import verified_financial_action
    settlement = {"kind":"exclusive_ah_stamp_redemption", "review_status_retained":True,
                  "original_payment_block_verified":True, "downstream_transactions_absent":True,
                  "redeemed_amount":"25.00", "refund_amount":"25.00", "purchase_total":"0"}
    source = {"status":"conditional_match", "financial_only_settlement":settlement}
    action = verified_financial_action(source)
    assert action["kind"] == "verified_financial_only_no_physical_action"
    assert action["approval_authorized"] is False and action["writes_database"] is False
    assert "po_norm_status" not in action
    for change in ({"downstream_transactions_absent":False}, {"original_payment_block_verified":False},
                   {"refund_amount":"24.00"}, {"purchase_total":"1"}, {"redeemed_amount":"NaN"}):
        assert verified_financial_action(dict(source, financial_only_settlement=dict(settlement, **change))) is None
    assert verified_financial_action(dict(source, status="review_difference")) is None


def test_financial_action_reader_rejects_nonunique_or_foreign_receipt(monkeypatch):
    from app.maintenance import clean_household_import_quality as quality
    def no_rows(conn, query, owner, **kw):
        assert "rt.id=:rid" in query and "rs.source_path='ah'" in query
        assert owner == "home" and kw == {"rid":"other", "limit":2}
        return []
    monkeypatch.setattr(quality, "_rows", no_rows)
    assert quality.read_verified_ah_financial_action(None, household_id="home", receipt_id="other", roots=()) is None


def test_runtime_projection_diagnostic_never_imports_application_and_route_is_admin_readonly():
    import ast
    from pathlib import Path
    from app.maintenance import clean_household_import_quality as quality
    module = ast.parse(Path(quality.__file__).read_text(encoding="utf-8-sig"))
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom):
            assert node.module != "app.main"
        elif isinstance(node, ast.Import):
            assert all(alias.name != "app.main" for alias in node.names)
    app_path = Path(quality.__file__).resolve().parents[1] / "main.py"
    app = ast.parse(app_path.read_text(encoding="utf-8-sig"))
    route = next(node for node in app.body if isinstance(node, ast.FunctionDef)
                 and node.name == "get_household_almost_out_quality_projection")
    source = ast.unparse(route)
    assert source.index("require_household_admin_context(authorization") < source.index("read_live_almost_out_projection(")
    assert source.index("with quality_read_connection(engine)") < source.index("read_live_almost_out_projection(")
    assert "projection_builder=build_almost_out_items" in source
    detail = next(node for node in app.body if isinstance(node, ast.FunctionDef)
                  and node.name == "get_receipt_detail")
    detail_source = ast.unparse(detail)
    assert detail_source.index("with quality_read_connection(engine)") < detail_source.index("require_entity_household_access(")
    assert detail_source.index("require_entity_household_access(") < detail_source.index("read_verified_ah_financial_action(")
    assert "SET TRANSACTION" not in source and "SET TRANSACTION" not in detail_source


def test_quality_read_connection_checks_driver_options_before_checkout_and_rolls_back():
    from types import SimpleNamespace
    from contextlib import contextmanager
    from app.maintenance.clean_household_import_quality import quality_read_connection
    events = []
    class Result:
        def __init__(self, value): self.value = value
        def scalar_one(self): return self.value
    class Conn:
        def exec_driver_sql(self, sql):
            events.append(sql)
            return Result({"SHOW transaction_read_only": "on",
                           "SHOW transaction_isolation": "repeatable read"}[sql])
        def rollback(self): events.append("rollback")
    class Engine:
        dialect = SimpleNamespace(name="postgresql")
        def execution_options(self, **kw):
            assert kw == {"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
            events.append("options")
            return self
        @contextmanager
        def connect(self):
            events.append("checkout")
            try:
                yield Conn()
            finally:
                events.append("close")
    with pytest.raises(RuntimeError, match="test failure"):
        with quality_read_connection(Engine()):
            events.append("domain read")
            raise RuntimeError("test failure")
    assert events == ["options", "checkout", "SHOW transaction_read_only",
                      "SHOW transaction_isolation", "domain read", "rollback", "close"]


def test_quality_read_connection_real_postgresql_pool_and_reset():
    """Run on the actual DML-only PR732 PostgreSQL CI role, no test-data writes."""
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from app.maintenance.clean_household_import_quality import quality_read_connection

    url = os.environ.get("DATABASE_URL", "").strip()
    if not url or make_url(url).get_backend_name() != "postgresql":
        pytest.skip("PostgreSQL test database not configured")
    parsed = make_url(url)
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername="postgresql+psycopg")
    pool = create_engine(parsed, pool_size=1, max_overflow=0, pool_pre_ping=True)
    def state(conn):
        return (conn.exec_driver_sql("SHOW transaction_read_only").scalar_one(),
                conn.exec_driver_sql("SHOW transaction_isolation").scalar_one())
    try:
        # Exercise a reused connection, including a previous executed query.
        with pool.begin() as conn:
            original = state(conn)
            assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1
        for _ in range(2):
            with quality_read_connection(pool) as conn:
                assert state(conn) == ("on", "repeatable read")
                assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1
            with pool.begin() as conn:
                assert state(conn) == original
        with pytest.raises(RuntimeError, match="synthetic failure"):
            with quality_read_connection(pool):
                raise RuntimeError("synthetic failure")
        with pool.begin() as conn:
            assert state(conn) == original
    finally:
        pool.dispose()


def test_single_member_automatic_type_group_is_compared_but_never_multi_member_or_unknown_scope():
    from app.maintenance.clean_household_import_quality import compare_almost_out_projection
    forecast = {"forecast_evaluation_date": "2026-01-20", "forecast_horizon_days": 30,
                "forecast_threshold_quantity": "0", "forecast_threshold_basis": "implicit_zero",
                "predicted_quantity_at_horizon": "-0.200", "low_stock_at_horizon": True,
                "source_purchase_days": 3, "latest_source_purchase_date": "2026-01-01"}
    def row(aid):
        return {"household_article_id": aid, "conditional_expected_current_stock": "2",
                "predictive_bijna_op_evidence": forecast}
    def actual(aid, **updates):
        return {"household_article_id": aid, "member_article_ids": [aid],
                "aggregation_scope": "automatic_product_type",
                "current_quantity": 2, "min_stock": None, "effective_prediction_days": 30,
                "data_state": "no_min_stock", "prediction_available": True, "policy_mode": "advisory",
                "prediction_basis": "confirmed_historical_replacement_and_untouched_opening_stock",
                "predicted_quantity_at_horizon": -0.2001, "prediction_triggered": True,
                "include_in_almost_out": True, "purchase_event_count": 3,
                "last_purchase_at": "2026-01-01T00:00:00+00:00", **updates}
    evaluations = [
        (actual("one"), True),
        (actual("wrong", current_quantity=3), True),
        (actual("multi", member_article_ids=["multi", "other"]), True),
        (actual("unknown", aggregation_scope=None), True),
        (actual("invalid", member_article_ids=["invalid", "invalid"]), True),
        (actual("duplicate"), True), (actual("duplicate"), False),
    ]
    report = compare_almost_out_projection(
        [row(aid) for aid in ("one", "wrong", "multi", "other", "unknown", "invalid", "duplicate")],
        evaluations, [item for item, _ in evaluations],
        evaluation_date="2026-01-20",
    )
    assert report["source_forecasts_examined"] == 7
    assert report["outcome_counts"] == {
        "conditional_projection_match": 1, "conditional_projection_mismatch": 1,
        "group_projection_requires_separate_proof": 4, "duplicate_individual_projection": 1,
    }
    assert report["single_member_group_comparison_counts"] == {
        "conditional_projection_match": 1, "conditional_projection_mismatch": 1,
    }
    assert report["remaining_group_scope_reason_counts"] == {
        "multiple_members_require_independent_factor_and_calendar_proof": 2,
        "unverified_single_member_group_scope": 1, "invalid_or_missing_group_membership": 1,
    }
    assert report["mismatch_reason_counts"] == {"current_stock": 1}
    assert report["writes_database"] is False


def test_financial_action_scope_distinguishes_historical_and_current_without_approval():
    from app.maintenance.clean_household_import_quality import (
        is_financial_action_candidate, summarize_financial_action_scope, verified_financial_action,
    )
    settlement = {"kind": "exclusive_ah_stamp_redemption", "review_status_retained": True,
                  "original_payment_block_verified": True, "downstream_transactions_absent": True,
                  "redeemed_amount": "12.00", "refund_amount": "12.00", "purchase_total": "0"}
    proof = {"status": "conditional_match", "financial_only_settlement": settlement}
    action = verified_financial_action(proof)
    assert action["physical_action_required"] is False
    assert action["resolution_status"] == "financially_explained_no_physical_action"
    assert action["approval_authorized"] is False and action["writes_database"] is False
    candidate = {"parse_status": "review_needed", "line_count": 2, "total_amount": "0.00"}
    assert is_financial_action_candidate(candidate)
    for changed in ({"line_count": 3}, {"parse_status": "approved"}, {"total_amount": "bad"},
                    {"total_amount": "0.01"}, {"total_amount": None}):
        assert not is_financial_action_candidate(dict(candidate, **changed))
    entries = [{"financial_source_reconciliation": proof, "financial_receipt_scope": scope}
               for scope in ("historical", "historical", "current", "review_required")]
    entries.append({"financial_source_reconciliation": {"status": "review_difference"},
                    "financial_receipt_scope": "historical"})
    result = summarize_financial_action_scope(entries)
    assert result["verified_no_physical_action_by_receipt_scope"] == {
        "historical": 2, "current": 1, "review_required": 1,
    }
    assert result["verified_no_physical_action_total"] == 4
    assert result["receipt_approval_inferred"] is False and result["writes_database"] is False


def test_canonical_approval_rejects_proven_financial_action_before_mutation(monkeypatch):
    # Execute just the canonical function AST, not the application startup.
    import ast
    from pathlib import Path
    from fastapi import HTTPException
    from app.maintenance import clean_household_import_quality as quality
    import os
    from sqlalchemy import text
    module = ast.parse((Path(quality.__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8-sig"))
    func = next(node for node in module.body if isinstance(node, ast.FunctionDef)
                and node.name == "_approve_receipt_table_in_transaction")
    namespace = {"HTTPException": HTTPException, "Path": Path, "os": os, "text": text}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "<canonical approval>", "exec"), namespace)
    calls = []
    class Result:
        def mappings(self): return self
        def first(self):
            return {"id": "receipt", "household_id": "home", "store_name": "AH",
                    "purchase_at": "2026-01-03", "total_amount": 0,
                    "parse_status": "review_needed", "line_count": 2}
        def scalar_one_or_none(self): return "receipt"
    class Conn:
        def execute(self, query, params):
            sql = str(query)
            calls.append(sql)
            assert sql.lstrip().startswith("SELECT")
            assert "UPDATE receipt_tables" not in sql
            return Result()
    conn = Conn()
    def proof(c, **kw):
        assert c is conn and kw["household_id"] == "home" and kw["receipt_id"] == "receipt"
        assert "FOR UPDATE" in calls[-1]
        return {"physical_action_required": False, "approval_authorized": False}
    monkeypatch.setattr(quality, "read_verified_ah_financial_action", proof)
    for override in (True, False):
        calls.clear()
        with pytest.raises(HTTPException) as exc:
            namespace["_approve_receipt_table_in_transaction"](
                conn, "receipt", user_email="operator@example.test", allow_totals_override=override,
            )
        assert exc.value.status_code == 409
        assert "Geen goedkeuring" in exc.value.detail
        assert len(calls) == 2


def test_identity_workqueue_evidence_observes_only_requested_exact_tuples():
    from app.maintenance.clean_household_import_quality import identity_workqueue_route_evidence
    details = [{"retailer": "ah", "retailer_article_number": "00071",
                "variants": [{"receipt_label": name, "stored_catalog_link": linked}
                             for name, linked in (("Fruit cake", True), ("Fruitcake", False),
                                                  ("Other", False), ("Missing", False),
                                                  ("Ambiguous", False))]}]
    def row(label, **kw):
        return {"id": "private-source-id", "retailer_code": "Albert Heijn",
                "receipt_line_text": label, "receipt_article_number": "00071",
                "identity_status": "not_identified", **kw}
    result = identity_workqueue_route_evidence(details, [
        row("Fruit cake", identity_status="catalog_linked", catalog_product_id="private-product-id"),
        row("Fruitcake", automatic_match_review_reason="private platform reason"),
        row("Other", same_sku_variant_review_reason="private platform reason"),
        row("Missing", receipt_article_number="71"),
        row("Ambiguous"), row("Ambiguous"),
        row("Private unrelated"),
    ])
    assert result["route_counts"] == {"catalog_link_visible": 1, "manual_matching": 1,
                                     "identification": 1, "not_visible": 1,
                                     "ambiguous_source_projection": 1}
    assert "private" not in repr(result).lower()
    assert result["writes_database"] is False and result["matching_authorized"] is False


def test_identity_workqueue_evidence_distinguishes_literal_presentation_variants():
    from app.maintenance.clean_household_import_quality import identity_workqueue_route_evidence

    labels = ["Synthetic herbs", "Synthetic herbs.", "SYNTHETIC HERBS",
              "Synthetic herbs!", "Other code", "Duplicate exact"]
    details = [{"retailer": "lidl", "retailer_article_number": "00042",
                "variants": [{"receipt_label": label, "stored_catalog_link": False}
                             for label in labels]}]

    def row(label, **kwargs):
        return {"retailer_code": "Lidl", "receipt_line_text": label,
                "receipt_article_number": "00042", "identity_status": "not_identified",
                **kwargs}

    result = identity_workqueue_route_evidence(details, [
        row("Synthetic herbs", identity_status="catalog_linked", catalog_product_id="private-id"),
        row("Synthetic herbs.", automatic_match_review_reason="private reason"),
        row("SYNTHETIC HERBS"),
        row("Other code", receipt_article_number="42"),
        row("Duplicate exact"), row("Duplicate exact"),
    ])
    variants = result["groups"][0]["variants"]
    assert {v["receipt_label"]: v["observed_articlebeheer_route"] for v in variants} == {
        "Synthetic herbs": "catalog_link_visible",
        "Synthetic herbs.": "manual_matching",
        "SYNTHETIC HERBS": "identification",
        "Synthetic herbs!": "normalized_only_projection",
        "Other code": "not_visible",
        "Duplicate exact": "ambiguous_source_projection",
    }
    assert sum(result["route_counts"].values()) == len(labels)
    assert "private" not in repr(result).lower()
    assert result["writes_database"] is False
    assert result["matching_authorized"] is False


@pytest.mark.parametrize("scope,proof,changed,existing,expected", [
    ("current", True, False, False, 200),
    ("current", True, False, True, 200),
    ("historical", True, False, False, 409),
    ("legacy", True, False, False, 409),
    ("current", False, False, False, 409),
    ("current", True, True, False, 409),
])
def test_financial_disposition_writer_is_separate_and_fail_closed(monkeypatch, scope, proof, changed, existing, expected):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from fastapi import HTTPException
    from app.maintenance import clean_household_import_quality as quality
    from app.services import receipt_historical_import_policy as policy
    from app.services.receipt_lifecycle_foundation_service import record_financial_receipt_disposition

    conn = Mock()
    conn.dialect.name = "postgresql"
    conn.in_transaction.return_value = True
    statements = []
    versions = iter(["a" * 64, ("b" if changed else "a") * 64])

    def execute(query, params):
        sql = str(query)
        statements.append((sql, params))
        if "FOR UPDATE OF rt, rr" in sql:
            value = "receipt"
        elif "SELECT rl.id" in sql:
            return SimpleNamespace(all=lambda: [("line1",), ("line2",)])
        elif "jsonb_build_array" in sql:
            value = next(versions)
        elif "INSERT INTO receipt_financial_dispositions" in sql:
            value = None if existing else "a" * 64
            assert params == {"owner": "house-a", "rid": "receipt", "actor": "user-a", "version": "a" * 64}
        else:
            raise AssertionError(sql)
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    conn.execute.side_effect = execute
    monkeypatch.setattr(policy, "classify_receipt_for_household", lambda *a, **kw: scope)
    monkeypatch.setattr(quality, "read_verified_ah_financial_action", lambda *a, **kw: {} if proof else None)
    if expected == 200:
        assert record_financial_receipt_disposition(
            conn, household_id="house-a", receipt_id="receipt", actor_id="user-a", roots=(),
        ) == {"financially_handled": True, "already_handled": existing}
    else:
        with pytest.raises(HTTPException) as error:
            record_financial_receipt_disposition(
                conn, household_id="house-a", receipt_id="receipt", actor_id="user-a", roots=(),
            )
        assert error.value.status_code == expected
    writes = [sql for sql, _ in statements if sql.lstrip().startswith(("INSERT", "UPDATE", "DELETE"))]
    assert len(writes) == (1 if expected == 200 else 0)
    assert all("receipt_financial_dispositions" in sql for sql in writes)
    assert all(params["owner"] == "house-a" and params["rid"] == "receipt" for _, params in statements)

def test_financial_disposition_partition_reuses_only_verified_version(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.maintenance import clean_household_import_quality as quality
    from app.services import receipt_lifecycle_foundation_service as lifecycle
    conn = Mock()
    conn.dialect.name = "postgresql"
    rows = [{"receipt_table_id": "ok"}, {"receipt_table_id": "changed"}, {"receipt_table_id": "normal"}]
    candidates = [{"receipt_id": "ok", "handled_at": "date"},
                  {"receipt_id": "changed", "handled_at": "date"}]
    conn.execute.return_value = SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: candidates))
    calls = []
    def proof(conn, *, household_id, receipt_id, roots):
        assert household_id == "house-a"
        calls.append(receipt_id)
        return {} if receipt_id == "ok" else None
    monkeypatch.setattr(quality, "read_verified_ah_financial_action", proof)
    active = lifecycle.partition_financial_receipt_rows(conn, rows, household_id="house-a")
    history = lifecycle.partition_financial_receipt_rows(conn, rows, household_id="house-a", handled_only=True)
    assert active == rows[1:]
    assert history == [{"receipt_table_id": "ok", "financially_handled": True, "financially_handled_at": "date"}]
    assert calls == ["ok", "changed", "ok", "changed"]
    sql, params = conn.execute.call_args.args
    assert params == {"owner": "house-a"}
    assert "fd.source_version=" in str(sql) and "fd.household_id=:owner" in str(sql)
    assert "rt.approved_at IS NULL" in str(sql)


def test_financial_disposition_http_route_uses_canonical_write_authority():
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root / "app/main.py").read_text(encoding="utf-8"))
    route = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name == "handle_financial_receipt")
    source = ast.unparse(route)
    assert source.index("require_receipt_write_context(") < source.index("record_financial_receipt_disposition(")
    assert "context['active_household_id']" in source and "context.get('user_id')" in source
    assert "_approve_receipt_table_in_transaction" not in source
    assert "financial-disposition" in source


def test_household_article_field_fingerprints_are_order_independent_and_row_bound():
    from app.maintenance.clean_household_import_quality import household_article_field_fingerprints

    rows = [{"id": "private-a", "name": "private-name-a", "quantity": 1},
            {"id": "private-b", "name": "private-name-b", "quantity": 2}]
    before = household_article_field_fingerprints(rows)
    assert before == household_article_field_fingerprints(list(reversed(rows)))
    changed = deepcopy(rows)
    changed[0]["quantity"], changed[1]["quantity"] = changed[1]["quantity"], changed[0]["quantity"]
    after = household_article_field_fingerprints(changed)
    assert before["row_count"] == after["row_count"] == 2
    assert before["fields"]["quantity"] != after["fields"]["quantity"]
    assert before["fields"]["name"] == after["fields"]["name"]
    assert before["fields"]["id"] == after["fields"]["id"]
    assert "private" not in repr(before)
    assert household_article_field_fingerprints([]) == {"row_count": 0, "fields": {}}


def test_unlinked_stored_product_scope_keeps_workflow_and_ownership_distinct():
    from app.maintenance.clean_household_import_quality import (
        unlinked_stored_product_scope, summarize_unlinked_stored_products,
    )

    row = {"workflow_state": "active", "parse_status": "approved",
           "approved_at": None, "reviewed_at": None}
    line = {"is_deleted": False, "line_role": "product", "inventory_eligible": True,
            "own_article_id": None, "matched_article_id": None, "event_count": 0}
    source = {"status": "conditional_match"}
    counts = unlinked_stored_product_scope(row, [
        line, dict(line, own_article_id="private-own"), dict(line, is_deleted=True),
        dict(line, line_role="financial"), dict(line, inventory_eligible=False),
        dict(line, matched_article_id="private-foreign", event_count=1),
    ], source, "current")
    counts.update(unlinked_stored_product_scope(dict(row, approved_at="private-date"),
        [line], {"status": "not_proven"}, "historical"))
    summary = summarize_unlinked_stored_products(
        {"ah": counts}, {"ah": {"unlinked_physical_lines": 3}},
    )
    groups = summary["providers"]["ah"]["groups"]
    assert sum(group["count"] for group in groups) == 3
    assert any(g["purchase_scope"] == "current" and not g["explicit_approval"]
               and g["link"] == "no_reference" and not g["inventory_event"] for g in groups)
    assert any(g["link"] == "unresolved_reference" and g["inventory_event"] for g in groups)
    assert any(g["purchase_scope"] == "historical" and g["explicit_approval"]
               and g["source_comparison"] == "not_proven" for g in groups)
    assert "private" not in repr(summary)
    assert summary["writes_database"] is False
    with pytest.raises(ValueError, match="scope count mismatch"):
        summarize_unlinked_stored_products({"ah": counts}, {"ah": {"unlinked_physical_lines": 4}})
    empty = {}
    assert summarize_unlinked_stored_products({"lidl": {}}, {"lidl": empty})["providers"]["lidl"]["total"] == 0
    assert not empty


def test_current_financial_evidence_keeps_original_warning_and_current_review_separate():
    from app.maintenance.clean_household_import_quality import summarize_current_financial_evidence

    approved = {"provider": "jumbo", "stored_parser_status": "approved",
                "original_import_quality": {"financial_check": "not_proven"},
                "financial_source_reconciliation": {"status": "conditional_match",
                    "current_parser_quality": {"parser_status": "approved",
                                               "financial_check": "conditional_arithmetic_match"}}}
    retained = dict(approved, stored_parser_status="review_needed")
    unknown = dict(retained, financial_source_reconciliation={"status": "not_proven"})
    settlement = {"kind": "exclusive_ah_stamp_redemption", "review_status_retained": True,
                  "original_payment_block_verified": True, "downstream_transactions_absent": True,
                  "redeemed_amount": "10", "refund_amount": "10", "purchase_total": "0"}
    ah = dict(retained, provider="ah", financial_source_reconciliation={
        "status": "conditional_match", "financial_only_settlement": settlement})
    lidl = dict(approved, provider="lidl",
                original_import_quality={"financial_check": "conditional_arithmetic_match"})
    unproven = dict(approved, financial_source_reconciliation={"status": "not_proven"})
    report = summarize_current_financial_evidence([approved, retained, unknown, ah, lidl, unproven])
    assert report["providers"] == {
        "ah": {"verified_financial_only_review_retained": 1},
        "jumbo": {"original_warning_current_replay_reconciled": 1,
                  "stored_review_current_replay_approved_requires_assessment": 1,
                  "stored_review_requires_assessment": 1,
                  "current_financial_evidence_unproven": 1},
        "lidl": {"current_replay_reconciled": 1},
    }
    assert report["writes_database"] is False
    assert approved["original_import_quality"]["financial_check"] == "not_proven"
    incomplete = dict(ah, financial_source_reconciliation={"status": "conditional_match",
        "financial_only_settlement": dict(settlement, refund_amount="9")})
    assert summarize_current_financial_evidence([incomplete])["providers"]["ah"] == {
        "stored_review_requires_assessment": 1}

"""Read-only repair evidence: never silently repair uncertain historical identity."""
from app.services.historical_onboarding_repair_audit import (
    summarize_historical_repair_evidence, prediction_setting_blockers,
)


def _row(*, day, sku="123", name="MELK", article=None, store="lidl"):
    return {
        "source_type": "retailer_api", "source_provider": store,
        "line_role": "product", "inventory_eligible": True,
        "external_article_code": sku, "raw_label": name,
        "matched_article_id": article, "purchase_at": day,
    }


def test_price_change_does_not_hide_split_retailer_identity_candidates():
    articles = {
        "a": {"naam": "Melk", "consumable": True, "global_product_id": None},
        "b": {"naam": "Melk", "consumable": True, "global_product_id": None},
    }
    result = summarize_historical_repair_evidence([
        _row(day="2026-10-01", name="MELK", article="a"),
        _row(day="2026-10-10", name="MELK", article="b"),
    ], articles)
    assert result["repeated_sku_description_groups"] == 1
    assert result["split_sku_description_groups"] == 1
    assert result["household_article_identities_changed"] is False
    assert result["requires_canonical_proof_before_merge"] is True
    assert "123" not in str(result)


def test_same_sku_different_description_is_conflict_not_proven_duplicate():
    articles = {
        "a": {"naam": "Melk", "consumable": True},
        "b": {"naam": "Sap", "consumable": False},
    }
    result = summarize_historical_repair_evidence([
        _row(day="2026-09-01", name="MELK", article="a"),
        _row(day="2026-10-01", name="SAP", article="b"),
    ], articles)
    assert result["split_sku_description_groups"] == 0
    assert result["retailer_sku_description_conflicts"] == 1


def test_catalog_duplicates_and_lack_of_product_link_are_distinguished():
    articles = {
        "a": {"naam": "Melk", "global_product_id": "gp1", "consumable": True},
        "b": {"naam": "Melk", "global_product_id": "gp1", "consumable": True},
        "c": {"naam": "Onbekend", "global_product_id": None, "consumable": False},
    }
    result = summarize_historical_repair_evidence([
        _row(day="2026-10-01", article="a"),
        _row(day="2026-10-04", article=None),
    ], articles)
    assert result["confirmed_catalog_product_duplicate_groups"] == 1
    assert result["unlinked_digital_rows"] == 1


class _Result:
    def __init__(self, rows):
        self.rows = rows
    def mappings(self):
        return self
    def all(self):
        return self.rows


class _Conn:
    def __init__(self, enabled, days):
        self.enabled, self.days = enabled, days
        self.sql = None
    def execute(self, sql, params):
        self.sql = str(sql)
        assert params["household_id"] == "h1"
        return _Result([
            {"setting_key": "almost_out_prediction_enabled",
             "setting_value": self.enabled},
            {"setting_key": "almost_out_prediction_days",
             "setting_value": self.days},
        ])


def test_100_day_horizon_reports_disabled_prediction_without_overwriting():
    conn = _Conn("false", "100")
    result = prediction_setting_blockers(conn, "h1")
    assert result == {
        "prediction_explicitly_stored_disabled": True,
        "prediction_days": 100,
        "prediction_preference_preserved": True,
    }
    assert "SELECT" in conn.sql and "UPDATE" not in conn.sql


def test_enabled_prediction_is_not_reported_as_disabled():
    assert prediction_setting_blockers(_Conn("true", "100"), "h1")[
        "prediction_explicitly_stored_disabled"
    ] is False


def test_financial_and_loyalty_rows_never_count_as_unlinked_articles():
    product = _row(day="2026-10-01", article=None)
    financial = {**product, "line_role": "financial", "inventory_eligible": False}
    loyalty = {**product, "line_role": "loyalty", "inventory_eligible": False}
    result = summarize_historical_repair_evidence([product, financial, loyalty], {})
    assert result["unlinked_digital_rows"] == 1
    assert result["repeated_sku_description_groups"] == 0


def test_unlinked_digital_evidence_separates_parser_and_recorded_approval():
    row = _row(day="2026-10-01", article=None)
    parser_only = {**row, "receipt_parse_status": "approved"}
    receipt_only = {**row, "source_provider": "ah",
                    "receipt_parse_status": "parsed",
                    "receipt_approved_at": "2026-10-01T10:00:00Z"}
    both_invalid = {**parser_only, "source_provider": "jumbo",
                    "matched_article_id": "not-owned",
                    "receipt_approved_at": "2026-10-01T10:00:00Z"}
    pending = {**row, "receipt_parse_status": "review_needed"}
    owned = {**both_invalid, "matched_article_id": "owned"}
    financial = {**both_invalid, "line_role": "financial", "inventory_eligible": False}
    loyalty = {**both_invalid, "line_role": "loyalty", "inventory_eligible": False}
    result = summarize_historical_repair_evidence(
        [parser_only, receipt_only, both_invalid, pending, owned, financial, loyalty],
        {"owned": {"naam": "Melk", "consumable": True}},
    )
    assert result["unlinked_digital_rows"] == 4
    assert result["unlinked_digital_rows_by_provider"] == {"ah": 1, "jumbo": 1, "lidl": 2}
    assert result["unlinked_digital_rows_parser_approved"] == 2
    assert result["unlinked_digital_rows_receipt_approval_recorded"] == 2
    assert result["unlinked_digital_rows_invalid_household_reference"] == 1
    assert "not-owned" not in str(result)
    assert result["physical_inventory_changed"] is False


def test_unlinked_diagnostic_reveals_blockers_without_names_or_mutations():
    approved = {
        **_row(day="2026-10-01", sku="456", name="Melk 0,88 B", article=None),
        "sha256_hash": "sha-a", "quantity": "1", "unit": "stuk",
        "receipt_parse_status": "approved",
    }
    missing_hash = {**approved, "sha256_hash": None}
    missing_quantity = {**approved, "quantity": "0.5", "unit": "stuk"}
    inactive_claim = {
        **approved, "matched_global_product_id": "gp-1",
        "product_status": "inactive", "article_match_status": "unmatched",
    }
    candidate = {**approved, "raw_label": "Iets anders 0,88 B"}
    result = summarize_historical_repair_evidence(
        [approved, missing_hash, missing_quantity, inactive_claim, candidate],
        {"existing": {"naam": "Melk", "consumable": None}},
    )
    counts = result["unlinked_writer_preflight_observations"]
    assert result["unlinked_digital_rows"] == 5
    assert counts["source_hash_missing"] == 1
    assert counts["stock_quantity_not_proven"] == 1
    assert counts["stored_catalog_claim_unusable"] == 1
    assert counts["possible_household_name_collision"] == 4
    assert counts["passes_basic_writer_preflight_only"] == 2
    assert "sha-a" not in str(counts)
    assert "456" not in str(counts)
    assert "Melk" not in str(counts)
    assert result["physical_inventory_changed"] is False
    assert result["household_article_identities_changed"] is False


def test_conflict_breakdown_is_observation_not_identity_authority():
    rows = []
    for store, sku, pair in (("ah", "private-1", ("a", "a")),
                             ("jumbo", "private-2", ("a", "b")),
                             ("lidl", "private-3", ("a", None))):
        rows += [_row(day="2026-10-01", store=store, sku=sku, name="PRIVATE LABEL ONE", article=pair[0]),
                 _row(day="2026-10-02", store=store, sku=sku, name="PRIVATE LABEL TWO", article=pair[1])]
    result = summarize_historical_repair_evidence(rows, {"a": {}, "b": {}})
    counts = result["sku_description_conflicts_by_provider_and_link_observation"]
    assert result["retailer_sku_description_conflicts"] == 3
    assert counts["ah"]["single_stored_household_identity"] == 1
    assert counts["jumbo"]["multiple_stored_household_identities"] == 1
    assert counts["lidl"]["unlinked_or_invalid_reference_present"] == 1
    assert result["requires_canonical_proof_before_merge"] is True
    assert "private-" not in str(result) and "PRIVATE LABEL" not in str(result)


def test_description_conflict_proof_reuses_exact_authorities_without_merging(monkeypatch):
    from app.services import receipt_stock_review_service as authority

    articles = {
        "a": {"global_product_id": "p1", "global_product_status": "active"},
        "b": {"global_product_id": "p2", "global_product_status": "active"},
        "c": {}, "d": {},
        "e": {"global_product_id": "p1", "global_product_status": "active"},
    }
    rows = []
    def add(sku, names, targets):
        for name, aid in zip(names, targets):
            rows.append({
                **_row(day="2026-10-01", store="ah", sku=sku, name=name, article=aid),
                "sha256_hash": "synthetic", "article_match_status": "matched",
                "matched_global_product_id": articles.get(aid, {}).get("global_product_id"),
            })
    add("common", ["ONE", "TWO"], ["a", "a"])
    add("distinct", ["ONE", "TWO"], ["a", "b"])
    add("split", ["ONE", "TWO"], ["a", "e"])
    add("private", ["ONE", "TWO"], ["c", "d"])
    add("shared", ["ONE", "TWO"], ["c", "c"])
    add("pending", ["ONE", "TWO"], ["a", "b"])
    add("wrong", ["ONE", "TWO"], ["a", "a"])
    add("unlinked", ["ONE", "TWO"], ["a", None])
    def central(conn, *, store, sku, name, barcode, proofs):
        if sku in {"common", "split"}:
            return "p1"
        if sku == "distinct":
            return "p1" if name == "ONE" else "p2"
        if sku == "wrong":
            return "p2"
        return None
    def private(conn, *, household_id, store_provider_code, retailer_sku, article_name, barcode):
        assert household_id == "home"
        if retailer_sku == "private":
            return "c" if article_name == "ONE" else "d"
        return None
    monkeypatch.setattr(authority, "_transaction_catalog_product", central)
    monkeypatch.setattr(authority, "find_proven_store_sku_household_article_id", private)
    result = summarize_historical_repair_evidence(
        rows, articles, identity_proof_conn=object(), household_id="home",
    )
    assert result["retailer_sku_description_conflicts"] == 8
    assert result["sku_description_conflict_identity_proof"]["ah"] == {
        "common_catalog_proven": 1,
        "distinct_catalog_products_proven": 1,
        "common_catalog_split_review": 1,
        "separate_private_identities_proven": 1,
        "shared_identity_pending_review": 1,
        "separate_identities_pending_review": 1,
        "catalog_claim_disagreement": 1,
        "missing_or_unverified_source_link": 1,
    }
    assert result["household_article_identities_changed"] is False
    assert "ONE" not in str(result) and "p1" not in str(result)
    groups = result["sku_description_conflict_review_groups"]["ah"]
    assert sum(group["count"] for group in groups) == 5
    assert any(group["proof_status"] == "separate_identities_pending_review"
               and group["reasons"] == ["stored_catalog_claim_without_exact_confirmation"]
               for group in groups)
    assert any(group["proof_status"] == "shared_identity_pending_review"
               and group["reasons"] == ["private_exact_identity_not_confirmed"]
               for group in groups)
    assert "ONE" not in str(groups) and "p1" not in str(groups)
    detailed = summarize_historical_repair_evidence(
        rows, articles, identity_proof_conn=object(), household_id="home",
        include_review_details=True,
    )
    details = detailed["sku_description_conflict_review_details"]
    assert len(details) == 5
    pending = next(item for item in details if item["retailer_article_number"] == "pending")
    assert pending["variants"] == [
        {"receipt_label": "ONE", "stored_catalog_link": True},
        {"receipt_label": "TWO", "stored_catalog_link": True},
    ]
    assert "p1" not in repr(details) and "home" not in repr(details)
    assert "sku_description_conflict_review_details" not in result
    ordinary = summarize_historical_repair_evidence(rows, articles)
    assert "sku_description_conflict_identity_proof" not in ordinary

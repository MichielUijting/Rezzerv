"""Independent read-only audit arithmetic and dimensional safety contracts."""
from app.maintenance.pr732_independent_stock_audit import (
    classify_package_count, _simple_daily_projection, _mode_for_article,
    reconcile_baseline_only_current_stock,
    replay_independent_signed_stock_events,
    independent_minimum_stock_evidence,
)


def test_proven_weight_is_one_party_not_mass_or_package_count():
    for quantity, unit in (
        ("0.404", "kg"), ("122", "g"), ("2", "kg"),
        ("0.122", "0.122 kg"), ("122", "122 g"),
    ):
        assert classify_package_count(quantity, unit, digital=True) == (
            1, "proven_weight_party",
        )
    for quantity, unit in (
        ("0.5", "l"), ("2.5", "stuk"), ("0", "kg"),
        ("0.123", "0.122 kg"), ("1", "unknown"),
    ):
        assert classify_package_count(quantity, unit, digital=True)[0] is None



def test_explicit_packages_are_integers_even_with_size_labels():
    assert classify_package_count("2", "500 g", digital=True) == (
        2, "proven_count_of_packages",
    )
    assert classify_package_count("3", "stuk", digital=False)[0] == 3
    assert classify_package_count("2", "500 g", digital=False)[0] is None


def test_independent_daily_replay_keeps_same_day_receipts_together():
    purchases = [
        ("2026-10-01", 5), ("2026-10-03", 2), ("2026-10-03", 3),
    ]
    assert _simple_daily_projection(purchases, "none") == 10
    assert _simple_daily_projection(purchases, "consume_purchased_quantity") == 5
    assert _simple_daily_projection(purchases, "consume_all_existing_before_purchase") == 5
    assert _simple_daily_projection(purchases, "unknown") is None


def test_independent_stock_mode_distinguishes_explicit_no_from_unknown():
    assert _mode_for_article(
        {"consumable": False, "default_inventory_handling": "STOCK"},
        "consume_all_existing_before_purchase",
    ) == "none"
    assert _mode_for_article(
        {"consumable": None, "default_inventory_handling": "STOCK"},
        "consume_all_existing_before_purchase",
    ) == "consume_all_existing_before_purchase"
    assert _mode_for_article(
        {"consumable": True, "default_inventory_handling": "DIRECT_CONSUMPTION"},
        "consume_all_existing_before_purchase",
    ) == "direct_consumption"


def test_independent_audit_accepts_matching_integral_mass_without_digital_flag():
    assert classify_package_count("122", "122 g", digital=False) == (
        1, "proven_weight_party",
    )
    assert classify_package_count("3", "500 g", digital=False)[0] is None


def _baseline_only_verdict(**overrides):
    expected = {
        "expected_baseline": 3,
        "stored_baseline": 3,
        "baseline_event_consistent": True,
        "baseline_event_id": "event-baseline",
        "stock_snapshot": "3",
        "events": [{
            "id": "event-baseline",
            "event_type": "baseline",
            "source": "historical_auto_stock",
            "quantity": "3",
        }],
    }
    expected.update(overrides)
    return reconcile_baseline_only_current_stock(**expected)


def test_independent_current_stock_only_uses_source_reconstruction_if_baseline_only():
    assert _baseline_only_verdict() == "CONDITIONAL_MATCH_BASELINE_ONLY"
    assert _baseline_only_verdict(stock_snapshot="4") == "CONDITIONAL_MISMATCH_BASELINE_ONLY"
    assert _baseline_only_verdict(expected_baseline=4) == "NOT_PROVEN_BASELINE_MISMATCH"


def test_current_stock_audit_fails_closed_for_manual_or_unknown_followup_events():
    followups = [
        {"id": "event-baseline", "event_type": "baseline", "source": "historical_auto_stock"},
        {"id": "manual-correction", "event_type": "adjustment", "source": "manual", "quantity": "1"},
    ]
    assert _baseline_only_verdict(events=followups) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    assert _baseline_only_verdict(events=[followups[1]]) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    assert _baseline_only_verdict(events=[]) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"
    assert _baseline_only_verdict(baseline_event_consistent=False) == "NOT_PROVEN_BASELINE_EVENT"
    assert _baseline_only_verdict(expected_baseline=None) == "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE"
    assert _baseline_only_verdict(events=[{**followups[0], "id": "wrong-id"}]) == "NOT_PROVEN_SUBSEQUENT_OR_AMBIGUOUS_EVENTS"


def test_weighted_party_baseline_reconciles_against_stock_as_a_party_not_grams():
    qty, reason = classify_package_count("0.350", "kg", digital=False)
    assert (qty, reason) == (1, "proven_weight_party")
    assert _baseline_only_verdict(expected_baseline=qty, stored_baseline=1, stock_snapshot="1") == "CONDITIONAL_MATCH_BASELINE_ONLY"
    assert _baseline_only_verdict(expected_baseline=qty, stored_baseline=1, stock_snapshot="350") == "CONDITIONAL_MISMATCH_BASELINE_ONLY"


def _signed_ledger_case(additional_events, **overrides):
    base_event = {
        "id": "baseline-id", "event_type": "baseline",
        "source": "historical_auto_stock", "quantity": 3,
    }
    options = {
        "expected_baseline": 3, "stored_baseline": 3,
        "baseline_event_consistent": True, "baseline_event_id": "baseline-id",
        "events": [base_event] + additional_events, "current_snapshot": 3,
    }
    options.update(overrides)
    return replay_independent_signed_stock_events(**options)


def test_signed_inventory_ledger_rebuilds_purchase_manual_and_consumption_from_source():
    events = [
        {"id": "p", "event_type": "purchase", "source": "store_import", "quantity": 2},
        {"id": "c", "event_type": "consume", "source": "manual_inventory_api", "quantity": -1},
        {"id": "a", "event_type": "manual_adjustment", "source": "manual_inventory_api", "quantity": -1},
    ]
    assert _signed_ledger_case(events) == (3, "CONDITIONAL_MATCH_EVENT_LEDGER")
    assert _signed_ledger_case(events, current_snapshot=4) == (3, "CONDITIONAL_MISMATCH_EVENT_LEDGER")


def test_signed_inventory_ledger_rejects_unproven_nonphysical_or_invalid_history():
    assert _signed_ledger_case([
        {"id": "z", "event_type": "purchase", "quantity": "nan"},
    ])[1] == "NOT_PROVEN_INVALID_EVENT_QUANTITY"
    assert _signed_ledger_case([
        {"id": "z", "event_type": "purchase", "quantity": -2},
    ])[1] == "NOT_PROVEN_INCOMPATIBLE_EVENT_SIGN"
    assert _signed_ledger_case([
        {"id": "z", "event_type": "undo_unknown", "quantity": -1},
    ])[1] == "NOT_PROVEN_UNKNOWN_EVENT_TYPE"
    assert _signed_ledger_case([
        {"id": "z", "event_type": "consume", "quantity": -4},
    ])[1] == "CONDITIONAL_MISMATCH_NEGATIVE_EVENT_LEDGER"
    assert _signed_ledger_case([
        {"id": "z", "event_type": "purchase", "quantity": 1.5},
    ])[1] == "NOT_PROVEN_INVALID_EVENT_QUANTITY"
    assert _signed_ledger_case([
        {"id": "baseline-id", "event_type": "purchase", "quantity": 1},
    ])[1] == "NOT_PROVEN_BASELINE_EVENT"
    assert _signed_ledger_case([], expected_baseline=None)[1] == "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE"
    assert _signed_ledger_case([], events=[])[1] == "NOT_PROVEN_BASELINE_EVENT"


def test_calendar_only_stock_without_opening_booking_requires_explicit_scope():
    options = dict(
        expected_baseline=0, stored_baseline=None,
        baseline_event_consistent=False, baseline_event_id=None,
        events=[], current_snapshot=0,
    )
    assert replay_independent_signed_stock_events(**options) == (
        None, "NOT_PROVEN_BASELINE_EVENT",
    )
    options["no_opening_stock_expected"] = True
    assert replay_independent_signed_stock_events(**options) == (
        0, "CONDITIONAL_MATCH_NO_OPENING_STOCK",
    )
    for change in (
        {"expected_baseline": 1}, {"current_snapshot": 1},
        {"baseline_event_id": "missing"}, {"baseline_event_consistent": True},
        {"stored_baseline": 0},
        {"events": [{"id": "p", "event_type": "purchase", "quantity": 1}]},
    ):
        assert replay_independent_signed_stock_events(**{**options, **change}) == (
            None, "NOT_PROVEN_BASELINE_EVENT",
        )
    assert replay_independent_signed_stock_events(
        **{**options, "expected_baseline": None}
    ) == (None, "NOT_PROVEN_SOURCE_IDENTITY_OR_MODE")


def test_independent_bijna_op_minimum_threshold_is_narrow_and_proof_sensitive():
    options = {
        "source_stock": 1, "stored_stock": 2, "minimum_stock": 1,
        "has_synonym_group": False,
        "ledger_status": "CONDITIONAL_MISMATCH_EVENT_LEDGER",
    }
    check = independent_minimum_stock_evidence(**options)
    assert check["expected_low_stock"] is True
    assert check["stored_snapshot_low_stock"] is False
    assert check["comparison"] == "CONDITIONAL_MINIMUM_THRESHOLD_MISMATCH"
    assert independent_minimum_stock_evidence(**{**options, "stored_stock": 1})["comparison"] == "CONDITIONAL_MINIMUM_THRESHOLD_MATCH"
    assert independent_minimum_stock_evidence(**{**options, "minimum_stock": None})["comparison"] == "NOT_PROVEN_MINIMUM_STOCK_UNSET"
    assert independent_minimum_stock_evidence(**{**options, "has_synonym_group": True})["comparison"] == "NOT_PROVEN_SYNONYM_GROUP"
    assert independent_minimum_stock_evidence(**{**options, "ledger_status": "NOT_PROVEN_UNKNOWN_EVENT_TYPE"})["comparison"] == "NOT_PROVEN_STOCK_RECONSTRUCTION"


def test_cadence_independent_of_stock_classification_and_same_day_duplicates():
    from app.maintenance.pr732_independent_stock_audit import _conditional_cadence
    days = ["2026-01-01", "2026-01-01", "2026-01-05", "2026-01-10"]
    stored = {"purchase_day_count": 3, "first_purchase_date": "2026-01-01",
              "last_purchase_date": "2026-01-10", "average_repurchase_interval_days": "4.500"}
    assert _conditional_cadence(days, stored) == (4.5, True)
    assert _conditional_cadence(days, stored, blocked=True) == (None, None)
    assert _conditional_cadence(days[:2], stored) == (None, None)
    assert _conditional_cadence(days, None) == (4.5, False)
    assert _conditional_cadence(days, {**stored, "purchase_day_count": 2}) == (4.5, False)
    assert _conditional_cadence(days, {**stored, "average_repurchase_interval_days": "NaN"}) == (4.5, False)


def test_identity_evidence_distinguishes_missing_catalog_only_and_invalid_household_links():
    from app.maintenance.pr732_independent_stock_audit import _identity_evidence_for_line
    articles = {"owned": {"status": "active", "global_product_id": "p"},
                "inactive": {"status": "inactive", "global_product_id": "p"}}
    catalog = {"p": ["owned"]}
    row = {"article_match_status": "matched", "matched_global_product_id": "p",
           "matched_catalog_status": "active"}
    assert _identity_evidence_for_line({}, articles, catalog) == (None, "no_household_or_catalog_link")
    assert _identity_evidence_for_line(row, articles, catalog) == (None, "catalog_link_unique_household_candidate")
    assert _identity_evidence_for_line(row, articles, {"p": ["owned", "other"]}) == (None, "catalog_link_multiple_household_candidates")
    assert _identity_evidence_for_line({**row, "matched_article_id": "owned"}, articles, catalog) == ("owned", "persisted_household_match")
    assert _identity_evidence_for_line({**row, "matched_article_id": "foreign"}, articles, catalog) == (None, "household_link_not_owned_or_missing")
    assert _identity_evidence_for_line({**row, "matched_article_id": "inactive"}, articles, catalog) == (None, "household_link_inactive")
    assert _identity_evidence_for_line({**row, "matched_article_id": "owned", "matched_global_product_id": "other"}, articles, catalog) == (None, "household_catalog_link_conflict_or_inactive")


def test_source_proof_requires_matching_bytes_within_explicit_isolated_root(tmp_path):
    import hashlib
    from app.maintenance.pr732_independent_stock_audit import _receipt_file_proof
    receipt = tmp_path / "synthetic.json"
    receipt.write_bytes(b"synthetic")
    digest = hashlib.sha256(b"synthetic").hexdigest()
    assert _receipt_file_proof(receipt, digest) == "path_outside_backend_receipt_storage"
    assert _receipt_file_proof(receipt, digest, source_roots=(tmp_path,)) == "source_sha256_verified"
    receipt.write_bytes(b"changed")
    assert _receipt_file_proof(receipt, digest, source_roots=(tmp_path,)) == "source_sha256_mismatch"


class _SynonymAuditRows:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _SynonymAuditConnection:
    def __init__(self, links):
        self.links = links

    def execute(self, statement):
        sql = str(statement)
        assert "FROM article_synonym_links sl" in sql
        assert "TRIM(sl.confirmed_by) <> ''" in sql
        return _SynonymAuditRows([
            link for link in self.links if str(link.get("confirmed_by") or "").strip()
        ])


def _synonym_link(a, b, actor="reviewer", left="active", right="active"):
    return {
        "left_product_id": a, "right_product_id": b,
        "confirmed_by": actor, "left_status": left, "right_status": right,
    }


def _synonym_article(product):
    return {"global_product_id": product, "status": "active"}


def test_readonly_synonym_audit_unions_verified_transitive_purchase_days():
    from app.maintenance.pr732_independent_stock_audit import (
        independent_confirmed_synonym_groups, _conditional_cadence,
    )
    owned = {"a": _synonym_article("A"), "b": _synonym_article("B"),
             "c": _synonym_article("C")}
    db = _SynonymAuditConnection([
        _synonym_link("A", "B"), _synonym_link("B", "C"),
        _synonym_link("C", "D", actor=""),  # never accepted as confirmed
    ])
    groups, unresolved, linked = independent_confirmed_synonym_groups(db, owned)
    assert groups == {"a": ("a", "b", "c"), "b": ("a", "b", "c"),
                      "c": ("a", "b", "c")}
    assert not unresolved and linked == {"a", "b", "c"}
    dates = sorted({"2026-03-01", "2026-03-04", "2026-03-08"})
    expected = {"purchase_day_count": 3, "average_repurchase_interval_days": "3.5",
                "first_purchase_date": dates[0], "last_purchase_date": dates[-1]}
    assert _conditional_cadence(dates, expected) == (3.5, True)


def test_independent_synonym_audit_rejects_inactive_and_duplicate_identities():
    from app.maintenance.pr732_independent_stock_audit import (
        independent_confirmed_synonym_groups,
    )
    db = _SynonymAuditConnection([
        _synonym_link("A", "B", right="inactive")
    ])
    owned = {"a": _synonym_article("A"), "b": _synonym_article("B")}
    groups, unresolved, linked = independent_confirmed_synonym_groups(db, owned)
    assert groups == {} and unresolved == {"a", "b"} and linked == {"a", "b"}
    db = _SynonymAuditConnection([_synonym_link("A", "B")])
    owned["a-duplicate"] = _synonym_article("A")
    groups, unresolved, _ = independent_confirmed_synonym_groups(db, owned)
    assert groups == {} and unresolved == {"a", "a-duplicate", "b"}


def test_independent_synonym_audit_fails_closed_for_other_household():
    from app.maintenance.pr732_independent_stock_audit import (
        independent_confirmed_synonym_groups,
    )
    # The caller supplies only the owner-scoped household_articles result.
    db = _SynonymAuditConnection([_synonym_link("A", "B")])
    groups, unresolved, linked = independent_confirmed_synonym_groups(
        db, {"my-a": _synonym_article("A")}
    )
    assert groups == {} and unresolved == set() and linked == {"my-a"}


def test_independent_bijna_op_baseline_forecast_is_conditional_not_ui_proof():
    from datetime import date
    from app.maintenance.pr732_independent_stock_audit import (
        independent_baseline_replacement_forecast as forecast,
    )
    purchase_days = [
        ("2026-01-01", 2),
        ("2026-01-11", 1),
        ("2026-01-11", 2),
    ]
    args = {
        "cadence_verified": True,
        "current_stock": 3,
        "minimum_stock": 1,
        "mode": "consume_all_existing_before_purchase",
        "horizon_days": 8,
        "today": date(2026, 1, 12),
    }
    result = forecast(purchase_days, **args)
    assert result["status"] == "CONDITIONAL_ORIGINAL_PURCHASE_FORECAST_NOT_UI_VERIFIED"
    assert result["source_purchase_days"] == 2  # one repeat, not three
    assert result["predicted_quantity_at_horizon"] == "0.300"
    assert result["low_stock_at_horizon"] is True
    assert forecast(purchase_days, **{**args, "horizon_days": 5})[
        "low_stock_at_horizon"] is False
    assert forecast(purchase_days, **{**args, "cadence_verified": False}) is None
    assert forecast(purchase_days, **{**args, "mode": "none"}) is None
    # No explicit minimum: the existing runtime still forecasts to zero.
    default_threshold = forecast(purchase_days, **{**args, "minimum_stock": None})
    assert default_threshold["forecast_threshold_basis"] == "implicit_zero"
    assert default_threshold["low_stock_at_horizon"] is False
    assert forecast(purchase_days, **{**args, "minimum_stock": None, "horizon_days": 9})[
        "low_stock_at_horizon"] is True
    assert forecast(purchase_days, **{**args, "minimum_stock": "invalid"}) is None
    assert forecast(purchase_days, **{**args, "current_stock": 2}) is None
    assert forecast(purchase_days, **{**args, "current_stock": 0}) is None
    # The complete verified calendar extends the interval; old purchases
    # must not inflate latest physical volume or opening stock.
    older_calendar = ["2025-12-02", "2026-01-01", "2026-01-11"]
    older = forecast(purchase_days, **args, verified_purchase_days=older_calendar)
    assert older["source_purchase_days"] == 3
    assert older["predicted_quantity_at_horizon"] == "1.650"
    assert older["low_stock_at_horizon"] is False
    assert forecast(purchase_days, **args, verified_purchase_days=["2025-12-02", "2026-01-11"]) is None
    assert forecast(purchase_days, **args, verified_purchase_days=older_calendar + ["2026-01-12"]) is None
    assert forecast(purchase_days, **{**args, "today": date(2025, 12, 31)}) is None
    assert forecast(purchase_days[:1], **args) is None
    # Even long-expired opening stock can generate only future unmet demand.
    overdue = forecast(purchase_days, **{**args, "today": date(2027, 1, 11)})
    assert overdue["predicted_quantity_at_horizon"] == "-2.400"
    assert overdue["low_stock_at_horizon"] is True


def test_independent_multipack_count_is_not_inner_count_or_mass():
    for quantity, unit, expected in (
        ("2", "4 x 1.5 l", 2), ("3", "2 x 500 g", 3),
        ("6", "10 st 5 l", 6), ("1", "4 x 1,5 l", 1),
    ):
        assert classify_package_count(quantity, unit, digital=True) == (
            expected, "proven_count_of_packages",
        )
        assert classify_package_count(quantity, unit, digital=False)[0] is None
    for quantity, unit in (("2.5", "4 x 1.5 l"), ("0", "2 x 500 g"),
                           ("-1", "2 x 500 g"), ("1", "99 korting"),
                           ("1", "2 x 500 g unknown")):
        assert classify_package_count(quantity, unit, digital=True)[0] is None


def test_independent_explicit_count_units_are_not_mass_or_unknown():
    from app.services.receipt_weight_party import stock_units_for_receipt

    # Compare independently calculated outputs, not the writer implementation
    # inside the audit. Every explicit count must remain a count.
    for unit in ("pak", "pakken", "verpakking", "verpakkingen", "blik",
                 "blikken", "pot", "potten", "fles", "flessen", "zak", "zakken",
                 "doos", "dozen", "rol", "rollen", "tube", "tubes", "bus",
                 "bussen", "bak", "bakje", "bakjes", "tray", "trays", "set", "sets"):
        for digital in (True, False):
            assert classify_package_count("2", unit, digital=digital) == (
                2, "proven_count_of_packages",
            )
            assert stock_units_for_receipt("2", unit, historical=True,
                                          digital_receipt=digital) == 2
            assert classify_package_count("2.5", unit, digital=digital)[0] is None
            assert classify_package_count("0", unit, digital=digital)[0] is None
    for unit in ("kilograms", "grams"):
        assert classify_package_count("0.5", unit, digital=True) == (
            1, "proven_weight_party",
        )
    for unit in ("unknown", "korting", "ml", "l"):
        assert classify_package_count("2", unit, digital=True)[0] is None

def test_independent_group_replacement_uses_latest_day_native_counts():
    from app.maintenance.pr732_independent_stock_audit import _replacement_group_projection
    purchases = {"a": [("2026-01-01", 1)], "b": [("2026-02-01", 2), ("2026-02-01", 1)]}
    assert _replacement_group_projection(("a", "b"), purchases) == {"a": 0, "b": 3}
    purchases["a"].append(("2026-02-01", 4))
    assert _replacement_group_projection(("a", "b"), purchases) == {"a": 4, "b": 3}


def test_outside_window_purchases_do_not_block_independent_opening_stock():
    from app.maintenance.pr732_independent_stock_audit import (
        _blocks_initial_baseline, _simple_daily_projection, replay_independent_signed_stock_events,
    )
    for reason in (None, "outside_initial_stock_reference_window",
                   "current_receipt_not_initial_historical_stock", "nonphysical_or_nonstock_line",
                   "deleted_source_line", "duplicate_original_receipt", "explicit_direct_consumption"):
        assert not _blocks_initial_baseline(reason)
    for reason in ("purchase_date_missing_from_source", "unverified_purchase_date",
                   "original_source_file_unverified", "unverified_household_or_catalog_identity",
                   "historical_parse_status_ineligible", "unknown_future_reason"):
        assert _blocks_initial_baseline(reason)
    opening = _simple_daily_projection([("2026-01-01", 3), ("2026-01-04", 2)],
                                       "consume_all_existing_before_purchase")
    assert opening == 2
    # A subsequent receipt is outside the opening-stock projection; its
    # movements and a manual adjustment belong to the separate signed ledger.
    calculated, verdict = replay_independent_signed_stock_events(
        expected_baseline=opening, stored_baseline=2, baseline_event_consistent=True,
        baseline_event_id="base", current_snapshot=5, events=[
            {"id": "base", "event_type": "baseline", "source": "historical_auto_stock", "quantity": 2},
            {"id": "purchase", "event_type": "purchase", "quantity": 4},
            {"id": "manual", "event_type": "manual_adjustment", "quantity": -1},
        ])
    assert calculated == 5
    assert verdict == "CONDITIONAL_MATCH_EVENT_LEDGER"


def test_unverified_purchase_day_cannot_exclude_opening_stock():
    from app.maintenance.pr732_independent_stock_audit import _verified_purchase_day, _blocks_initial_baseline
    for value, source in (("2027-01-01", "import_default"), ("2024-01-01", " IMPORT_DEFAULT "),
                          ("2026-02-30", "receipt"), ("not-a-date", "receipt"), (None, None)):
        day, reason = _verified_purchase_day(value, source)
        assert day is None and _blocks_initial_baseline(reason)
    assert _verified_purchase_day("2026-12-13T10:00:00", "receipt") == ("2026-12-13", None)


def test_missing_default_date_retains_explicit_missing_reason():
    from app.maintenance.pr732_independent_stock_audit import _verified_purchase_day
    assert _verified_purchase_day(None, "import_default") == (None, "purchase_date_missing_from_source")


def test_independent_audit_excludes_deleted_edges_without_new_transitive_links():
    from app.maintenance.pr732_independent_stock_audit import independent_confirmed_synonym_groups
    db = _SynonymAuditConnection([
        _synonym_link("A", "B"),
        _synonym_link("B", "C", right="deleted"),
        _synonym_link("C", "D", left="deleted"),
    ])
    owned = {key.lower(): _synonym_article(key) for key in "ABCD"}
    groups, unresolved, linked = independent_confirmed_synonym_groups(db, owned)
    assert groups == {"a": ("a", "b"), "b": ("a", "b")}
    assert not unresolved and linked == {"a", "b"}


def test_current_cadence_requires_exact_booked_source_and_deduplicates_days():
    from app.maintenance.pr732_independent_stock_audit import (
        _verified_current_cadence_day, _conditional_cadence,
    )
    event = dict(id="event", household_article_id="article", event_type="purchase",
                 source="store_import", quantity=1, purchase_date="2026-02-01",
                 source_reference="receipt:receipt", source_line_id="import", article_number="123")
    link = dict(import_line_id="import", event_id="event", import_article_id="article",
                import_sku="123", external_line_ref="receipt-line:line",
                quantity_raw=1, unit_raw="stuk", batch_reference="receipt:receipt",
                event_reference_count=1, source_line_count=1)
    source = dict(article_id="article", day="2026-02-01", quantity=1, digital=True, sku="123")
    sources = {("receipt:receipt", "receipt-line:line"): source}
    day = _verified_current_cadence_day(event, [link], sources)
    assert day == "2026-02-01"
    stored = dict(purchase_day_count=2, first_purchase_date="2026-01-01",
                  last_purchase_date="2026-02-01", average_repurchase_interval_days="31.000")
    assert _conditional_cadence(["2026-01-01", day, day], stored) == (31.0, True)
    assert _verified_current_cadence_day(event, [], sources) is None
    assert _verified_current_cadence_day(event, [link, link], sources) is None
    assert _verified_current_cadence_day(event, [link], {}) is None
    for changes in (dict(source_line_id="line"), dict(source_reference="receipt:other"),
                    dict(purchase_date="2026-02-02"), dict(quantity=2),
                    dict(household_article_id="other"), dict(event_type="auto_repurchase"),
                    dict(source="manual"), dict(article_number="456")):
        assert _verified_current_cadence_day({**event, **changes}, [link], sources) is None
    for changes in (dict(import_article_id="other"), dict(event_reference_count=2),
                    dict(source_line_count=2), dict(quantity_raw=2), dict(import_sku="456"),
                    dict(external_line_ref="receipt-line:other")):
        assert _verified_current_cadence_day(event, [{**link, **changes}], sources) is None


def test_first_current_receipt_ledger_requires_every_exact_source_and_no_other_movements():
    from app.maintenance.pr732_independent_stock_audit import replay_current_receipt_only_stock
    from decimal import Decimal
    source = ("receipt:r", "receipt-line:l")
    event = {"id": "e", "event_type": "purchase", "source": "store_import", "quantity": "2"}
    args = dict(events=[event], verified_events={"e": {"source_key": source, "day": "2026-12-15", "quantity": 2}},
                required_sources={source}, current_snapshot="2",
                mode="consume_all_existing_before_purchase")
    assert replay_current_receipt_only_stock(**args) == (
        Decimal(2), "CONDITIONAL_MATCH_CURRENT_PURCHASE_LEDGER")
    assert replay_current_receipt_only_stock(**dict(args, current_snapshot="1")) == (
        Decimal(2), "CONDITIONAL_MISMATCH_CURRENT_PURCHASE_LEDGER")
    for changes in (
        {"required_sources": {source, ("receipt:r", "receipt-line:missing")}},
        {"verified_events": {}}, {"events": [event, event]},
        {"events": [dict(event, event_type="manual_adjustment")]},
        {"events": [dict(event, quantity="-2")]},
        {"events": [dict(event, quantity="3")]},
        {"events": [event, dict(event, id="unknown")]},
        {"mode": "direct_consumption"},
    ):
        assert replay_current_receipt_only_stock(**dict(args, **changes))[0] is None
    other = ("receipt:r2", "receipt-line:l2")
    twice = dict(args, events=[event, dict(event, id="e2")], required_sources={source, other},
                 verified_events={**args["verified_events"],
                                  "e2": {"source_key": other, "day": "2026-12-16", "quantity": 2}},
                 current_snapshot="4")
    assert replay_current_receipt_only_stock(**twice)[0] is None
    assert replay_current_receipt_only_stock(**dict(twice, mode="none")) == (
        Decimal(4), "CONDITIONAL_MATCH_CURRENT_PURCHASE_LEDGER")

"""Conservative central catalog or independently verified source GTIN policy."""
from app.services.historical_household_duplicate_repair import _comparable, UnsafeHistoricalMerge


def make_record(**kw):
    return {
        "global_product_id": "catalog-1", "barcode": None,
        "custom_name": None, "article_group_id": None,
        "default_inventory_handling": "STOCK", "consumable": None,
        "min_stock": None, "ideal_stock": None,
        **kw,
    }


def test_only_confirmed_catalog_identity_may_be_considered():
    assert _comparable(make_record(), make_record()) is True
    assert _comparable(make_record(), make_record(global_product_id="catalog-2")) is False
    assert _comparable(make_record(), make_record(global_product_id=None)) is False


def test_manual_settings_and_barcode_conflicts_block_merge():
    first = make_record()
    assert not _comparable(first, make_record(custom_name="Mijn afwijkende product"))
    assert not _comparable(first, make_record(article_group_id="manual-group"))
    assert not _comparable(first, make_record(min_stock=3))
    assert not _comparable(first, make_record(barcode="8712345678901"))
    assert not _comparable(make_record(consumable=False), make_record(consumable=True))
    assert not _comparable(make_record(default_inventory_handling="STOCK"),
                           make_record(default_inventory_handling="DIRECT_CONSUMPTION"))


def test_identical_explicit_product_attributes_do_not_block():
    first = make_record(custom_name="Houdbaar", min_stock=2, consumable=True)
    second = make_record(custom_name="Houdbaar", min_stock=2, consumable=True)
    assert _comparable(first, second)


def test_uncataloged_merge_needs_independent_verified_gtin():
    first = make_record(global_product_id=None, barcode=None)
    second = make_record(global_product_id=None, barcode=None)
    proof = "04006381333931"
    assert not _comparable(first, second)
    assert _comparable(first, second, trusted_gtin=proof)
    assert not _comparable(first, make_record(global_product_id="catalog-1"), trusted_gtin=proof)
    assert not _comparable(first, make_record(global_product_id=None, min_stock=2), trusted_gtin=proof)
    assert not _comparable(first, make_record(global_product_id=None, barcode="5901234123457"), trusted_gtin=proof)
    assert _comparable(first, make_record(global_product_id=None, barcode="4006381333931"), trusted_gtin=proof)


def test_verified_gtin_requires_household_bound_independent_sources_and_no_conflict():
    from app.services.historical_verified_receipt_gtin import verified_uncataloged_groups

    class Result:
        def __init__(self, rows):
            self.rows = rows
        def mappings(self):
            return self
        def all(self):
            return self.rows

    class Connection:
        def __init__(self, rows):
            self.rows = rows
        def execute(self, stmt, params):
            sql = str(stmt)
            assert "rt.household_id=:household_id" in sql
            assert "rs.source_path IN ('ah','jumbo')" in sql
            assert params["household_id"] == "first"
            return Result(self.rows)

    articles = [
        {"id": "a", "global_product_id": None, "barcode": None},
        {"id": "b", "global_product_id": None, "barcode": None},
        {"id": "foreign", "global_product_id": "catalog", "barcode": None},
    ]
    evidence = [
        {"matched_article_id": "a", "barcode": "4006381333931",
         "matched_global_product_id": None, "source_path": "ah"},
        {"matched_article_id": "b", "barcode": "4006381333931",
         "matched_global_product_id": None, "source_path": "jumbo"},
    ]
    assert verified_uncataloged_groups(
        Connection(evidence), household_id="first", cutoff="2026-11-28",
        articles=articles,
    ) == [(articles[:2], "04006381333931")]
    conflicting = [*evidence, {**evidence[-1], "barcode": "5901234123457"}]
    assert verified_uncataloged_groups(
        Connection(conflicting), household_id="first", cutoff="2026-11-28",
        articles=articles,
    ) == []
    unverified = [*evidence[:-1], {**evidence[-1], "barcode": "4006381333930"}]
    assert verified_uncataloged_groups(
        Connection(unverified), household_id="first", cutoff="2026-11-28",
        articles=articles,
    ) == []


def test_catalog_group_checks_retained_anchor_for_conflicting_source(monkeypatch):
    from app.services import historical_household_duplicate_repair as repair

    checked = []

    def source_ok(_conn, household_id, article_id, product_id):
        checked.append((household_id, article_id, product_id))
        return article_id != "retained"

    monkeypatch.setattr(repair, "_receipt_source_consistent", source_ok)
    assert not repair._all_member_receipt_sources_consistent(
        object(), "home-1", [{"id": "retained"}, {"id": "retired"}], "catalog-1",
    )
    assert checked == [("home-1", "retained", "catalog-1")]


def test_uncataloged_source_with_valid_and_invalid_gtin_is_not_merge_proof():
    from app.services.historical_verified_receipt_gtin import verified_uncataloged_groups

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class Conn:
        def execute(self, _query, _params):
            return Result([
                {"matched_article_id": "a", "barcode": "4006381333931",
                 "matched_global_product_id": None, "source_path": "ah"},
                {"matched_article_id": "a", "barcode": "4006381333930",
                 "matched_global_product_id": None, "source_path": "ah"},
                {"matched_article_id": "b", "barcode": "4006381333931",
                 "matched_global_product_id": None, "source_path": "jumbo"},
            ])

    articles = [
        {"id": "a", "global_product_id": None, "barcode": None},
        {"id": "b", "global_product_id": None, "barcode": None},
    ]
    assert verified_uncataloged_groups(
        Conn(), household_id="home-1", cutoff="2026-11-28", articles=articles,
    ) == []


def test_confirmed_catalog_tuple_can_reconcile_unlinked_owner_but_preserves_preferences():
    anchor = make_record()
    unlinked = make_record(global_product_id=None)
    assert _comparable(anchor, unlinked, confirmed_catalog=True)
    assert not _comparable(anchor, {**unlinked, "favorite_store": "Lidl"}, confirmed_catalog=True)
    assert not _comparable(anchor, {**unlinked, "consumable": False}, confirmed_catalog=True)


def test_restricted_circulation_gtin_never_merges_across_retailers():
    """AH + Jumbo do not make a checksum-valid shop-internal code global proof."""
    from app.services.barcode_identity_service import validate_barcode
    from app.services.barcode_scope_service import classify_barcode_scope
    from app.services.gtin_validation_service import calculate_gtin_check_digit
    from app.services.historical_verified_receipt_gtin import verified_uncataloged_groups

    class Rows:
        def __init__(self, values):
            self.values = values

        def mappings(self):
            return self

        def all(self):
            return self.values

    class Conn:
        def __init__(self, barcode):
            self.barcode = barcode

        def execute(self, sql, params):
            assert "rt.household_id=:household_id" in str(sql)
            assert params["household_id"] == "own-household"
            assert set(params["article_ids"]) == {"first", "second"}
            return Rows([
                {"matched_article_id": "first", "barcode": self.barcode,
                 "matched_global_product_id": None, "source_path": "ah"},
                {"matched_article_id": "second", "barcode": self.barcode,
                 "matched_global_product_id": None, "source_path": "jumbo"},
            ])

    # Both 02 and 20 are GS1 restricted circulation, despite a valid checksum.
    for prefix in ("02", "20", "29"):
        body = prefix + "0" * 10
        restricted = body + str(calculate_gtin_check_digit(body))
        assert validate_barcode(restricted, "gtin")["valid"]
        assert classify_barcode_scope(restricted)["scope"] == "restricted"
        for stored in (None, restricted):
            articles = [
                {"id": "first", "global_product_id": None, "barcode": stored},
                {"id": "second", "global_product_id": None, "barcode": stored},
            ]
            assert verified_uncataloged_groups(
                Conn(restricted), household_id="own-household",
                cutoff="2026-11-28", articles=articles,
            ) == []


def test_confirmed_tuple_can_establish_missing_household_anchor():
    from app.services.historical_household_duplicate_repair import _catalog_tuple_groups

    first = make_record(id="a", global_product_id=None)
    second = make_record(id="b", global_product_id=None)
    assert _catalog_tuple_groups({}, {"catalog-1": [second, first]}) == [
        ([first, second], "confirmed_catalog_tuple_new_anchor", "catalog-1")
    ]
    assert _catalog_tuple_groups({}, {"catalog-1": [first]}) == [
        ([first], "confirmed_catalog_tuple_new_anchor", "catalog-1")
    ]
    assert _catalog_tuple_groups({}, {"catalog-1": [
        first, {**second, "barcode": "4006381333931"}
    ]}) == []
    anchor = make_record(id="existing")
    assert _catalog_tuple_groups({"catalog-1": [anchor]}, {"catalog-1": [first]}) == [
        ([anchor, first], "confirmed_catalog_tuple", "catalog-1")
    ]
    assert _catalog_tuple_groups({"catalog-1": [anchor, anchor]}, {"catalog-1": [first]}) == []


def test_catalog_repair_considers_exact_numberless_proof_not_numbered_fallback(monkeypatch):
    from app.services import historical_household_duplicate_repair as repair
    from app.services import receipt_stock_review_service as review
    from app.services.historical_household_stock_source import _HISTORICAL_ARTICLE_SOURCE_SQL

    base = {"matched_article_id": "private", "line_id": "line",
            "source_type": "retailer_api", "source_provider": "lidl",
            "sha256_hash": "source", "line_role": "product", "inventory_eligible": True,
            "quantity": 2, "unit": "stuk", "raw_label": "Melk",
            "external_article_code": None, "matched_global_product_id": None}
    class Rows:
        def __init__(self, rows): self.rows = rows
        def mappings(self): return self
        def all(self): return self.rows
        def scalars(self): return self
    class Conn:
        def execute(self, stmt, params):
            assert params["household_id"] == "home"
            if "SELECT rtl.id FROM" in str(stmt):
                return Rows(["line"])
            assert str(stmt) == _HISTORICAL_ARTICLE_SOURCE_SQL
            return Rows([base])
    originals = [make_record(id="private", global_product_id=None)]
    seen = []
    def exact(conn, **kw):
        seen.append(kw)
        return "catalog-1" if kw["sku"] == "" else None
    monkeypatch.setattr(review, "_confirmed_catalog_product_for_receipt", exact)
    assert repair._confirmed_catalog_candidates(Conn(), "home", "2026-12-10", originals) == [
        (originals, "confirmed_catalog_tuple_new_anchor", "catalog-1"),
    ]
    assert seen == [{"store": "lidl", "sku": "", "name": "Melk", "barcode": ""}]
    monkeypatch.setattr(review, "_confirmed_catalog_product_for_receipt", lambda *a, **k: None)
    assert repair._confirmed_catalog_candidates(Conn(), "home", "2026-12-10", originals) == []


def test_split_requires_two_exact_purchase_sources_without_consumption():
    import copy
    import pytest
    from app.maintenance.repair_mixed_receipt_article import validate_allocation
    lines = [
        {"retailer": "ah", "sku": sku, "barcode": None, "confirmed_catalog_id": None,
         "event_id": "e"+sku, "line_id": "l"+sku, "source_reference": "receipt:test",
         "quantity_raw": 1, "unit_raw": "", "receipt_quantity": 1, "receipt_unit": "",
         "line_price_raw": price}
        for sku, price in (("100", "0.55"), ("200", "0.49"))
    ]
    events = [
        {"id": row["event_id"], "event_type": "purchase", "source": "store_import",
         "article_number": row["sku"], "quantity": 1, "location_id": None,
         "source_reference": row["source_reference"], "source_line_id": row["line_id"],
         "price": row["line_price_raw"]}
        for row in lines
    ]
    stock = [{"status": "active", "space_id": None, "sublocation_id": None, "aantal": 2}]
    validate_allocation(lines, events, stock)
    for key, value in (("event_type", "consume"), ("source_line_id", "other"), ("quantity", 2)):
        broken = copy.deepcopy(events)
        broken[0][key] = value
        with pytest.raises(ValueError):
            validate_allocation(lines, broken, stock)
    for key, value in (("confirmed_catalog_id", "catalog"), ("sku", "200"), ("barcode", "123")):
        broken = copy.deepcopy(lines)
        broken[0][key] = value
        with pytest.raises(ValueError):
            validate_allocation(broken, events, stock)
    with pytest.raises(ValueError):
        validate_allocation(lines, events, [{**stock[0], "aantal": 1}])


def test_partial_catalog_repair_preserves_confirmed_anchor_and_rejects_conflict():
    from app.maintenance.repair_mixed_receipt_article import classify_partial_catalog_sources
    base = {"retailer": "ah", "household_catalog_id": "catalog",
            "persisted_catalog_id": "catalog", "barcode": None, "label": "PRODUCT"}
    proven = {**base, "sku": "100", "confirmed_catalog_id": "catalog"}
    unproven = {**base, "sku": "200", "confirmed_catalog_id": None}
    result = classify_partial_catalog_sources([proven, unproven])
    assert result == {"anchor": "catalog", "proven": [proven], "unproven": [unproven]}
    assert classify_partial_catalog_sources([proven]) is None
    assert classify_partial_catalog_sources([unproven]) is None
    assert classify_partial_catalog_sources([proven, {**unproven, "sku": "100"}]) is None
    assert classify_partial_catalog_sources([proven, {**unproven, "barcode": "123"}]) is None
    assert classify_partial_catalog_sources([proven, {**unproven, "confirmed_catalog_id": "other"}]) is None
    assert classify_partial_catalog_sources([proven, {**unproven, "persisted_catalog_id": "other"}]) is None
    assert classify_partial_catalog_sources([proven, {**unproven, "persisted_catalog_id": None}]) is not None


def test_exact_live_split_keeps_catalog_anchor_and_preserves_every_event():
    from app.maintenance.repair_mixed_receipt_article import allocate_exact_live_events
    from decimal import Decimal
    import pytest
    purchases = [
        dict(event_id="a", source_reference="receipt:1", line_id="l1", quantity=2, bucket="keep"),
        dict(event_id="b", source_reference="receipt:2", line_id="l2", quantity=1, bucket="move"),
    ]
    events = [
        dict(id="a", event_type="purchase", source="store_import", quantity=2, old_quantity=0,
             new_quantity=2, effective_at="1", location_id=None, source_reference="receipt:1",source_line_id="l1"),
        dict(id="b", event_type="purchase", source="store_import", quantity=1, old_quantity=2,
             new_quantity=3, effective_at="2", location_id=None, source_reference="receipt:2",source_line_id="l2"),
        dict(id="c", event_type="auto_repurchase", source="auto_repurchase",quantity=-1,old_quantity=3,
             new_quantity=2,effective_at="3",location_id=None,source_reference="receipt:1",source_line_id="l1"),
    ]
    result = allocate_exact_live_events(purchases,events,2)
    assert result["balances"] == {"keep": Decimal(1), "move": Decimal(1)}
    assert result["event_assignment"] == {"a":"keep","b":"move","c":"keep"}
    with pytest.raises(ValueError):
        allocate_exact_live_events(purchases,[*events[:2],{**events[2],"source_line_id":None}],2)
    with pytest.raises(ValueError):
        allocate_exact_live_events(purchases,[*events[:2],{**events[2],"event_type":"consume"}],2)
    with pytest.raises(ValueError):
        allocate_exact_live_events(purchases,events,3)
    with pytest.raises(ValueError):
        allocate_exact_live_events(purchases,[*events[:2],{**events[2],"quantity":-3,"new_quantity":0}],0)


def test_mixed_historical_deduction_requires_exact_saved_booking():
    from app.maintenance.repair_mixed_receipt_article import prove_mistaken_automatic_deduction
    from decimal import Decimal
    import pytest
    purchase = dict(id="p",household_article_id="anchor",created_at="same-transaction",
                    purchase_date="2026-01-02",source_reference="receipt:r",source_line_id="line")
    deduction = dict(id="d",event_type="auto_repurchase",source="auto_repurchase",
                     created_at="same-transaction",purchase_date="2026-01-02",
                     source_reference=None,source_line_id=None,quantity=-1,old_quantity=2,new_quantity=1)
    proof = dict(purchase_event_id="p",purchase_event_created=True,auto_consume_event_created=True,
                 auto_consume_should_apply=True,auto_consume_event_id="d",resolved_article_id="anchor",
                 auto_consume_effective_mode="consume_all_existing_before_purchase",
                 auto_consume_applied_deduction_quantity=1)
    assert prove_mistaken_automatic_deduction(purchase,proof,deduction) == Decimal(1)
    for changed in ({"id":"other"},{"source":"manual"},{"created_at":"later"},{"quantity":-2},
                    {"source_line_id":"other-line"}):
        with pytest.raises(ValueError):
            prove_mistaken_automatic_deduction(purchase,proof,{**deduction,**changed})
    with pytest.raises(ValueError):
        prove_mistaken_automatic_deduction(purchase,{**proof,"auto_consume_event_id":"other"},deduction)


def test_exhausted_owned_baseline_allows_missing_projection_only_with_exact_deduction():
    from app.maintenance.repair_mixed_receipt_article import _baseline_and_stock
    from decimal import Decimal
    import pytest
    base = dict(id="opening",household_id="h",household_article_id="a",article_id="a",
                event_type="baseline",source="historical_auto_stock",source_reference="historical-auto:h:a",
                effective_at="2026-01-01",quantity=1,old_quantity=0,new_quantity=1,location_id=None)
    deduction = dict(id="deduct",household_id="h",household_article_id="a",article_id="a",
                     event_type="auto_repurchase",source="auto_repurchase",quantity=-1,
                     old_quantity=1,new_quantity=0,location_id=None)
    detail = dict(baselines=[dict(inventory_event_id="opening",inventory_id="removed",
                                  quantity=1,first_current_purchase_date="2026-01-01")],
                  events=[base,deduction],stock=[],manual_override_absent=True,
                  unknown_references_absent=True)
    args = dict(household_id="h",article_id="a",cutoff="2026-01-01")
    assert _baseline_and_stock(detail,**args,exhausted_deduction=deduction)[1:] == (Decimal(1),Decimal(0))
    with pytest.raises(ValueError):
        _baseline_and_stock(detail,**args)
    for changed in (dict(quantity=-2),dict(new_quantity=1),dict(source="manual"),dict(household_id="other")):
        wrong = {**deduction,**changed}
        with pytest.raises(ValueError):
            _baseline_and_stock({**detail,"events":[base,wrong]},**args,exhausted_deduction=wrong)
    with pytest.raises(ValueError):
        _baseline_and_stock({**detail,"events":[base,deduction,{**deduction,"id":"later"}]},
                            **args,exhausted_deduction=deduction)

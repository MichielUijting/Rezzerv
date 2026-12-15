"""PR3: read-only evidence, household mode, and no manual receipt approval."""
from datetime import date

from app.services import historical_household_stock_source as source

CUTOFF = date(2026, 11, 20)


class Rows:
    def __init__(self, values=None, value=None):
        self.values = values or []
        self.value = value

    def mappings(self):
        return self

    def all(self):
        return self.values

    def scalar_one_or_none(self):
        return self.value


class Conn:
    def __init__(self, receipts, *, mode="consume_all_existing_before_purchase",
                 overrides=None, consumable=1, article_name="Melk"):
        self.article_name = article_name
        self.receipts = receipts
        self.queries = []
        self.consumable = consumable
        self.settings = [
            {"setting_key": "consumable_auto_deduction_mode", "setting_value": mode}
        ]
        if overrides is not None:
            import json
            self.settings.append({
                "setting_key": "article_auto_consume_overrides",
                "setting_value": json.dumps(overrides),
            })

    def execute(self, stmt, args=None):
        sql = str(stmt)
        self.queries.append((sql, args))
        assert sql.lstrip().upper().startswith(("SELECT", "WITH RECURSIVE")), sql
        if sql.lstrip().upper().startswith("WITH RECURSIVE"):
            # One central product has no confirmed synonym edge. The live
            # resolver conservatively returns the single household article.
            return Rows([{"product_id": "gp-1", "existing_product_id": "gp-1",
                          "catalog_status": "active"}])
        if "FROM household_receipt_history_cutovers" in sql:
            return Rows(value=CUTOFF)
        if "FROM receipt_tables rt" in sql:
            return Rows(self.receipts)
        if "FROM household_articles ha" in sql:
            return Rows([{
                "id": "ha-1", "naam": self.article_name, "global_product_id": "gp-1",
                "consumable": self.consumable, "default_inventory_handling": "STOCK",
                "global_product_status": "active", "size_value": 1,
                "size_unit": "l",
            }])
        if "FROM household_settings" in sql:
            return Rows(self.settings)
        raise AssertionError("Unexpected SQL: " + sql)


def line(day, receipt, quantity, *, matched="ha-1", product="gp-1",
         role="product", unit="stuk", status="matched"):
    return {
        "receipt_table_id": receipt, "purchase_at": day,
        "purchase_at_source": "detected", "store_name": "Lidl",
        "sha256_hash": "sha-" + receipt,
        "line_id": receipt + "-1", "line_role": role,
        "inventory_eligible": role == "product",
        "article_match_status": status,
        "matched_article_id": matched,
        "matched_global_product_id": product,
        "quantity": quantity, "unit": unit,
        "product_id": product, "product_status": "active",
        "explicit_household_article_id": matched,
        "article_product_id": "gp-1",
        "article_status": "active",
    }


def test_unapproved_parsed_historical_receipts_are_usable_without_kassa_approval():
    sql = source._HISTORICAL_AUTO_SOURCE_SQL
    assert "rt.approved_at IS NOT NULL" not in sql
    assert "rt.parse_status" in sql
    conn = Conn([
        line("2026-11-01", "a", 2),
        line("2026-11-17", "b", 5),
    ])
    result = source.load_automatic_historical_stock(conn, household_id="home")
    assert result["status"] == "calculated"
    assert result["quantities"] == {"ha-1": 5}
    assert result["writes_inventory"] is False
    assert all(query.lstrip().upper().startswith(("SELECT", "WITH RECURSIVE")) for query, _ in conn.queries)
    assert conn.queries[1][1]["household_id"] == "home"


def test_article_override_and_consumable_precedence():
    rows = [
        line("2026-11-01", "a", 3),
        line("2026-11-15", "b", 4),
    ]
    for case, expected in (
        (Conn(rows, mode="none", overrides={"ha-1": "consume_all_existing_before_purchase"}), 4),
        (Conn(rows, mode="consume_all_existing_before_purchase",
              overrides={"ha-1": "none"}), 7),
        (Conn(rows, mode="consume_all_existing_before_purchase",
              overrides={"ha-1": "always_on"}), 4),
        (Conn(rows, mode="consume_all_existing_before_purchase", consumable=0), 7),
        (Conn(rows, mode="consume_all_existing_before_purchase", consumable=None), 4),
        # A non-food name without Catalogus classification is UNKNOWN, not No.
        (Conn(rows, mode="consume_all_existing_before_purchase",
              consumable=None, article_name="Onbekend artikel"), 4),
        # A separately configured positive article override beats explicit No.
        (Conn(rows, mode="consume_all_existing_before_purchase",
              consumable=0, overrides={"ha-1": "always_on"}), 4),
    ):
        result = source.load_automatic_historical_stock(case, household_id="home")
        assert result["quantities"]["ha-1"] == expected


def test_confirmed_catalog_product_match_can_resolve_unique_household_article():
    first = line("2026-11-01", "a", 2, matched=None, status="product_matched")
    second = line("2026-11-10", "b", 4, matched=None, status="product_matched")
    conn = Conn([first, second])
    result = source.load_automatic_historical_stock(conn, household_id="home")
    assert result["quantities"] == {"ha-1": 4}


def test_foreign_article_match_invalid_unit_and_nonphysical_are_excluded():
    rows = [
        line("2026-11-01", "a", 1, matched="foreign"),
        line("2026-11-02", "b", 2, role="financial"),
        line("2026-11-03", "c", 100, unit="ml"),
        line("2026-11-04", "d", 1, status="unmatched"),
        line("2026-11-05", "e", 3),
    ]
    result = source.load_automatic_historical_stock(Conn(rows), household_id="home")
    assert result["excluded_untrusted_rows"] == 4
    assert result["quantities"] == {"ha-1": 3}


def test_unknown_household_or_cross_household_not_resolved():
    conn = Conn([])
    try:
        source.load_automatic_historical_stock(conn, household_id="0")
    except ValueError:
        pass
    else:
        raise AssertionError("System household must never inherit stock")
    assert conn.queries == []


def test_missing_digital_unit_is_not_a_fractional_or_unknown_quantity():
    assert source._stock_units("1", None, digital_receipt=True) == 1
    assert source._stock_units("2", "", digital_receipt=True) == 2
    assert source._stock_units("0.5", None, digital_receipt=True) is None
    assert source._stock_units("1", None) is None
    assert source._stock_units(None, None, digital_receipt=True) is None


def test_digital_historical_line_with_private_article_and_no_unit_replays():
    row = line("2026-11-01", "a", 1, product=None, unit=None)
    row.update(source_type="retailer_api", source_provider="ah")
    result = source.load_automatic_historical_stock(Conn([row]), household_id="home")
    assert result["quantities"] == {"ha-1": 1}
    assert result["excluded_untrusted_rows"] == 0



def test_previous_calendar_year_is_included_even_outside_365_days():
    from app.services.receipt_historical_import_policy import historical_history_start_date
    assert historical_history_start_date(CUTOFF) == date(2025, 1, 1)
    assert historical_history_start_date(date(2026, 1, 1)) == date(2025, 1, 1)
    conn = Conn([
        line("2024-12-31", "old", 9),
        line("2025-01-01", "first", 2),
        line("2026-11-19", "last", 5),
        line("2026-11-20", "current", 10),
    ])
    result = source.load_automatic_historical_stock(conn, household_id="home")
    assert result["source_line_count"] == 2
    assert result["quantities"] == {"ha-1": 5}
    assert result["purchase_cadences"]["ha-1"]["purchase_day_count"] == 2
    assert conn.queries[1][1]["earliest_date"] == date(2025, 1, 1)


def test_partly_review_needed_digital_receipts_keep_proven_physical_lines():
    sql = source._HISTORICAL_AUTO_SOURCE_SQL
    assert "'review_needed'" in sql and "'partial'" in sql
    assert "rs.type = 'retailer_api'" in sql
    assert "rs.source_path IN ('ah', 'jumbo', 'lidl')" in sql
    assert "rt.approved_at IS NOT NULL" not in sql
    rows = [
        line("2025-06-01", "trusted-ah", 2),
        line("2025-06-02", "uncertain-lidl", 3, matched=None, product=None),
        line("2025-06-03", "financial-jumbo", 4, role="financial"),
        line("2025-06-04", "trusted-jumbo", 3),
    ]
    for row, provider in zip(rows, ("ah", "lidl", "jumbo", "jumbo")):
        row.update(source_type="retailer_api", source_provider=provider)
    result = source.load_automatic_historical_stock(Conn(rows), household_id="home")
    assert result["source_line_count"] == 2
    assert result["excluded_untrusted_rows"] == 2
    assert result["quantities"] == {"ha-1": 3}



def test_digital_package_description_is_a_count_of_proven_packages_only():
    # Lidl supplies the package SIZE as a unit label, not kilogram counts.
    assert source._stock_units("2", "1.5 l", digital_receipt=True) == 2
    assert source._stock_units("3", "500 g", digital_receipt=True) == 3
    assert source._stock_units("2", "pcs", digital_receipt=True) == 2
    assert source._stock_units("0.122", "0.122 kg", digital_receipt=True) == 1
    assert source._stock_units("122", "g") == 1
    assert source._stock_units("1.250", "kg") == 1
    assert source._stock_units("2.5", "stuk") is None
    assert source._stock_units("0.123", "0.122 kg", digital_receipt=True) is None
    assert source._stock_units("0", "kg") is None
    assert source._stock_units("1", "unknown", digital_receipt=True) is None
    assert source._stock_units("2", "1.5 l", digital_receipt=False) is None
    assert source._stock_units("0", "500 g", digital_receipt=True) is None


def test_lidl_valid_package_count_replays_not_a_weight_conversion():
    row = line("2025-06-01", "lidl-package", 2, unit="1.5 l")
    row.update(source_type="retailer_api", source_provider="lidl")
    result = source.load_automatic_historical_stock(Conn([row]), household_id="home")
    assert result["source_line_count"] == 1
    assert result["quantities"]["ha-1"] == 2


def test_historical_settings_reuse_live_normalization_for_quoted_values_and_overrides():
    rows = [line("2026-11-01", "a", 5), line("2026-11-15", "b", 2)]
    conn = Conn(rows, mode='"consume_all_existing_before_purchase"')
    assert source.load_automatic_historical_stock(conn, household_id="home")["quantities"] == {"ha-1": 2}
    conn = Conn(rows, mode="consume_all_existing_before_purchase",
                overrides={" ha-1 ": " ALWAYS_OFF "})
    assert source.load_automatic_historical_stock(conn, household_id="home")["quantities"] == {"ha-1": 7}


def test_historical_stock_settings_do_not_import_application(monkeypatch):
    import builtins
    original_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "app.main" or (name == "app" and "main" in (fromlist or ())):
            raise AssertionError("Read-only replay must not start the application")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    assert source._setting_modes(Conn([], mode='"consume_all_existing_before_purchase"',
                                      overrides={" ha-1 ": " ALWAYS_OFF "}), "home") == (
        "consume_all_existing_before_purchase", {"ha-1": "none"},
    )


def test_unknown_classification_follows_household_but_explicit_no_blocks():
    from app.services.product_day_auto_consume_service import resolve_auto_consume_effective_mode
    reset = "consume_all_existing_before_purchase"
    for article, expected in (
        ({"id": "a", "naam": "Hamer", "consumable": None}, reset),
        ({"id": "a", "naam": "Melk", "consumable": 0}, "none"),
        ({"id": "a", "naam": "Melk", "consumable": None}, reset),
        ({"id": "a", "naam": "Hamer", "consumable": 1}, reset),
    ):
        assert source._effective_mode(article, reset, {}) == expected
        assert resolve_auto_consume_effective_mode(
            reset, "follow_household", article["consumable"],
        ) == expected


def test_unidentified_hardware_names_remain_unknown_not_implicitly_false():
    from app.services.product_day_auto_consume_service import AUTO_CONSUME_ALL_EXISTING
    for name in ("Waterkoker", "Melkopschuimer", "Kaasschaaf", "Eiersnijder"):
        unknown = {"id": "ha", "naam": name, "consumable": None}
        # Names alone are not verified No-classifications: PO 14A applies
        # household automation to unknown; a user's explicit No still blocks.
        assert source._effective_mode(unknown, AUTO_CONSUME_ALL_EXISTING, {}) == AUTO_CONSUME_ALL_EXISTING
        manual_yes = {**unknown, "consumable": 1}
        assert source._effective_mode(manual_yes, AUTO_CONSUME_ALL_EXISTING, {}) == AUTO_CONSUME_ALL_EXISTING
        manual_no = {**unknown, "consumable": 0}
        assert source._effective_mode(manual_no, AUTO_CONSUME_ALL_EXISTING, {}) == "none"

def test_private_historical_household_id_requires_proven_match_status():
    """A stored article_id cannot promote an unmatched or pending receipt."""
    unresolved = [
        line("2025-06-01", "unmatched", 3, product=None, status="unmatched"),
        line("2025-06-02", "pending", 4, product=None, status="classification_pending"),
    ]
    for row in unresolved:
        row.update(source_type="retailer_api", source_provider="lidl")
    result = source.load_automatic_historical_stock(
        Conn(unresolved), household_id="home",
    )
    assert result["source_line_count"] == 0
    assert result["excluded_untrusted_rows"] == 2
    assert result["quantities"] == {}

    proven = line("2025-06-03", "confirmed-private", 2,
                  product=None, status="matched")
    proven.update(source_type="retailer_api", source_provider="lidl")
    accepted = source.load_automatic_historical_stock(
        Conn([*unresolved, proven]), household_id="home",
    )
    assert accepted["source_line_count"] == 1
    assert accepted["excluded_untrusted_rows"] == 2
    assert accepted["quantities"] == {"ha-1": 2}


def test_one_party_per_distinct_proven_weight_line_and_source_independence():
    purchases = [
        line("2025-06-01", "a", "0.122", unit="kg"),
        line("2025-06-01", "b", "0.350", unit="kg"),
        line("2025-06-02", "c", "1.250", unit="kg"),
    ]
    for index, row in enumerate(purchases):
        row.update(source_type="retailer_api", source_provider=("ah", "jumbo", "lidl")[index])
    result = source.load_automatic_historical_stock(
        Conn(purchases, mode="none"), household_id="home",
    )
    assert result["source_line_count"] == 3
    assert result["quantities"] == {"ha-1": 3}
    assert result["purchase_cadences"]["ha-1"]["purchase_day_count"] == 2
    assert source.load_automatic_historical_stock(
        Conn(list(reversed(purchases)), mode="none"), household_id="home",
    )["source_fingerprint"] == result["source_fingerprint"]


def test_unknown_weight_units_or_negative_rows_never_become_stock():
    assert source._stock_units("0.350", "onbekend", digital_receipt=True) is None
    assert source._stock_units("-0.350", "kg", digital_receipt=True) is None
    assert source._stock_units(None, "kg", digital_receipt=True) is None
    assert source._stock_units("1.250", "kg", digital_receipt=True) == 1
    assert source._stock_units("2", "500 g", digital_receipt=True) == 2


def test_weight_corrected_on_same_receipt_line_changes_replay_proof_not_party_count():
    original = line("2025-06-01", "weight-a", "0.350", unit="kg")
    original.update(source_type="retailer_api", source_provider="lidl")
    corrected = dict(original, quantity="0.360")
    left = source.load_automatic_historical_stock(Conn([original]), household_id="home")
    right = source.load_automatic_historical_stock(Conn([corrected]), household_id="home")
    assert left["quantities"] == right["quantities"] == {"ha-1": 1}
    assert left["source_fingerprint"] != right["source_fingerprint"]


def test_integral_gram_amount_with_identical_mass_label_is_one_party():
    assert source._stock_units("122", "122 g", digital_receipt=True) == 1
    assert source._stock_units("3", "500 g", digital_receipt=True) == 3


def test_dangling_catalog_claim_cannot_be_reinterpreted_as_private_match():
    dangling = line("2026-11-01", "dangling", 3)
    dangling["product_id"] = None
    dangling["product_status"] = None
    good = line("2026-11-03", "good", 2)
    result = source.load_automatic_historical_stock(Conn([dangling, good]), household_id="home")
    assert result["excluded_untrusted_rows"] == 1
    assert result["quantities"] == {"ha-1": 2}


def test_explicit_private_household_link_cannot_admit_unattached_catalog_claim():
    row = line("2026-11-01", "conflict", 3)
    articles = {"ha-1": {"id": "ha-1", "global_product_id": None}}
    assert source._resolve_article_from_line(row, articles, {}) is None
    private = dict(row, product_id=None, matched_global_product_id=None)
    assert source._resolve_article_from_line(private, articles, {}) == "ha-1"
    assert source._resolve_article_from_line(row, {"ha-1": {"global_product_id": "gp-1"}}, {}) == "ha-1"


def test_lidl_multipack_count_is_eligible_for_historical_bootstrap_and_replay():
    from app.services.receipt_weight_party import stock_units_for_receipt

    for quantity, unit, expected in (
        ("2", "4 x 1.5 l", 2),
        ("3", "2 x 500 g", 3),
        ("6", "10 st 5 l", 6),
        ("1", "4 x 1,5 l", 1),
    ):
        assert stock_units_for_receipt(quantity, unit) == expected
        assert source._stock_units(quantity, unit, digital_receipt=True) == expected
        assert source._stock_units(quantity, unit, digital_receipt=False) is None
        row = line("2025-06-01", "lidl-multipack", quantity, unit=unit)
        row.update(source_type="retailer_api", source_provider="lidl")
        result = source.load_automatic_historical_stock(Conn([row]), household_id="home")
        assert result["quantities"] == {"ha-1": expected}
        assert result["excluded_untrusted_rows"] == 0
    for quantity, unit in (
        ("2.5", "4 x 1.5 l"), ("0", "2 x 500 g"), ("-1", "2 x 500 g"),
        ("1", "99 korting"), ("1", "unknown"), (None, "2 x 500 g"),
        ("1", "2 x 500 g unknown"),
    ):
        assert source._stock_units(quantity, unit, digital_receipt=True) is None

def test_full_replacement_group_admission_needs_no_package_factor(monkeypatch):
    group = ("ha-1", "ha-2")
    articles = {aid: {"global_product_id": "gp-" + aid,
                      "global_product_status": "active",
                      "default_inventory_handling": "STOCK"} for aid in group}
    monkeypatch.setattr(source, "confirmed_household_synonym_group", lambda *args: group)
    calls = []
    monkeypatch.setattr(source, "_verified_household_package_factors",
                        lambda *args: calls.append(args))
    reset = "consume_all_existing_before_purchase"
    partial = "consume_purchased_quantity"
    def resolve(modes):
        return source._confirmed_group_factors(None, owner="home", articles=articles,
                                               modes=modes, candidates=set(group))
    assert resolve(dict.fromkeys(group, reset)) == (dict.fromkeys(group, group), {})
    assert not calls
    assert resolve(dict.fromkeys(group, partial)) == ({}, {})
    assert len(calls) == 1
    assert resolve({"ha-1": reset, "ha-2": "none"}) == ({}, {})


def test_older_digital_receipts_supply_identity_calendar_but_no_opening_stock():
    old = line("2024-12-31", "older", 99)
    current_window = line("2026-11-19", "recent", 2)
    for row in (old, current_window):
        row.update(source_type="retailer_api", source_provider="ah")
    result = source.load_automatic_historical_stock(Conn([old, current_window]), household_id="home")
    without_old = source.load_automatic_historical_stock(Conn([current_window]), household_id="home")
    assert result["quantities"] == without_old["quantities"] == {"ha-1": 2}
    assert result["source_fingerprint"] == without_old["source_fingerprint"]
    assert result["older_history_purchase_days"] == {"ha-1": ["2024-12-31"]}
    assert result["older_history_article_coverage"]["linked_lines"] == 1
    assert result["article_coverage"]["physical_lines"] == 1
    assert "OR (rs.type = 'retailer_api'" in source._HISTORICAL_ARTICLE_SOURCE_SQL

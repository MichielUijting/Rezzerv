"""PR3 pure replay contracts; no DB, Docker or user-facing action required."""
from datetime import date

import pytest

from app.services.historical_household_stock_replay import replay_historical_stock

CUTOFF = date(2026, 11, 20)
NONE = "none"
MATCH = "consume_purchased_quantity"
RESET = "consume_all_existing_before_purchase"


def receipt(day, quantity, *, line, article="h-a", house="home1",
            sha=None, receipt_id=None):
    return {
        "household_id": house,
        "household_article_id": article,
        "purchase_date": day,
        "quantity": quantity,
        "receipt_id": receipt_id or line,
        "line_id": line,
        "raw_sha": sha or ("sha-" + line),
    }


def replay(lines, modes, groups=None, factors=None):
    return replay_historical_stock(
        household_id="home1", cutoff=CUTOFF, purchases=lines,
        modes=modes, synonym_groups=groups, package_sizes=factors,
    )


@pytest.mark.parametrize("mode,expected", [
    (NONE, 7),
    (MATCH, 4),
    (RESET, 4),
])
def test_three_household_modes_same_canonical_article(mode, expected):
    lines = [
        receipt("2026-09-01", 2, line="first"),
        receipt("2026-10-01", 1, line="second"),
        receipt("2026-11-10", 4, line="third"),
    ]
    assert replay(list(reversed(lines)), {"h-a": mode})["quantities"] == {"h-a": expected}


def test_quantity_consumption_may_leave_more_than_new_purchase():
    events = [
        receipt("2026-11-01", 10, line="a"),
        receipt("2026-11-03", 2, line="b"),
    ]
    assert replay(events, {"h-a": MATCH})["quantities"]["h-a"] == 10


def test_same_day_multiple_shops_are_one_product_day():
    events = [
        receipt("2026-11-01", 5, line="a"),
        receipt("2026-11-03", 2, line="ah"),
        receipt("2026-11-03", 3, line="lidl"),
    ]
    assert replay(events, {"h-a": RESET})["quantities"]["h-a"] == 5
    assert replay(events, {"h-a": MATCH})["quantities"]["h-a"] == 5
    assert replay(events, {"h-a": NONE})["quantities"]["h-a"] == 10


def test_same_receipt_duplicate_sha_never_counts_twice():
    events = [
        receipt("2026-11-01", 5, line="one", sha="same", receipt_id="receipt-first"),
        receipt("2026-11-01", 5, line="copy", sha="same", receipt_id="receipt-copy"),
    ]
    result = replay(events, {"h-a": NONE})
    assert result["quantities"]["h-a"] == 5
    assert result["excluded_duplicate_receipt_lines"] == 1


def test_distinct_lines_of_same_receipt_sha_are_counted():
    events = [
        receipt("2026-11-01", 5, line="one", sha="same", receipt_id="receipt-1"),
        receipt("2026-11-01", 2, line="two", sha="same", receipt_id="receipt-1"),
    ]
    assert replay(events, {"h-a": NONE})["quantities"]["h-a"] == 7


def test_confirmed_synonym_group_reset_keeps_only_last_day_stock():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    events = [
        receipt("2026-11-01", 5, line="coffee", article="h-a"),
        receipt("2026-11-10", 2, line="coffee2", article="h-b"),
    ]
    result = replay(events, {"h-a": RESET, "h-b": RESET}, group,
                    {"h-a": 1, "h-b": 1})
    assert result["quantities"] == {"h-a": 0, "h-b": 2}


def test_synonym_quantity_deducts_proven_equal_content_only():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    events = [
        receipt("2026-11-01", 3, line="litre", article="h-a"),
        receipt("2026-11-10", 2, line="half", article="h-b"),
    ]
    # One 1-litre product is exactly two half-litre packages.
    result = replay(events, {"h-a": MATCH, "h-b": MATCH}, group,
                    {"h-a": 1000, "h-b": 500})
    assert result["quantities"] == {"h-a": 2, "h-b": 2}


def test_synonym_partial_packages_are_not_rounded_up():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    events = [
        receipt("2026-11-01", 1, line="litre", article="h-a"),
        receipt("2026-11-10", 1, line="half", article="h-b"),
    ]
    result = replay(events, {"h-a": MATCH, "h-b": MATCH}, group,
                    {"h-a": 1000, "h-b": 500})
    assert result["quantities"] == {"h-a": 1, "h-b": 1}


def test_conflicting_article_overrides_fail_closed_for_synonyms():
    lines = [receipt("2026-11-01", 2, line="a")]
    with pytest.raises(ValueError, match="afwijkende artikelinstellingen"):
        replay(lines, {"h-a": RESET, "h-b": NONE},
               {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")},
               {"h-a": 1, "h-b": 1})


@pytest.mark.parametrize("bad", [
    receipt("2026-11-01", 1, line="foreign", house="home2"),
    receipt("2026-11-20", 1, line="current"),
    receipt("2026-11-01", 0, line="zero"),
    receipt("2026-11-01", 1.5, line="fraction"),
    receipt("2026-11-01", 1, line="no-sha", sha=""),
])
def test_untrusted_or_current_rows_fail_closed(bad):
    if bad["line_id"] == "no-sha":
        bad["raw_sha"] = ""
    with pytest.raises(ValueError):
        replay([bad], {"h-a": NONE})


def test_unknown_article_mode_and_group_size_fail_closed():
    with pytest.raises(ValueError):
        replay([receipt("2026-11-01", 1, line="x")], {})
    with pytest.raises(ValueError):
        replay(
            [receipt("2026-11-01", 1, line="x")],
            {"h-a": MATCH, "h-b": MATCH},
            {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")},
            {"h-a": 1},
        )


def test_nonconsumable_articles_follow_disabled_mode():
    lines = [
        receipt("2026-11-01", 2, line="first"),
        receipt("2026-11-10", 3, line="second"),
    ]
    assert replay(lines, {"h-a": NONE})["quantities"]["h-a"] == 5


def test_chronological_order_is_invariant():
    lines = [
        receipt("2026-10-01", 2, line="1"),
        receipt("2026-11-10", 3, line="3"),
        receipt("2026-10-29", 6, line="2"),
    ]
    assert replay(lines, {"h-a": MATCH}) == replay(list(reversed(lines)), {"h-a": MATCH})


def test_three_purchase_days_provide_average_repurchase_interval():
    lines = [
        receipt("2026-09-01", 2, line="lidl-1"),
        receipt("2026-10-01", 1, line="ah-2"),
        receipt("2026-11-01", 3, line="jumbo-3"),
        receipt("2026-11-01", 2, line="ah-4"),
    ]
    result = replay(list(reversed(lines)), {"h-a": RESET})
    evidence = result["purchase_cadences"]["h-a"]
    assert evidence["purchase_day_count"] == 3
    assert evidence["average_repurchase_interval_days"] == 30.5
    assert evidence["first_purchase_date"] == "2026-09-01"
    assert evidence["last_purchase_date"] == "2026-11-01"
    assert result["quantities"]["h-a"] == 5
    assert result["source_fingerprint"] == replay(lines, {"h-a": RESET})["source_fingerprint"]


def test_confirmed_synonyms_share_same_purchase_interval_without_duplicate_days():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    lines = [
        receipt("2026-09-01", 1, line="1", article="h-a"),
        receipt("2026-10-01", 2, line="2", article="h-b"),
        receipt("2026-11-01", 1, line="3", article="h-a"),
        receipt("2026-11-01", 2, line="4", article="h-b"),
    ]
    result = replay(lines, {"h-a": RESET, "h-b": RESET}, group,
                    {"h-a": 1000, "h-b": 500})
    assert result["quantities"] == {"h-a": 1, "h-b": 2}
    a = result["purchase_cadences"]["h-a"]
    b = result["purchase_cadences"]["h-b"]
    assert a == b
    assert a["purchase_day_count"] == 3
    assert a["average_repurchase_interval_days"] == 30.5
    assert a["matched_and_synonyms"] == ["h-a", "h-b"]


def test_group_member_without_own_purchase_inherits_confirmed_cadence_and_zero_stock():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    lines = [
        receipt("2026-09-01", 1, line="1"),
        receipt("2026-10-01", 1, line="2"),
        receipt("2026-11-01", 1, line="3"),
    ]
    result = replay(lines, {"h-a": RESET, "h-b": RESET}, group,
                    {"h-a": 1000, "h-b": 500})
    assert result["quantities"] == {"h-a": 1, "h-b": 0}
    assert result["purchase_cadences"]["h-a"] == result["purchase_cadences"]["h-b"]


@pytest.mark.parametrize("first,last,expected_days", [
    ("2026-11-01", "2026-11-02", 1.0),  # one-day repeat
    ("2026-01-01", "2026-11-01", 304.0),  # no maximum gap
    ("2026-01-01", "2026-01-02", 1.0),  # no recent-purchase rule
])
def test_one_repeat_saves_interval_without_timing_gates(first, last, expected_days):
    events = [
        receipt(first, 1, line="first", article="h-a"),
        receipt(last, 2, line="repeat", article="h-a"),
    ]
    result = replay(events, {"h-a": RESET})
    evidence = result["purchase_cadences"]["h-a"]
    assert evidence["purchase_day_count"] == 2
    assert evidence["average_repurchase_interval_days"] == expected_days
    assert evidence["first_purchase_date"] == first
    assert evidence["last_purchase_date"] == last


def test_first_purchase_only_has_no_repeat_interval():
    result = replay([receipt("2026-11-01", 1, line="first")], {"h-a": RESET})
    assert result["purchase_cadences"] == {}


def test_multiple_receipts_same_day_are_one_purchase_moment():
    lines = [
        receipt("2026-10-01", 1, line="ah"),
        receipt("2026-10-01", 2, line="lidl"),
    ]
    assert replay(lines, {"h-a": RESET})["purchase_cadences"] == {}


def test_group_two_distinct_purchase_days_shares_average_interval():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    lines = [
        receipt("2026-10-01", 1, line="1", article="h-a"),
        receipt("2026-11-01", 1, line="2", article="h-b"),
    ]
    result = replay(lines, {"h-a": RESET, "h-b": RESET}, group,
                    {"h-a": 1000, "h-b": 500})
    for member in ("h-a", "h-b"):
        cadence = result["purchase_cadences"][member]
        assert cadence["purchase_day_count"] == 2
        assert cadence["average_repurchase_interval_days"] == 31.0


def test_next_repeat_improves_mean_over_all_purchase_gaps():
    first = [receipt("2026-09-01", 1, line="1"),
             receipt("2026-09-11", 1, line="2")]
    initial = replay(first, {"h-a": RESET})["purchase_cadences"]["h-a"]
    expanded = replay(first + [receipt("2026-10-01", 1, line="3")],
                      {"h-a": RESET})["purchase_cadences"]["h-a"]
    assert initial["average_repurchase_interval_days"] == 10.0
    assert expanded["purchase_day_count"] == 3
    assert expanded["average_repurchase_interval_days"] == 15.0



def test_stored_history_replay_rebuild_is_idempotent_across_ah_lidl_jumbo():
    """Replaying unchanged original receipts never increments the baseline."""
    events = [
        receipt("2025-01-05", 2, line="ah-1"),
        receipt("2025-04-05", 3, line="lidl-2"),
        receipt("2026-10-05", 5, line="jumbo-3"),
    ]
    first = replay(events, {"h-a": RESET})
    repeated = replay(list(reversed(events)), {"h-a": RESET})
    assert first == repeated
    assert first["source_line_count"] == 3
    assert first["quantities"] == {"h-a": 5}
    assert first["purchase_cadences"]["h-a"]["purchase_day_count"] == 3


def test_duplicate_imported_receipt_sha_does_not_inflate_replayed_stock():
    original = receipt("2025-01-05", 2, line="first", sha="same-sha", receipt_id="r1")
    duplicate = receipt("2025-01-05", 2, line="other", sha="same-sha", receipt_id="r2")
    result = replay([original, duplicate], {"h-a": NONE})
    assert result["quantities"] == {"h-a": 2}
    assert result["excluded_duplicate_receipt_lines"] == 1


def test_direct_purchase_calendar_retains_only_observed_article_dates():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    result = replay([
        receipt("2026-11-01", 2, line="a", article="h-a"),
        receipt("2026-11-08", 1, line="b", article="h-b"),
        receipt("2026-11-08", 1, line="copy", article="h-b", sha="sha-b", receipt_id="zz-copy"),
    ], {"h-a": RESET, "h-b": RESET}, group, {"h-a": 1, "h-b": 1})
    assert result["direct_purchase_days_by_article"] == {
        "h-a": ["2026-11-01"], "h-b": ["2026-11-08"],
    }
    assert result["purchase_days_by_article"]["h-a"] == ["2026-11-01", "2026-11-08"]


def test_two_members_late_history_and_shared_receipt_use_one_household_calendar():
    """Personal source metadata must never split the canonical household stock."""
    a = [dict(receipt(f"2026-11-{day:02}", 1, line=f"a-{day}", article="h-a"),
              imported_by_user_id="member-a", provider=store)
         for day, store in ((1, "ah"), (9, "jumbo"), (17, "lidl"))]
    b = [dict(receipt(f"2026-11-{day:02}", 1, line=f"b-{day}", article="h-b"),
              imported_by_user_id="member-b", provider=store)
         for day, store in ((5, "lidl"), (13, "ah"))]
    duplicate = dict(b[0], receipt_id="zz-copy", line_id="copy", imported_by_user_id="member-a")
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    modes = {"h-a": RESET, "h-b": RESET}
    factors = {"h-a": 1, "h-b": 1}
    initial = replay(a, modes, group, factors)
    assert initial["purchase_cadences"]["h-a"]["average_repurchase_interval_days"] == 8
    combined = replay(a + b + [duplicate], modes, group, factors)
    chronological = replay(sorted(a + b + [duplicate], key=lambda row: row["purchase_date"]), modes, group, factors)
    assert combined == chronological
    assert combined["excluded_duplicate_receipt_lines"] == 1
    assert combined["quantities"] == {"h-a": 1, "h-b": 0}
    assert combined["purchase_cadences"]["h-a"] == combined["purchase_cadences"]["h-b"]
    assert combined["purchase_cadences"]["h-a"]["purchase_day_count"] == 5
    assert combined["purchase_cadences"]["h-a"]["average_repurchase_interval_days"] == 4

def test_full_replacement_without_factors_keeps_native_latest_day_quantities():
    group = {"h-a": ("h-a", "h-b"), "h-b": ("h-a", "h-b")}
    events = [
        receipt("2026-11-01", 1, line="old", article="h-a"),
        receipt("2026-11-10", 2, line="new", article="h-b"),
        receipt("2026-11-10", 1, line="same-day", article="h-b"),
    ]
    events[0]["original_weight"] = "0.616 kg"
    result = replay(events, {"h-a": RESET, "h-b": RESET}, group)
    assert result["quantities"] == {"h-a": 0, "h-b": 3}
    assert replay(list(reversed(events)), {"h-a": RESET, "h-b": RESET}, group) == result

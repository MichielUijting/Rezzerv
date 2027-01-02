"""Bounded values and exact selection on complete authorized result projections."""
from app.services.table_column_filter import (
    collect_column_values, matches_column_filter, sql_filter_condition, sql_column_values,
)


def test_empty_is_one_distinct_value_and_not_the_clear_filter():
    rows = [None, "", "  ", *range(9)]
    result = collect_column_values(rows, {"column": lambda value: value})
    assert len(result["column"]) == 10
    assert result["column"].count(None) == 1
    assert collect_column_values([*rows, 9], {"column": lambda value: value}) == {"column": None}
    for empty in (None, "", "  "):
        assert matches_column_filter(empty, "=leeg:keuze")
    for value in (0, False, "Leeg", "Lidl"):
        assert not matches_column_filter(value, "=leeg:keuze")
        assert matches_column_filter(value, "")


def test_exact_predicates_match_full_values_not_substrings():
    assert matches_column_filter("Lidl", "=waarde:Lidl")
    assert not matches_column_filter("Lidl XL", "=waarde:Lidl")
    assert matches_column_filter("Lidl XL", "Lidl")
    condition, params = sql_filter_condition("label", "label", "=waarde:Lidl")
    assert " = :label" in condition and params == {"label": "lidl"}
    assert sql_filter_condition("label", "label", "Lidl")[1] == {"label": "%lidl%"}


def test_omitted_query_metadata_does_not_apply_a_filter():
    from fastapi import Query

    for default in (Query(default=""), Query(default="", max_length=50), None):
        assert sql_filter_condition("label", "label", default) == (None, {})
        assert matches_column_filter("Lidl", default)
    assert sql_filter_condition("label", "label", "0")[1] == {"label": "%0%"}


def assert_postgresql_column_filter(conn):
    """Read-only value projections on the canonical isolated DML-only authority."""
    from sqlalchemy import text

    assert conn.dialect.name == "postgresql"
    sample = "FROM (VALUES (1, 'Lidl'), (2, 'Lidl XL'), (3, NULL), (4, ' '), (5, 'Leeg'), (6, CHR(9))) AS sample(seq, label)"
    for query, expected in (
        ("=waarde:Lidl", ["Lidl"]),
        ("=leeg:keuze", [None, " ", "\t"]),
        ("Lidl", ["Lidl", "Lidl XL"]),
        ("=waarde:Leeg", ["Leeg"]),
    ):
        condition, params = sql_filter_condition("label", "label", query)
        result = conn.execute(text("SELECT label " + sample + " WHERE " + condition + " ORDER BY seq"), params).scalars().all()
        assert result == expected, (query, result)

    for extra, expected_count in ((False, 10), (True, None)):
        extra_row = " UNION ALL SELECT '10', 'own'" if extra else ""
        dataset = ("FROM (SELECT CAST(n % 9 AS TEXT) AS label, 'own' AS household "
                   "FROM generate_series(1, 120) AS n UNION ALL SELECT NULL, 'own' "
                   "UNION ALL SELECT 'foreign', 'other'" + extra_row +
                   ") AS sample WHERE household = :household")
        values = sql_column_values(conn, dataset, {"label": "label"}, {"household": "own"})["label"]
        if expected_count is None:
            assert values is None
        else:
            assert len(values) == expected_count
            assert None in values and "foreign" not in values
    print("POSTGRESQL_TABLE_COLUMN_FILTER_GREEN")

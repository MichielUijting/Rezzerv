"""Bounded values and exact selection on complete authorized result projections."""
import sqlite3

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
    with sqlite3.connect(":memory:") as conn:
        conn.execute("CREATE TABLE sample (label TEXT)")
        conn.executemany("INSERT INTO sample VALUES (?)", [("Lidl",), ("Lidl XL",), (None,), (" ",), ("Leeg",)])
        for query, expected in (("=waarde:Lidl", ["Lidl"]), ("=leeg:keuze", [None, " "]), ("Lidl", ["Lidl", "Lidl XL"])):
            condition, params = sql_filter_condition("label", "label", query)
            result = [row[0] for row in conn.execute("SELECT label FROM sample WHERE " + condition, params)]
            assert result == expected


def test_sql_facets_are_bounded_by_distinct_values_not_page_size():
    from sqlalchemy import create_engine, text
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE sample (label TEXT, household TEXT)"))
        conn.execute(text("INSERT INTO sample VALUES (:label, :household)"),
                     [{"label": str(i % 9), "household": "own"} for i in range(120)]
                     + [{"label": None, "household": "own"}, {"label": "foreign", "household": "other"}])
        values = sql_column_values(conn, "FROM sample WHERE household = :household",
                                    {"label": "label"}, {"household": "own"})["label"]
        assert len(values) == 10
        assert None in values and "foreign" not in values
        conn.execute(text("INSERT INTO sample VALUES ('10', 'own')"))
        assert sql_column_values(conn, "FROM sample WHERE household = :household",
                                 {"label": "label"}, {"household": "own"})["label"] is None

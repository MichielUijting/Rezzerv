"""Only documented purchase dates may establish historical/current cadence.

Synthetic event rows; no application database or user receipts are touched.
"""
from datetime import date

from app.services import historical_household_stock_writer as writer


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _Conn:
    def __init__(self, rows):
        self.rows = rows
        self.sql = []
        self.params = []

    def execute(self, statement, params):
        sql = str(statement)
        self.sql.append(sql)
        self.params.append(dict(params))
        assert "FROM inventory_events e" in sql
        return _Rows(self.rows)


def _calculated():
    return {
        "first_current_purchase_date": "2026-11-20",
        "source_fingerprint": "a" * 64,
        "direct_purchase_days_by_article": {"article-1": ["2026-11-01"]},
    }


def _event(identifier, day):
    return {
        "id": identifier,
        "household_article_id": "article-1",
        "purchase_day": day,
    }


def test_cadence_rejects_processing_date_in_place_of_missing_purchase_date(monkeypatch):
    monkeypatch.setattr(
        writer, "confirmed_household_synonym_group",
        lambda conn, household, article: (article,),
    )
    conn = _Conn([
        _event("missing-date", None),
        _event("confirmed-date", date(2026, 11, 25)),
        _event("same-day-another-receipt", date(2026, 11, 25)),
    ])
    projections, fingerprint = writer._project_historical_purchase_cadences(
        conn, owner="home-1", calculated=_calculated(),
    )
    assert projections["article-1"]["purchase_day_count"] == 2
    assert projections["article-1"]["average_repurchase_interval_days"] == 24.0
    assert projections["article-1"]["last_purchase_date"] == "2026-11-25"
    assert len(fingerprint) == 64
    sql = conn.sql[0]
    assert "e.household_id = :household_id" in sql
    assert "e.purchase_date" in sql
    assert "e.created_at" not in sql
    assert conn.params[0]["household_id"] == "home-1"


def test_undated_purchase_events_cannot_create_a_repurchase_interval(monkeypatch):
    monkeypatch.setattr(
        writer, "confirmed_household_synonym_group",
        lambda conn, household, article: (article,),
    )
    projections, _ = writer._project_historical_purchase_cadences(
        _Conn([_event("no-original-date", None)]),
        owner="home-1",
        calculated=_calculated(),
    )
    assert projections == {}

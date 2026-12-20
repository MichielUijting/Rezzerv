"""Synthetic read-only PR745 identity diagnosis; no user database required."""
from datetime import date

import pytest

from app.maintenance import pr745_unlinked_identity_audit as audit


class Rows:
    def __init__(self, rows):
        self.rows = rows
    def mappings(self):
        return self
    def all(self):
        return self.rows


class Conn:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []
    def execute(self, query, params):
        sql = str(query)
        assert sql.lstrip().startswith("SELECT")
        self.calls.append((sql, params))
        assert params["household_id"] == "home-1"
        return Rows(self.rows)


def _line(*, label="Melk 0,88 B", code="123", role="product", linked=None,
          status="unmatched", provider="lidl"):
    return {
        "line_id": label + str(code), "source_type": "retailer_api",
        "source_provider": provider, "line_role": role,
        "inventory_eligible": role == "product",
        "raw_label": label, "external_article_code": code,
        "matched_article_id": linked, "article_match_status": status,
        "matched_global_product_id": None, "barcode": None,
        "sha256_hash": "only-source-test", "quantity": "1", "unit": "stuk",
        "receipt_parse_status": "approved",
        "receipt_approved_at": None,
    }


def test_reports_strict_identity_and_name_collision_without_any_write(monkeypatch):
    monkeypatch.setattr(audit, "read_household_cutover",
                        lambda conn, home: date(2026, 11, 20))
    monkeypatch.setattr(audit, "_owned_articles", lambda conn, home: {
        "a1": {"naam": "Melk", "global_product_id": None, "global_product_status": None},
    })
    proof = []
    def catalog(conn, **kwargs):
        proof.append(kwargs)
        return "gp-new"
    monkeypatch.setattr(audit, "resolve_strict_confirmed_receipt_identity", catalog)
    monkeypatch.setattr(audit, "find_proven_store_sku_household_article_id",
                        lambda *args, **kwargs: None)
    conn = Conn([
        _line(), _line(label="Betaling 1,00 B", role="financial"),
        _line(label="Melk 0,88 B", linked="a1", status="matched"),
    ])
    result = audit.audit_historical_unlinked_identity(conn, household_id="home-1")
    assert result["status"] == "READ_ONLY_IDENTITY_EVIDENCE_NOT_REPAIR"
    assert result["unlinked_physical_lines"] == 1
    line = result["lines"][0]
    assert line["provider"] == "lidl"
    assert line["strict_catalog_identity_proven_now"] is True
    assert line["catalog_identity_household_candidates"] == 0
    assert line["same_name_household_candidate_unproven"] is True
    assert line["basic_writer_preflight_only"] is True
    assert line["review_outcome"] == "proven_catalog_but_private_same_name_unproven_review"
    assert line["proven_repair_candidate"] is False
    assert line["writer_was_invoked"] == "NOT_PROVEN"
    assert proof[0]["receipt_text"] == "Melk"
    assert "123" not in str(result)
    assert "Melk" not in str(result)
    assert all(sql.lstrip().startswith("SELECT") for sql, _ in conn.calls)


def test_diagnostics_fail_closed_without_cutover_or_household(monkeypatch):
    monkeypatch.setattr(audit, "read_household_cutover", lambda conn, home: None)
    assert audit.audit_historical_unlinked_identity(Conn([]), household_id="home-1")[
        "status"] == "NO_HISTORICAL_CUTOVER"
    with pytest.raises(ValueError):
        audit.audit_historical_unlinked_identity(Conn([]), household_id="0")


def test_unknown_quantity_is_not_declared_preflight_ready(monkeypatch):
    monkeypatch.setattr(audit, "read_household_cutover",
                        lambda conn, home: date(2026, 11, 20))
    monkeypatch.setattr(audit, "_owned_articles", lambda conn, home: {})
    monkeypatch.setattr(audit, "resolve_strict_confirmed_receipt_identity",
                        lambda conn, **kw: None)
    monkeypatch.setattr(audit, "find_proven_store_sku_household_article_id",
                        lambda conn, **kw: None)
    row = _line()
    row["quantity"] = "0.5"
    result = audit.audit_historical_unlinked_identity(
        Conn([row]), household_id="home-1",
    )
    assert result["lines"][0]["physical_quantity_proven"] is False
    assert result["lines"][0]["basic_writer_preflight_only"] is False


def test_proven_existing_household_identity_is_repairable_without_name_match(monkeypatch):
    monkeypatch.setattr(audit, "read_household_cutover",
                        lambda conn, home: date(2026, 11, 20))
    monkeypatch.setattr(audit, "_owned_articles", lambda conn, home: {
        "a1": {"naam": "Other article", "global_product_id": "gp-match",
               "global_product_status": "active"},
    })
    monkeypatch.setattr(audit, "resolve_strict_confirmed_receipt_identity",
                        lambda conn, **kw: "gp-match")
    monkeypatch.setattr(audit, "find_proven_store_sku_household_article_id",
                        lambda *args, **kw: None)
    result = audit.audit_historical_unlinked_identity(
        Conn([_line(label="Confirmed original label")]), household_id="home-1",
    )
    assert result["lines"][0]["review_outcome"] == "proven_catalog_household_repair_candidate"
    assert result["lines"][0]["proven_repair_candidate"] is True
    assert result["writes_database"] is False


def test_unproven_name_and_invalid_physical_source_stay_review_only(monkeypatch):
    monkeypatch.setattr(audit, "read_household_cutover",
                        lambda conn, home: date(2026, 11, 20))
    monkeypatch.setattr(audit, "_owned_articles", lambda conn, home: {
        "a1": {"naam": "Melk", "global_product_id": None,
               "global_product_status": None},
    })
    monkeypatch.setattr(audit, "resolve_strict_confirmed_receipt_identity",
                        lambda conn, **kw: None)
    monkeypatch.setattr(audit, "find_proven_store_sku_household_article_id",
                        lambda *args, **kw: None)
    invalid = _line(label="Melk 0,88 B")
    invalid["quantity"] = "0.5"
    result = audit.audit_historical_unlinked_identity(
        Conn([_line(), invalid]), household_id="home-1",
    )
    assert [row["proven_repair_candidate"] for row in result["lines"]] == [False, False]
    assert result["lines"][0]["review_outcome"] == "private_same_name_not_identity_proof_review"
    assert result["lines"][1]["review_outcome"] == "source_or_household_evidence_requires_review"

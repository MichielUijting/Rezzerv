"""Read-only AH reimport preflight must never authorize data loss."""

import pytest
from app.maintenance import ah_reimport_readiness as readiness


class Result:
    def __init__(self, value):
        self.value = value
    def mappings(self):
        return self
    def all(self):
        return self.value
    def one(self):
        return self.value


class ReadOnlyConn:
    def __init__(self, rows=(), dependencies=None, checkpoints=()):
        self.rows = rows
        self.dependencies = dependencies or {}
        self.checkpoints = checkpoints
        self.queries = []
    def execute(self, query, params):
        sql = str(query).strip()
        assert sql.startswith("SELECT"), "No write permitted during readiness"
        assert params["owner"] == "household-one"
        self.queries.append(sql)
        if "FROM personal_retailer_account_credentials" in sql:
            return Result(self.checkpoints)
        if "FROM raw_receipts rr" in sql:
            return Result(self.rows)
        if "SELECT COUNT(*) FROM inventory_events" in sql:
            keys = ("stock_events", "import_batches", "loyalty_transactions",
                    "protected_lines", "baseline_articles", "cadence_articles")
            return Result({key: self.dependencies.get(params["rid"], {}).get(key, 0) for key in keys})
        raise AssertionError(sql)


def _row(raw_id, *, approved=False, rid=None):
    return {"raw_id": raw_id, "receipt_id": rid or "receipt-" + raw_id,
            "approved_at": "2026-01-03" if approved else None,
            "raw_deleted_at": None, "receipt_deleted_at": None,
            "duplicate_of_raw_receipt_id": None}


def _fixture(monkeypatch, *, pdf="verified_sha256"):
    monkeypatch.setattr(readiness, "audit", lambda *a, **k: {
        "exact_duplicate_groups": 1, "extra_records_in_exact_groups": 1})
    def identity(row, roots):
        if row["raw_id"] == "broken":
            raise ValueError("source_hash_mismatch")
        return ("external-1" if row["raw_id"] in ("one", "two") else "external-2",
                {}, pdf, "digest")
    monkeypatch.setattr(readiness, "_identity_evidence", identity)


def test_readiness_preserves_all_dependencies_without_writes(monkeypatch, tmp_path):
    _fixture(monkeypatch)
    conn = ReadOnlyConn([_row("one", approved=True), _row("two"), _row("broken")],
        dependencies={"receipt-one": {"stock_events": 3, "loyalty_transactions": 2,
                                       "baseline_articles": 1, "cadence_articles": 1,
                                       "protected_lines": 1}},
        checkpoints=[{"known_receipt_ids_json": '["external-1"]'},
                     {"known_receipt_ids_json": '["external-1", "external-2"]'}])
    report = readiness.build_readonly_snapshot(conn, household_id="household-one", roots=(tmp_path,))
    assert report["status"] == "read_only_incomplete"
    assert report["safe_to_apply"] is False
    assert report["writes_inventory"] is False and report["writes_receipts"] is False
    assert report["stored_source_count"] == 3
    assert report["verified_external_receipt_count"] == 1
    assert report["duplicate_groups"] == 1
    assert report["unverified_sources"] == {"unverified_or_damaged_source": 1}
    assert report["personal_checkpoints"]["known_by_person_count"] == {"external-1": 2}
    assert report["receipt_groups"][0]["duplicate"] is True
    blockers = report["receipt_groups"][0]["observations"][0]["blockers"]
    assert "user_approval_or_manual_edits" in blockers
    assert "current_stock_or_unpack_dependencies" in blockers
    assert "historical_stock_or_cadence_dependencies" in blockers
    assert "loyalty_transactions_to_reconcile" in blockers
    assert len(report["snapshot_sha256"]) == 64
    assert len(conn.queries) == 4


def test_missing_original_document_and_imported_receipt_stay_blocked(monkeypatch, tmp_path):
    _fixture(monkeypatch, pdf="missing")
    row = _row("three")
    row["receipt_id"] = None
    conn = ReadOnlyConn([row], checkpoints=[])
    report = readiness.build_readonly_snapshot(conn, household_id="household-one", roots=(tmp_path,))
    assert report["receipt_groups"][0]["observations"][0]["blockers"] == [
        "missing_receipt_table", "original_pdf_not_verified"]
    assert report["provider_availability"] == "not_checked_offline"
    assert report["backup_verified"] is False


def test_malformed_personal_checkpoint_never_accepted_as_clean(monkeypatch, tmp_path):
    _fixture(monkeypatch)
    conn = ReadOnlyConn([_row("one")], checkpoints=[
        {"known_receipt_ids_json": "not-json"},
        {"known_receipt_ids_json": '{"not":"list"}'},
        {"known_receipt_ids_json": '["external-1"]'},
    ])
    report = readiness.build_readonly_snapshot(conn, household_id="household-one", roots=(tmp_path,))
    assert report["personal_checkpoints"]["malformed_checkpoints"] == 2
    assert report["personal_checkpoints"]["known_by_person_count"] == {"external-1": 1}
    assert report["safe_to_apply"] is False


@pytest.mark.parametrize("owner", ["", "0", "  "])
def test_unknown_or_system_household_rejected_before_queries(monkeypatch, tmp_path, owner):
    _fixture(monkeypatch)
    conn = ReadOnlyConn([])
    with pytest.raises(ValueError, match="Regulier huishouden"):
        readiness.build_readonly_snapshot(conn, household_id=owner, roots=(tmp_path,))
    assert conn.queries == []


def test_parse_review_indicators_are_not_claimed_as_proven_import_errors(monkeypatch, tmp_path):
    _fixture(monkeypatch)
    row = _row("one")
    row["parse_status"] = "partial"
    row["total_amount"] = None
    row["purchase_at"] = None
    result = readiness.build_readonly_snapshot(
        ReadOnlyConn([row]), household_id="household-one", roots=(tmp_path,))
    assert result["parse_status_counts"] == {"partial": 1}
    assert result["potential_review_indicators"] == {
        "parse_or_review_state_needs_inspection": 1,
        "purchase_timestamp_missing": 1,
        "receipt_total_missing": 1,
    }
    assert result["review_indicator_is_proof_of_wrong_import"] is False
    assert result["safe_to_apply"] is False

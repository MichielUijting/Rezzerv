"""Read/write AH outcome contracts without a real database."""
from datetime import datetime, timezone
from app.services.ah_import_outcomes import _reasons, save_ah_outcome, read_ah_outcome


class FakeResult:
    def __init__(self, value=None):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def mappings(self):
        return self

    def first(self):
        return self.value


class FakeDB:
    def __init__(self, row=None):
        self.row = row
        self.calls = []
        self.owner_exists = True

    def execute(self, query, params):
        sql = str(query)
        if "SELECT id FROM app_users" in sql:
            assert "FOR UPDATE" in sql
            return FakeResult("user-a" if self.owner_exists else None)
        assert params["household_id"] == "house-a"
        assert params["user_id"] == "user-a"
        self.calls.append((sql, params))
        return FakeResult(self.row)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeEngine:
    def __init__(self, db):
        self.db = db

    def begin(self):
        return self.db


def test_private_error_text_never_persisted():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 2, "receipts_processed": 1, "receipts_failed": 1,
        "errors": [{"reason_code": "missing_article_lines", "error": "secret receipt"}],
    })
    sql, values = db.calls[0]
    assert "ON CONFLICT (household_id,user_id)" in sql
    assert "secret receipt" not in repr(values)
    assert '"missing_article_lines"' in values["reasons_json"]
    assert values["status"] == "partial"


def test_failed_preimport_and_unknown_reason_are_sanitized():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", failure="sync_unavailable")
    assert db.calls[0][1]["status"] == "failed"
    assert db.calls[0][1]["receipts_processed"] is None
    assert _reasons({"errors": [{"reason_code": "private-token"}]}, None) == [
        {"code": "other_import_failure", "count": 1},
    ]


def test_read_is_personally_scoped():
    db = FakeDB({
        "checked_at": datetime(2026, 12, 5, tzinfo=timezone.utc),
        "status": "partial", "receipts_new": 2,
        "receipts_processed": 1, "receipts_failed": 1,
        "reasons_json": '[{"code":"private-token","count":1}]',
    })
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["status"] == "partial"
    assert outcome["reasons"] == [{"code": "other_import_failure", "count": 1}]
    assert "WHERE household_id=:household_id AND user_id=:user_id" in db.calls[0][0]


def test_pdf_outcomes_are_separate_from_import_errors_and_empty_sync_preserves_evidence():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 3, "receipts_processed": 3, "receipts_failed": 0,
        "receipts": [
            {"ingest": {"source_pdf_status": "stored"}},
            {"ingest": {"source_pdf_status": "unavailable"}},
            {"ingest": {"source_pdf_status": "storage_failed"}},
        ],
    })
    sql, values = db.calls[0]
    assert values["status"] == "completed"
    assert '"pdf_storage_failed"' in values["reasons_json"]
    assert '"pdf_unavailable"' in values["reasons_json"]
    assert '"pdf_stored"' in values["reasons_json"]
    assert "WHERE :has_backfill OR NOT (" in sql
    assert "COALESCE(EXCLUDED.receipts_new, -1) = 0" in sql
    db.row = {**values, "checked_at": datetime(2026, 12, 5, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["reasons"] == []
    assert outcome["source_pdf"] == {"stored": 1, "unavailable": 1, "storage_failed": 1}


def test_diagnostic_failure_does_not_escape_or_log_private_details(monkeypatch, caplog):
    from app.services import ah_import_outcomes as service
    def broken(*args, **kwargs):
        raise RuntimeError("private account and receipt details")
    monkeypatch.setattr(service, "save_ah_outcome", broken)
    assert service.try_save_ah_outcome(object(), "house-a", "user-a", result={}) is False
    assert "AH import outcome could not be persisted" in caplog.text
    assert "private account" not in caplog.text


def test_backfill_only_is_separate_and_retains_previous_import_evidence():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 0, "receipts_processed": 0, "receipts_failed": 0,
        "source_pdf_backfill": {"stored": 2, "unavailable": 1, "storage_failed": 0},
    })
    sql, values = db.calls[0]
    assert values["backfill_only"] is True
    assert values["has_backfill"] is True
    assert "CASE WHEN :backfill_only THEN retailer_ah_import_outcomes.status" in sql
    db.row = {**values, "checked_at": datetime(2026, 12, 5, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["source_pdf_backfill"] == {"stored": 2, "unavailable": 1, "storage_failed": 0}
    assert outcome["source_pdf"] is None
    assert outcome["reasons"] == []


def test_late_import_outcome_does_not_recreate_deleted_account():
    import pytest
    db = FakeDB()
    db.owner_exists = False
    with pytest.raises(ValueError, match="eigenaar"):
        save_ah_outcome(FakeEngine(db), "house-a", "user-a", failure="sync_failed")
    assert db.calls == []


def test_source_diagnostics_are_allowlisted_and_not_double_counted_as_failures():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 3, "receipts_processed": 0, "receipts_failed": 3,
        "errors": [
            {"reason_code": "missing_article_lines", "structure_diagnostic": {
                "basic_query_status": "basic_query_has_products", "original_pdf_available": True,
                "private": "do-not-export"}},
            {"reason_code": "missing_article_lines", "structure_diagnostic": {
                "basic_query_status": "private-token", "original_pdf_available": False}},
            {"reason_code": "ah_existing_identity_review"},
        ],
    })
    values = db.calls[0][1]
    assert "private" not in repr(values)
    db.row = {**values, "checked_at": datetime(2026, 12, 5, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert sum(item["count"] for item in outcome["reasons"]) == 3
    assert {item["code"]: item["count"] for item in outcome["source_diagnostics"]} == {
        "basic_query_has_products": 1, "missing_products_pdf_available": 1,
        "missing_products_pdf_unavailable": 1,
    }


def test_pdf_fallback_outcome_is_visible_as_source_review_not_extra_failure():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 1, "receipts_processed": 1, "receipts_failed": 0,
        "receipts": [{"ingest": {
            "source_pdf_status": "stored", "ah_pdf_fallback_review": True,
        }}],
    })
    values = db.calls[0][1]
    assert values["status"] == "completed"
    assert '"ah_pdf_fallback_review_required"' in values["reasons_json"]
    db.row = {**values, "checked_at": datetime(2026, 12, 7, tzinfo=timezone.utc)}
    output = read_ah_outcome(db, "house-a", "user-a")
    assert output["reasons"] == []
    assert output["source_diagnostics"] == [{"code": "ah_pdf_fallback_review_required", "count": 1}]
    assert output["source_pdf"]["stored"] == 1


def test_pdf_error_classification_is_allowlisted_without_private_data():
    from app.services.ah_receipt_sync_service import _safe_ah_import_failure_reason
    cases = (
        ("Originele AH-PDF ontbreekt voor controle", "ah_pdf_unavailable"),
        ("Originele AH-PDF kon niet duurzaam worden opgeslagen", "ah_pdf_storage_failed"),
        ("Bontotaal van AH-PDF en API komt niet overeen", "ah_pdf_total_conflict"),
        ("AH-PDF en API-bon hebben een conflicterende identiteit", "ah_pdf_source_conflict"),
        ("Originele AH-PDF bevat onzekere parserregels", "ah_pdf_unverifiable"),
    )
    for detail, expected in cases:
        assert _safe_ah_import_failure_reason(ValueError(detail), "import") == expected
        assert expected in __import__("app.services.ah_import_outcomes", fromlist=["_ALLOWED"])._ALLOWED

def test_original_scan_counts_include_zero_and_are_not_failures():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 3, "receipts_processed": 3, "receipts_failed": 0,
        "receipts_found": 5, "receipts_skipped_known": 2,
        "receipts_skipped_household_known": 0,
    })
    db.row = {**db.calls[0][1], "checked_at": datetime(2026, 12, 8, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["scan_counts"] == {"receipts_found":5,"receipts_skipped_known":2,
                                     "receipts_skipped_household_known":0}
    assert outcome["reasons"] == []


def test_pdf_retrieval_codes_are_separate_and_allowlisted():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 3, "receipts_processed": 2, "receipts_failed": 1,
        "receipts": [{"ingest": {"source_pdf_status": "unavailable"},
                      "pdf_retrieval_observation": "url_rejected"},
                     {"ingest": {"source_pdf_status": "unavailable"},
                      "pdf_retrieval_observation": "private-unknown-value"}],
        "errors": [{"reason_code": "ah_pdf_unavailable",
                    "pdf_retrieval_observation": "query_graphql_rejected"}],
    })
    values = db.calls[0][1]
    assert "private-unknown-value" not in repr(values)
    db.row = {**values, "checked_at": datetime(2026, 12, 8, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["reasons"] == [{"code": "ah_pdf_unavailable", "count": 1}]
    assert {item["code"]: item["count"] for item in outcome["source_diagnostics"]} == {
        "pdf_retrieval_query_graphql_rejected": 1, "pdf_retrieval_url_rejected": 1,
    }


def test_backfill_transport_observation_survives_backfill_only_save():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 0, "receipts_processed": 0, "receipts_failed": 0,
        "source_pdf_backfill": {"stored": 0, "unavailable": 1, "storage_failed": 0},
        "source_pdf_backfill_observations": {"query_graphql_rejected": 1, "private-value": 1},
    })
    values = db.calls[0][1]
    assert values["backfill_only"] is True
    assert "private-value" not in repr(values)
    assert "backfill_pdf_retrieval_query_graphql_rejected" in values["backfill_json"]
    db.row = {**values, "checked_at": datetime(2026, 12, 8, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["source_diagnostics"] == [{"code": "backfill_pdf_retrieval_query_graphql_rejected", "count": 1}]
    assert outcome["source_pdf_backfill"]["unavailable"] == 1
    assert outcome["reasons"] == []


def test_base64_pdf_transport_reasons_are_retained_without_raw_response():
    from app.services.ah_import_outcomes import _reasons
    observations = ["query_http_bad_request", "query_http_auth_rejected",
                    "query_http_rate_limited", "query_http_server_error",
                    "query_http_rejected", "document_base64_missing",
                    "document_size_rejected", "document_content_rejected", "private-response"]
    result = {"receipts": [{"pdf_retrieval_observation": code} for code in observations],
              "source_pdf_backfill_observations": {code: 1 for code in observations}}
    codes = {item['code']: item['count'] for item in _reasons(result, None)}
    for code in observations[:-1]:
        assert codes["pdf_retrieval_" + code] == 1
        assert codes["backfill_pdf_retrieval_" + code] == 1
    assert not any("private-response" in code for code in codes)

def test_pdf_total_evidence_is_allowlisted_and_not_counted_as_an_extra_failure():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 3, "receipts_processed": 0, "receipts_failed": 3,
        "errors": [
            {"reason_code": "ah_pdf_total_conflict", "pdf_total_evidence": "ah_pdf_api_totals_conflict"},
            {"reason_code": "ah_pdf_total_conflict", "pdf_total_evidence": "ah_pdf_original_total_unproven"},
            {"reason_code": "ah_pdf_total_conflict", "pdf_total_evidence": "private source amount"},
        ],
    })
    values = db.calls[0][1]
    assert "private source amount" not in repr(values)
    db.row = {**values, "checked_at": datetime(2026, 12, 8, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["reasons"] == [{"code": "ah_pdf_total_conflict", "count": 3}]
    assert {item["code"]: item["count"] for item in outcome["source_diagnostics"]} == {
        "ah_pdf_api_totals_conflict": 1, "ah_pdf_original_total_unproven": 1,
    }


def test_verification_checkpoint_is_allowlisted_and_never_double_counts_failures():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", result={
        "receipts_new": 3, "receipts_processed": 0, "receipts_failed": 3,
        "errors": [
            {"reason_code": "ah_pdf_unverifiable", "pdf_verification_evidence": "ah_pdf_fallback_parser_blocking"},
            {"reason_code": "ah_pdf_unverifiable", "pdf_verification_evidence": "private-receipt-text"},
            {"reason_code": "ah_pdf_unavailable", "pdf_verification_evidence": "ah_pdf_fallback_line_limit"},
        ],
    })
    values = db.calls[0][1]
    assert "private-receipt-text" not in repr(values)
    db.row = {**values, "checked_at": datetime(2026, 12, 8, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert sum(item["count"] for item in outcome["reasons"]) == 3
    assert outcome["source_diagnostics"] == [{"code": "ah_pdf_fallback_parser_blocking", "count": 1}]

def test_preimport_diagnostic_is_separate_and_allowlisted():
    db = FakeDB()
    save_ah_outcome(FakeEngine(db), "house-a", "user-a", failure="sync_unavailable",
                    sync_diagnostic="sync_list_timeout")
    db.row = {**db.calls[0][1], "checked_at": datetime(2026, 12, 8, tzinfo=timezone.utc)}
    outcome = read_ah_outcome(db, "house-a", "user-a")
    assert outcome["reasons"] == [{"code": "sync_unavailable", "count": 1}]
    assert outcome["source_diagnostics"] == [{"code": "sync_list_timeout", "count": 1}]
    assert _reasons({}, "sync_unavailable", sync_diagnostic="private-token") == [
        {"code": "sync_unavailable", "count": 1},
    ]


def test_empty_scan_must_be_accounted_for_before_recovery():
    from app.services.ah_import_outcomes import _verified_empty_scan
    counts = dict(receipts_new=0, receipts_processed=0, receipts_failed=0)
    clean = dict(receipts_found=5, receipts_skipped_known=5,
                 receipts_skipped_household_known=1, receipts=[], errors=[])
    assert _verified_empty_scan(clean, counts)
    assert not _verified_empty_scan({**clean, "receipts_skipped_known": 4}, counts)
    assert not _verified_empty_scan({**clean, "receipts_found": True}, counts)
    assert not _verified_empty_scan({**clean, "errors": [{}]}, counts)
    assert not _verified_empty_scan({**clean, "receipts": [{}]}, counts)
    assert not _verified_empty_scan(clean, {**counts, "receipts_failed": 1})
    assert not _verified_empty_scan({}, counts)

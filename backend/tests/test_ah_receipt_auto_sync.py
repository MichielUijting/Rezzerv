from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.integrations.retailer_accounts.ah import AHAccountSession, AHReceiptSummary
from app.integrations.retailer_receipts import RetailerReceiptEnvelope
from app.services import ah_receipt_sync_service as sync_service


class FakeClient:
    def __init__(self) -> None:
        self.detail_calls: list[str] = []

    def list_receipts(self, session, *, limit=100):
        return session, [
            AHReceiptSummary("known-1", "2026-09-29T12:00:00", 10.0),
            AHReceiptSummary("new-2", "2026-09-30T12:00:00", 12.0),
        ]

    def get_receipt_envelope(self, session, summary):
        self.detail_calls.append(summary.receipt_id)
        return session, RetailerReceiptEnvelope(
            provider="ah",
            external_receipt_id=summary.receipt_id,
            receipt={
                "id": summary.receipt_id,
                "dateTime": summary.date_time,
                "totalAmount": summary.total_amount,
                "products": [{"name": "Test", "quantity": 1, "lineTotal": summary.total_amount}],
            },
        )


def test_sync_fetches_details_only_for_new_ah_receipts(tmp_path, monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO, logger="app.services.import_activity_service")
    engine = object()
    session = AHAccountSession(
        "access",
        "refresh",
        datetime.now(timezone.utc) + timedelta(hours=1),
    )
    saved_sessions: list[AHAccountSession] = []
    marked_receipts: list[set[str]] = []

    monkeypatch.setattr(sync_service, "get_ah_session", lambda _engine, _household_id: session)
    monkeypatch.setattr(
        sync_service,
        "save_ah_session",
        lambda _engine, _household_id, value: saved_sessions.append(value),
    )
    monkeypatch.setattr(
        sync_service,
        "get_known_ah_receipt_ids",
        lambda _engine, _household_id: {"known-1"},
    )
    monkeypatch.setattr(
        sync_service,
        "mark_ah_receipts_synced",
        lambda _engine, _household_id, values: marked_receipts.append(set(values)),
    )
    monkeypatch.setattr(
        sync_service,
        "touch_ah_sync",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("sync touch is niet verwacht")),
    )
    monkeypatch.setattr(
        sync_service,
        "ah_session_status",
        lambda _engine, _household_id: {"last_sync_at": "2026-09-30T12:05:00+00:00"},
    )

    monkeypatch.setattr(sync_service, "find_existing_ah_receipt", lambda *a, **k: None)
    imported: list[str] = []

    def fake_import(_engine, _receipt_storage_root, *, household_id, envelope):
        assert household_id == "household-a"
        imported.append(envelope.external_receipt_id)
        return {"receipt_id": envelope.external_receipt_id}

    monkeypatch.setattr(sync_service, "import_retailer_receipt", fake_import)
    client = FakeClient()

    result = sync_service.sync_ah_receipts(
        engine,
        tmp_path,
        household_id="household-a",
        limit=100,
        client=client,
    )

    assert client.detail_calls == ["new-2"]
    assert imported == ["new-2"]
    assert marked_receipts == [{"new-2"}]
    assert len(saved_sessions) == 2
    assert "kind=ah phase=details" in caplog.text
    assert "kind=ah phase=ingestion" in caplog.text
    assert caplog.text.count("count=1 outcome=observed") == 2
    assert "new-2" not in caplog.text and "household-a" not in caplog.text
    assert result["receipts_found"] == 2
    assert result["receipts_new"] == 1
    assert result["receipts_skipped_known"] == 1
    assert result["receipts_processed"] == 1
    assert result["last_sync_at"] == "2026-09-30T12:05:00+00:00"


def test_count_pending_ah_receipts_does_not_import(monkeypatch):
    engine = object()
    session = AHAccountSession(
        "access",
        "refresh",
        datetime.now(timezone.utc) + timedelta(hours=1),
    )
    saved_sessions: list[AHAccountSession] = []
    monkeypatch.setattr(sync_service, "get_ah_session", lambda _engine, _household_id: session)
    monkeypatch.setattr(
        sync_service,
        "save_ah_session",
        lambda _engine, _household_id, value: saved_sessions.append(value),
    )
    monkeypatch.setattr(
        sync_service,
        "get_known_ah_receipt_ids",
        lambda _engine, _household_id: {"known-1"},
    )
    monkeypatch.setattr(
        sync_service,
        "import_retailer_receipt",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("tellen mag niet importeren")),
    )

    client = FakeClient()
    result = sync_service.count_pending_ah_receipts(
        engine,
        household_id="household-a",
        client=client,
    )

    assert result == {
        "provider": "ah",
        "connected": True,
        "count_available": True,
        "pending_downloads": 1,
        "receipts_found": 2,
    }
    assert client.detail_calls == []
    assert saved_sessions == [session]


def test_sync_failed_receipt_is_retryable_without_duplicate_success(tmp_path, monkeypatch):
    """One failure in a batch must not mark that receipt as imported."""
    engine = object()
    session = AHAccountSession("fake-access", "fake-refresh")
    known_ids: set[str] = set()
    imported: list[str] = []
    attempts: dict[str, int] = {}
    monkeypatch.setattr(sync_service, "find_existing_ah_receipt", lambda *a, **k: None)

    class RetryClient(FakeClient):
        def list_receipts(self, session, *, limit=100):
            return session, [
                AHReceiptSummary("ok-1", "2026-09-29T12:00:00", 10.0),
                AHReceiptSummary("retry-2", "2026-09-30T12:00:00", 12.0),
            ]

        def get_receipt_envelope(self, session, summary):
            attempts[summary.receipt_id] = attempts.get(summary.receipt_id, 0) + 1
            if summary.receipt_id == "retry-2" and attempts[summary.receipt_id] == 1:
                raise ValueError("tijdelijke detailfout")
            return super().get_receipt_envelope(session, summary)

    monkeypatch.setattr(sync_service, "get_ah_session", lambda *_args: session)
    monkeypatch.setattr(sync_service, "save_ah_session", lambda *_args: None)
    monkeypatch.setattr(sync_service, "get_known_ah_receipt_ids", lambda *_args: set(known_ids))
    monkeypatch.setattr(sync_service, "mark_ah_receipts_synced", lambda _engine, _household, values: known_ids.update(values))
    monkeypatch.setattr(sync_service, "touch_ah_sync", lambda *_args: None)
    monkeypatch.setattr(sync_service, "ah_session_status", lambda *_args: {"last_sync_at": "test"})

    def fake_import(_engine, _storage_root, *, household_id, envelope):
        assert household_id == "household-a"
        imported.append(envelope.external_receipt_id)
        return {"receipt_id": envelope.external_receipt_id}

    monkeypatch.setattr(sync_service, "import_retailer_receipt", fake_import)
    client = RetryClient()
    first = sync_service.sync_ah_receipts(engine, tmp_path, household_id="household-a", client=client)

    assert first["receipts_found"] == 2
    assert first["receipts_processed"] == 1
    assert first["receipts_failed"] == 1
    assert first["errors"][0]["external_receipt_id"] == "retry-2"
    assert first["errors"][0]["stage"] == "details"
    assert first["errors"][0]["error_type"] == "ValueError"
    assert first["errors"][0]["date_time"] == "2026-09-30T12:00:00"
    assert first["errors"][0]["transaction_type"] is None
    assert known_ids == {"ok-1"}

    second = sync_service.sync_ah_receipts(engine, tmp_path, household_id="household-a", client=client)
    assert second["receipts_skipped_known"] == 1
    assert second["receipts_processed"] == 1
    assert second["receipts_failed"] == 0
    assert known_ids == {"ok-1", "retry-2"}
    assert imported == ["ok-1", "retry-2"]

    third = sync_service.sync_ah_receipts(engine, tmp_path, household_id="household-a", client=client)
    assert third["receipts_processed"] == 0
    assert third["receipts_skipped_known"] == 2
    assert imported == ["ok-1", "retry-2"]


def test_safe_ah_import_failure_reasons_never_expose_raw_error_text():
    classify = sync_service._safe_ah_import_failure_reason
    assert classify(ValueError("Digitale kassabon bevat geen artikelregels"), "import") == "missing_article_lines"
    assert classify(ValueError("Digitale kassabon bevat geen bruikbaar totaalbedrag"), "import") == "missing_total_amount"
    assert classify(ValueError("Gedeelde inhoud is niet als bruikbare kassabon herkend."), "import") == "receipt_not_recognized"
    assert classify(ValueError("account secret: do not expose"), "import") == "other_validation_failure"
    assert classify(ValueError("account secret: do not expose"), "details") == "detail_request_failed"


def test_personal_history_reuses_only_exact_household_receipt_before_details(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from app.services import store_onboarding_progress_service as onboarding

    class Engine:
        @contextmanager
        def begin(self):
            yield object()

    class Client(FakeClient):
        def list_receipts(self, session, *, limit=100, offset=0):
            return super().list_receipts(session, limit=limit)

    client = Client()
    checkpoint, proof, lookups = [], [], []
    monkeypatch.setattr(sync_service, "get_ah_session", lambda *a, **k: "session")
    monkeypatch.setattr(sync_service, "save_ah_session", lambda *a, **k: None)
    monkeypatch.setattr(sync_service, "get_known_ah_receipt_ids", lambda *a, **k: set())
    monkeypatch.setattr(sync_service, "ah_session_status", lambda *a, **k: {})
    monkeypatch.setattr(sync_service, "find_existing_ah_pdf_target", lambda *a, **k: None)
    monkeypatch.setattr(sync_service, "load_ah_pdf_backfill_checkpoint", lambda *a, **k: ("{}", "opaque"))
    monkeypatch.setattr(sync_service, "mark_ah_receipts_synced",
                        lambda e, h, ids, **k: checkpoint.append((h, set(ids), k["user_id"])))
    monkeypatch.setattr(onboarding, "confirm_personal_ah_sync", lambda *a: proof.append(a[1:]))

    def lookup(e, root, *, household_id, external_receipt_id):
        assert household_id == "home"
        lookups.append(external_receipt_id)
        return {"receipt_table_id": "existing"} if external_receipt_id == "known-1" else None

    monkeypatch.setattr(sync_service, "find_existing_ah_receipt", lookup)
    monkeypatch.setattr(sync_service, "import_retailer_receipt", lambda *a, **k: {"duplicate": False})
    result = sync_service.sync_ah_receipts(Engine(), tmp_path, household_id="home",
        user_id="new-member", client=client, full_history=True)
    assert lookups == ["known-1", "new-2"]
    assert client.detail_calls == ["new-2"]
    assert result["receipts_found"] == 2
    assert result["receipts_new"] == result["receipts_processed"] == 1
    assert result["receipts_skipped_known"] == result["receipts_skipped_household_known"] == 1
    assert result["receipts_failed"] == 0
    assert checkpoint == [("home", {"known-1", "new-2"}, "new-member")]
    assert proof == [("home", "new-member")]


def test_ambiguous_household_identity_is_not_success_or_detail_request(tmp_path, monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(sync_service, "get_ah_session", lambda *a, **k: "session")
    monkeypatch.setattr(sync_service, "save_ah_session", lambda *a, **k: None)
    monkeypatch.setattr(sync_service, "get_known_ah_receipt_ids", lambda *a, **k: {"known-1"})
    monkeypatch.setattr(sync_service, "ah_session_status", lambda *a, **k: {})
    monkeypatch.setattr(sync_service, "touch_ah_sync", lambda *a, **k: None)
    def blocked(*a, **k):
        raise ValueError("Meerdere bestaande AH-bonnen vereisen identiteitscontrole")
    monkeypatch.setattr(sync_service, "find_existing_ah_receipt", blocked)
    result = sync_service.sync_ah_receipts(object(), tmp_path, household_id="home", client=client)
    assert client.detail_calls == []
    assert result["receipts_failed"] == 1
    assert result["receipts_processed"] == 0
    assert result["receipts_skipped_household_known"] == 0



def test_missing_original_pdf_can_be_reattached_only_to_exact_authenticated_ah_source(tmp_path, monkeypatch):
    from types import SimpleNamespace
    state = {"attached": False, "marked": set(), "fetches": []}
    session = AHAccountSession("personal-access", "personal-refresh")

    class Client:
        def list_receipts(self, session, *, limit=100):
            return session, [AHReceiptSummary("exact", "2026-01-02T10:00:00", 2)]
        def get_original_receipt_pdf(self, session, receipt_id):
            assert session.access_token == "personal-access"
            state["fetches"].append(receipt_id)
            return "authenticated-document"
        def get_receipt_envelope(self, *_):
            raise AssertionError("Reattachment must not reimport existing receipt")

    def existing(*args, **kwargs):
        assert kwargs["household_id"] == "home"
        assert kwargs["external_receipt_id"] == "exact"
        if not state["attached"]:
            raise ValueError("AH-bonidentiteit niet veilig vast te stellen")
        return {"duplicate": True, "duplicate_reason": "exact_ah_external_identity"}

    monkeypatch.setattr(sync_service, "get_ah_session", lambda *a, **k: session)
    monkeypatch.setattr(sync_service, "save_ah_session", lambda *a, **k: None)
    monkeypatch.setattr(sync_service, "get_known_ah_receipt_ids", lambda *a, **k: set())
    monkeypatch.setattr(sync_service, "find_existing_ah_receipt", existing)
    monkeypatch.setattr(sync_service, "find_existing_ah_pdf_target", lambda *a, **k: {"raw_receipt_id": "original"})
    monkeypatch.setattr(sync_service, "attach_existing_ah_pdf", lambda *a, **k: state.update(attached=True) or "stored")
    monkeypatch.setattr(sync_service, "mark_ah_receipts_synced", lambda engine, household, ids: state["marked"].update(ids))
    monkeypatch.setattr(sync_service, "ah_session_status", lambda *a, **k: {})
    monkeypatch.setattr(sync_service, "import_retailer_receipt", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Duplicate import")))
    result = sync_service.sync_ah_receipts(object(), tmp_path, household_id="home", client=Client())
    assert result["receipts_failed"] == 0
    assert result["receipts_processed"] == 0
    assert result["receipts_skipped_household_known"] == 1
    assert state["fetches"] == ["exact"]
    assert state["marked"] == {"exact"}

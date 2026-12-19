"""Personal initial AH history cannot be marked finished after the first page."""
from types import SimpleNamespace
import pytest
from app.services.ah_receipt_sync_service import (
    _list_complete_ah_history, AH_INITIAL_HISTORY_MAX_RECEIPTS,
    AH_INITIAL_HISTORY_PAGE_SIZE,
)


def _summary(receipt_id):
    return SimpleNamespace(receipt_id=receipt_id)


class _PagedClient:
    def __init__(self, total):
        self.total = total
        self.offsets = []
    def list_receipts(self, session, *, limit, offset):
        self.offsets.append(offset)
        return session, [
            _summary("ah-" + str(i))
            for i in range(offset, min(self.total, offset + limit))
        ]


@pytest.mark.parametrize("total,expected_pages", [
    (0, [0]),
    (3, [0]),
    (100, [0, 100]),
    (207, [0, 100, 200]),
    (5000, list(range(0, 5001, 100))),
])
def test_initial_history_paginates_to_verified_end(total, expected_pages):
    client = _PagedClient(total)
    session, receipts = _list_complete_ah_history(client, "original-session")
    assert session == "original-session"
    assert len(receipts) == total
    assert client.offsets == expected_pages


def test_history_larger_than_maximum_fails_instead_of_succeeding():
    client = _PagedClient(AH_INITIAL_HISTORY_MAX_RECEIPTS + 1)
    with pytest.raises(ValueError, match="groter dan de veilige importgrens"):
        _list_complete_ah_history(client, "session")


def test_overlapping_provider_pages_fail_closed():
    class Overlap:
        def list_receipts(self, session, *, limit, offset):
            return session, [_summary("duplicate")] * limit
    with pytest.raises(ValueError, match="overlappen"):
        _list_complete_ah_history(Overlap(), "session")


def test_invalid_offset_is_rejected_by_real_ah_connector():
    from app.integrations.retailer_accounts.ah import AHReceiptClient, AHAccountSession
    client = AHReceiptClient()
    session = AHAccountSession(
        access_token="valid", refresh_token="token", expires_at=None, member_id="member",
    )
    with pytest.raises(ValueError, match="Ongeldige AH-bonnenpagina"):
        client.list_receipts(session, offset=-1)
    client.close()


def test_only_full_initial_history_can_persist_personal_onboarding_proof(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from app.services import ah_receipt_sync_service as sync
    from app.services import store_onboarding_progress_service as onboarding

    class Engine:
        @contextmanager
        def begin(self):
            yield object()

    class Client:
        def list_receipts(self, session, *, limit, offset=0):
            return session, []

    proof_calls = []
    monkeypatch.setattr(sync, "get_ah_session", lambda *_args, **_kwargs: "session")
    monkeypatch.setattr(sync, "save_ah_session", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(sync, "get_known_ah_receipt_ids", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(sync, "touch_ah_sync", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(sync, "ah_session_status", lambda *_args, **_kwargs: {"last_sync_at": None})
    monkeypatch.setattr(onboarding, "confirm_personal_ah_sync",
                        lambda *_args: proof_calls.append("confirmed"))

    sync.sync_ah_receipts(Engine(), tmp_path, household_id="home",
                          user_id="member-1", client=Client(), limit=100)
    assert proof_calls == [], "An incremental first-page scan cannot prove full history"

    sync.sync_ah_receipts(Engine(), tmp_path, household_id="home",
                          user_id="member-1", client=Client(), full_history=True)
    assert proof_calls == ["confirmed"], "An empty but fully paginated personal history is valid"


def test_full_history_persists_rotating_session_after_each_page():
    client = _PagedClient(205)
    saved = []
    session, receipts = _list_complete_ah_history(
        client, "session", on_page=lambda active: saved.append(active),
    )
    assert session == "session"
    assert len(receipts) == 205
    assert len(saved) == 3


def test_full_history_backfills_only_known_original_documents_without_reimport(monkeypatch, tmp_path):
    from app.services import ah_receipt_sync_service as sync
    from types import SimpleNamespace
    class Client:
        def list_receipts(self, session, *, limit, offset=0):
            return session, [SimpleNamespace(receipt_id="known")]
        def get_original_receipt_pdf(self, session, receipt_id):
            assert receipt_id == "known"
            return "document"
    monkeypatch.setattr(sync, "get_ah_session", lambda *a, **k: "session")
    monkeypatch.setattr(sync, "save_ah_session", lambda *a, **k: None)
    monkeypatch.setattr(sync, "get_known_ah_receipt_ids", lambda *a, **k: {"known"})
    monkeypatch.setattr(sync, "touch_ah_sync", lambda *a, **k: None)
    monkeypatch.setattr(sync, "ah_session_status", lambda *a, **k: {})
    monkeypatch.setattr(sync, "find_existing_ah_pdf_target", lambda *a, **k: {"raw_receipt_id": "raw"})
    calls = []
    monkeypatch.setattr(sync, "load_ah_pdf_backfill_checkpoint", lambda *a, **k: ("{}", "opaque"))
    monkeypatch.setattr(sync, "save_ah_pdf_backfill_checkpoint", lambda *a, **k: None)
    monkeypatch.setattr(sync, "attach_existing_ah_pdf", lambda *a, **k: calls.append(k) or "stored")
    monkeypatch.setattr(sync, "import_retailer_receipt", lambda *a, **k: pytest.fail("known receipt must not be reimported"))
    result = sync.sync_ah_receipts(object(), tmp_path, household_id="home", client=Client(), full_history=True)
    assert result["source_pdf_backfill"] == {"stored": 1, "unavailable": 0, "storage_failed": 0}
    assert result["receipts_processed"] == 0
    assert calls == [{"household_id": "home", "external_receipt_id": "known", "pdf_data_url": "document"}]


def test_pdf_recovery_rotates_past_twenty_unavailable_documents_after_restart(monkeypatch, tmp_path):
    import json
    from app.services import ah_receipt_sync_service as sync
    persisted = {"raw": "{}"}
    fetched = []
    summaries = [_summary(f"known-{i:03}") for i in range(45)]
    class Client:
        def get_original_receipt_pdf(self, session, receipt_id):
            fetched.append(receipt_id)
            return None
    def load(*a, **k):
        assert k == {"user_id": "member-a"}
        return persisted["raw"], "opaque"
    def save(*a, **k):
        assert k["user_id"] == "member-a"
        assert k["previous_json"] == persisted["raw"]
        assert k["ciphertext"] == "opaque"
        persisted["raw"] = k["next_json"]
    monkeypatch.setattr(sync, "load_ah_pdf_backfill_checkpoint", load)
    monkeypatch.setattr(sync, "save_ah_pdf_backfill_checkpoint", save)
    monkeypatch.setattr(sync, "find_existing_ah_pdf_target", lambda *a, **k: {"raw_receipt_id": "local"})
    monkeypatch.setattr(sync, "attach_existing_ah_pdf", lambda *a, **k: "unavailable")
    for _ in range(3):
        counts, deferred = sync._run_ah_pdf_backfill(
            object(), tmp_path, household_id="home", user_id="member-a",
            client=Client(), session="session", summaries=list(reversed(summaries)),
            known_ids={item.receipt_id for item in summaries},
            full_history=True, recent_limit=100,
        )
        assert counts["unavailable"] == 20
        assert deferred is False
    assert len(set(fetched[:45])) == 45
    state = json.loads(persisted["raw"])
    assert len(state["attempts"]) == 45
    assert all(item["status"] == "unavailable" for item in state["attempts"])
    assert "known-000" not in persisted["raw"]


def test_scheduled_pdf_recovery_visits_older_authenticated_pages_without_import(monkeypatch, tmp_path):
    from app.services import ah_receipt_sync_service as sync
    persisted = {"raw": "{}"}
    pages, fetched = [], []
    recent = [_summary(f"recent-{i:03}") for i in range(100)]
    class Client:
        def list_receipts(self, session, *, limit, offset):
            pages.append(offset)
            return session, [_summary("old-receipt")] if offset == 100 else []
        def get_original_receipt_pdf(self, session, receipt_id):
            fetched.append(receipt_id)
            return "document"
    monkeypatch.setattr(sync, "load_ah_pdf_backfill_checkpoint", lambda *a, **k: (persisted["raw"], "opaque"))
    monkeypatch.setattr(sync, "save_ah_pdf_backfill_checkpoint", lambda *a, **k: persisted.update(raw=k["next_json"]))
    monkeypatch.setattr(sync, "save_ah_session", lambda *a, **k: None)
    monkeypatch.setattr(sync, "find_existing_ah_pdf_target",
                        lambda *a, **k: {"raw_receipt_id": "local"} if k["external_receipt_id"] == "old-receipt" else None)
    monkeypatch.setattr(sync, "attach_existing_ah_pdf", lambda *a, **k: "stored")
    monkeypatch.setattr(sync, "import_retailer_receipt", lambda *a, **k: pytest.fail("no import"))
    for _ in range(2):
        counts, deferred = sync._run_ah_pdf_backfill(
            object(), tmp_path, household_id="home", user_id="member-a",
            client=Client(), session="session", summaries=recent, known_ids=set(),
            full_history=False, recent_limit=100,
        )
        assert deferred is False
    assert pages == [100]
    assert fetched == ["old-receipt"]
    assert counts["stored"] == 1
    assert sync._decode_pdf_backfill_state(persisted["raw"])["offset"] == 0


def test_pdf_recovery_stops_when_checkpoint_changes(monkeypatch, tmp_path):
    from app.services import ah_receipt_sync_service as sync
    fetched = []
    class Client:
        def get_original_receipt_pdf(self, session, receipt_id):
            fetched.append(receipt_id)
            return None
    monkeypatch.setattr(sync, "load_ah_pdf_backfill_checkpoint", lambda *a, **k: ("{}", "opaque"))
    def conflict(*a, **k):
        raise ValueError("account changed")
    monkeypatch.setattr(sync, "save_ah_pdf_backfill_checkpoint", conflict)
    monkeypatch.setattr(sync, "find_existing_ah_pdf_target", lambda *a, **k: {"raw_receipt_id": "local"})
    monkeypatch.setattr(sync, "attach_existing_ah_pdf", lambda *a, **k: "unavailable")
    counts, deferred = sync._run_ah_pdf_backfill(
        object(), tmp_path, household_id="home", user_id="member-a", client=Client(),
        session="session", summaries=[_summary("a"), _summary("b")], known_ids={"a", "b"},
        full_history=True, recent_limit=100,
    )
    assert deferred is True
    assert fetched == ["a"]
    assert counts["unavailable"] == 1


def test_known_receipt_pdf_recovery_records_transport_reason_without_reimport(monkeypatch, tmp_path):
    from app.services import ah_receipt_sync_service as sync
    from types import SimpleNamespace
    class Client:
        def list_receipts(self, session, *, limit, offset=0):
            return session, [SimpleNamespace(receipt_id="known")]
        def get_original_receipt_pdf_observation(self, session, receipt_id):
            assert receipt_id == "known"
            return None, "query_graphql_rejected"
    monkeypatch.setattr(sync, "get_ah_session", lambda *a, **k: "session")
    monkeypatch.setattr(sync, "save_ah_session", lambda *a, **k: None)
    monkeypatch.setattr(sync, "get_known_ah_receipt_ids", lambda *a, **k: {"known"})
    monkeypatch.setattr(sync, "touch_ah_sync", lambda *a, **k: None)
    monkeypatch.setattr(sync, "ah_session_status", lambda *a, **k: {})
    monkeypatch.setattr(sync, "find_existing_ah_pdf_target", lambda *a, **k: {"raw_receipt_id": "raw"})
    monkeypatch.setattr(sync, "load_ah_pdf_backfill_checkpoint", lambda *a, **k: ("{}", "opaque"))
    monkeypatch.setattr(sync, "save_ah_pdf_backfill_checkpoint", lambda *a, **k: None)
    monkeypatch.setattr(sync, "attach_existing_ah_pdf", lambda *a, **k: "unavailable")
    monkeypatch.setattr(sync, "import_retailer_receipt", lambda *a, **k: pytest.fail("known receipt must not be reimported"))
    result = sync.sync_ah_receipts(object(), tmp_path, household_id="home", client=Client(), full_history=True)
    assert result["source_pdf_backfill_observations"] == {"query_graphql_rejected": 1}
    assert result["source_pdf_backfill"] == {"stored": 0, "unavailable": 1, "storage_failed": 0}
    assert result["receipts_processed"] == 0


def test_partial_history_proof_never_promotes_identity_or_missing_scan_evidence():
    from types import SimpleNamespace
    from app.services.ah_receipt_sync_service import _initial_ah_history_proof
    summaries = [SimpleNamespace(receipt_id=str(i)) for i in range(3)]
    def error(code, receipt="2"):
        return {"external_receipt_id": receipt, "reason_code": code}
    assert _initial_ah_history_proof(summaries, summaries[1:], {"1"},
        [error("ah_pdf_total_conflict")]) == {"status": "partial", "found": 3, "failed": 1}
    assert _initial_ah_history_proof(summaries, summaries[2:], set(),
        [error("ah_pdf_total_conflict")]) == {"status": "partial", "found": 3, "failed": 1}
    for code in ("ah_member_identity_conflict", "ah_receipt_identity_conflict",
                 "ah_pdf_source_conflict", "detail_request_failed", "other_import_failure"):
        assert _initial_ah_history_proof(summaries, summaries[1:], {"1"}, [error(code)]) is None
    assert _initial_ah_history_proof(summaries, summaries, set(), [
        error("ah_pdf_total_conflict", str(i)) for i in range(3)]) is None
    assert _initial_ah_history_proof(summaries, summaries, {"1"}, [error("ah_pdf_total_conflict")]) is None
    assert _initial_ah_history_proof(summaries, summaries, {"0", "1", "2"}, []) == {"status": "success"}


def test_history_listing_reports_actual_seen_count_without_invented_total():
    progress = []
    _, receipts = _list_complete_ah_history(
        _PagedClient(431), "session", progress_callback=lambda *args: progress.append(args))
    assert len(receipts) == 431
    assert progress == [("listing", n) for n in (100, 200, 300, 400, 431)]

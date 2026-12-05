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
    monkeypatch.setattr(sync, "attach_existing_ah_pdf", lambda *a, **k: calls.append(k) or "stored")
    monkeypatch.setattr(sync, "import_retailer_receipt", lambda *a, **k: pytest.fail("known receipt must not be reimported"))
    result = sync.sync_ah_receipts(object(), tmp_path, household_id="home", client=Client(), full_history=True)
    assert result["source_pdf_backfill"] == {"stored": 1, "unavailable": 0, "storage_failed": 0}
    assert result["receipts_processed"] == 0
    assert calls == [{"household_id": "home", "external_receipt_id": "known", "pdf_data_url": "document"}]

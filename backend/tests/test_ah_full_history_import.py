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

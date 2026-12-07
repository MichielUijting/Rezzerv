"""Exact AH identity is independent of payload changes and account checkpoint."""
import hashlib
from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from app.integrations.retailer_receipts import RetailerReceiptEnvelope
from app.services import retailer_receipt_import_service as service


class Engine:
    dialect = SimpleNamespace(name="sqlite")
    def __init__(self, rows):
        self.rows = rows
    @contextmanager
    def connect(self):
        yield self
    def execute(self, query, params):
        assert "rr.household_id=:household_id" in str(query)
        assert params["household_id"] == "home"
        return self
    def mappings(self):
        return self
    def all(self):
        return self.rows


def source(tmp_path, external_id="exact", name="original"):
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id=external_id,
        receipt={"products": [{"name": "Synthetic", "quantity": 1, "lineTotal": 2}]})
    raw = envelope.model_dump_json().encode()
    path = tmp_path / name
    path.write_bytes(raw)
    return {"raw_receipt_id": name, "receipt_table_id": "table-"+name,
            "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest(),
            "parse_status": "approved", "workflow_state": "active"}


def test_changed_payload_never_reingests_or_reparses(tmp_path, monkeypatch):
    row = source(tmp_path)
    monkeypatch.setattr(service, "ingest_receipt", lambda *a, **k: pytest.fail("duplicate ingest"))
    monkeypatch.setattr(service, "reparse_receipt", lambda *a, **k: pytest.fail("duplicate reparse"))
    monkeypatch.setattr(service, "_store_source_preview", lambda *a, **k: False)
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="exact",
        receipt={"products": [], "stamps": {"quantity": 2}})
    result = service.import_retailer_receipt(Engine([row]), tmp_path, household_id="home", envelope=envelope)
    assert result["duplicate"] is True
    assert result["receipt_table_id"] == "table-original"
    assert result["duplicate_reason"] == "exact_ah_external_identity"


def test_existing_duplicates_fail_closed(tmp_path):
    rows = [source(tmp_path, name="a"), source(tmp_path, name="b")]
    with pytest.raises(ValueError, match="Meerdere bestaande"):
        service.find_existing_ah_receipt(Engine(rows), tmp_path, household_id="home", external_receipt_id="exact")


def test_filename_collision_does_not_prove_identity(tmp_path):
    assert service.find_existing_ah_receipt(Engine([source(tmp_path, "other")]), tmp_path,
        household_id="home", external_receipt_id="exact") is None


def test_damaged_source_blocks_new_import(tmp_path):
    row = source(tmp_path)
    (tmp_path / "original").write_text("damaged")
    with pytest.raises(ValueError, match="niet veilig"):
        service.find_existing_ah_receipt(Engine([row]), tmp_path, household_id="home", external_receipt_id="exact")



def test_content_duplicate_without_matching_external_ah_id_is_never_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "ensure_retailer_receipt_source", lambda *a, **k: {"id": "home-retailer-ah"})
    monkeypatch.setattr(service, "ingest_receipt", lambda *a, **k: {
        "raw_receipt_id": "other", "receipt_table_id": "other-table",
        "duplicate": True, "duplicate_reason": "content_fingerprint",
    })
    monkeypatch.setattr(service, "_store_source_preview", lambda *a, **k: pytest.fail("No source may attach to another AH identity"))
    envelope = RetailerReceiptEnvelope(
        provider="ah", external_receipt_id="different-id",
        receipt={"dateTime": "2026-01-02", "totalAmount": 2,
                 "products": [{"name": "Synthetic", "quantity": 1, "lineTotal": 2}]},
    )
    with pytest.raises(ValueError, match="externe identiteit"):
        service.import_retailer_receipt(Engine([]), tmp_path, household_id="home", envelope=envelope)

from __future__ import annotations

import base64
from pathlib import Path

from app.integrations.retailer_receipts import RetailerReceiptEnvelope
from app.services.retailer_receipt_import_service import (
    _decode_source_snapshot_data_url,
    _sanitize_envelope_and_snapshot,
    _source_preview_path,
)


def _png_data_url(payload: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(payload).decode("ascii")


def test_lidl_source_snapshot_is_removed_from_structured_receipt_payload() -> None:
    png = b"\x89PNG\r\n\x1a\n" + b"test-preview"
    envelope = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="22000742902026090914942",
        receipt={
            "id": "22000742902026090914942",
            "totalAmount": "12.34",
            "products": [{"name": "Melk", "quantity": 1, "lineTotal": "1.25"}],
            "_sourceSnapshotDataUrl": _png_data_url(png),
        },
    )

    sanitized, snapshot = _sanitize_envelope_and_snapshot(envelope)

    assert snapshot == png
    assert "_sourceSnapshotDataUrl" not in sanitized.receipt
    assert sanitized.receipt["products"][0]["name"] == "Melk"


def test_source_snapshot_decoder_rejects_non_png_and_oversized_like_input() -> None:
    assert _decode_source_snapshot_data_url("data:text/plain;base64,SGVsbG8=") is None
    assert _decode_source_snapshot_data_url("data:image/png;base64,not-valid-base64") is None


def test_source_preview_path_is_companion_file() -> None:
    raw = Path("/tmp/household/raw-receipt.inhuis-receipt.json")
    assert _source_preview_path(raw) == Path(
        "/tmp/household/raw-receipt.inhuis-receipt.json.source-preview.png"
    )


def test_ah_pdf_source_is_separate_from_structured_receipt():
    from app.services.retailer_receipt_import_service import _source_pdf_path, _decode_source_pdf_data_url
    pdf = b"%PDF-1.4\nsynthetic test\n%%EOF\n"
    url = "data:application/pdf;base64," + base64.b64encode(pdf).decode("ascii")
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic", receipt={"_sourcePdfDataUrl": url, "totalAmount": 2})
    sanitized, snapshot = _sanitize_envelope_and_snapshot(envelope)
    assert snapshot == pdf
    assert "_sourcePdfDataUrl" not in sanitized.receipt
    assert sanitized.receipt["totalAmount"] == 2
    assert _source_pdf_path(Path("receipt.json")) == Path("receipt.json.source-preview.pdf")
    assert _decode_source_pdf_data_url("data:application/pdf;base64,SGVsbG8=") is None
    assert _decode_source_pdf_data_url("data:application/pdf;base64,invalid!") is None
    other = RetailerReceiptEnvelope(provider="lidl", external_receipt_id="synthetic", receipt={"_sourcePdfDataUrl": url})
    sanitized, snapshot = _sanitize_envelope_and_snapshot(other)
    assert snapshot is None
    assert "_sourcePdfDataUrl" not in sanitized.receipt


def test_existing_ah_pdf_target_requires_exact_raw_identity_and_hash(tmp_path):
    import hashlib
    import json
    from contextlib import contextmanager
    from app.services.retailer_receipt_import_service import find_existing_ah_pdf_target
    path = tmp_path / "source.json"
    raw = json.dumps({"provider": "ah", "external_receipt_id": "original-id"}).encode()
    path.write_bytes(raw)

    class Engine:
        @contextmanager
        def connect(self):
            yield self
        def execute(self, query, params):
            assert params["household_id"] == "home"
            assert params["source_id"] == "home-retailer-ah"
            assert "rr.household_id=:household_id" in str(query)
            return self
        def mappings(self):
            return self
        def all(self):
            return [{"id": "raw", "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest()}]

    engine = Engine()
    target = find_existing_ah_pdf_target(engine, tmp_path, household_id="home", external_receipt_id="original-id")
    assert target["raw_receipt_id"] == "raw"
    assert find_existing_ah_pdf_target(engine, tmp_path, household_id="home", external_receipt_id="other-id") is None
    path.write_bytes(raw + b" ")
    assert find_existing_ah_pdf_target(engine, tmp_path, household_id="home", external_receipt_id="original-id") is None
    path.write_bytes(raw)
    Path(str(path) + ".source-preview.pdf").write_bytes(b"existing")
    assert find_existing_ah_pdf_target(engine, tmp_path, household_id="home", external_receipt_id="original-id") is None



def test_recovered_ah_source_never_attaches_changed_original_pdf(tmp_path, monkeypatch):
    import base64
    import hashlib
    from contextlib import contextmanager
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.services import retailer_receipt_import_service as service

    original = b"%PDF-1.4\noriginal\n%%EOF\n"
    changed = b"%PDF-1.4\nregenerated\n%%EOF\n"
    receipt = RetailerReceiptEnvelope(
        provider="ah", external_receipt_id="exact",
        receipt={"_ah_pdf_fallback_source": "authenticated_original_pdf_v1",
                 "_ah_pdf_sha256": hashlib.sha256(original).hexdigest(),
                 "_ah_pdf_fallback_lines": []},
    )
    raw = receipt.model_dump_json().encode()
    file_path = tmp_path / "source.json"
    file_path.write_bytes(raw)

    class Engine:
        @contextmanager
        def connect(self):
            yield self
        def execute(self, query, params):
            assert params["household_id"] == "home"
            assert params["source_id"] == "home-retailer-ah"
            return self
        def mappings(self):
            return self
        def all(self):
            return [{"id": "raw", "storage_path": str(file_path),
                     "sha256_hash": hashlib.sha256(raw).hexdigest()}]

    engine = Engine()
    target = service.find_existing_ah_pdf_target(engine, tmp_path, household_id="home", external_receipt_id="exact")
    assert target["expected_pdf_sha256"] == hashlib.sha256(original).hexdigest()
    monkeypatch.setattr(service, "_store_source_preview",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Must not store changed PDF")))
    url = "data:application/pdf;base64," + base64.b64encode(changed).decode("ascii")
    assert service.attach_existing_ah_pdf(engine, tmp_path, household_id="home",
                                          external_receipt_id="exact", pdf_data_url=url) == "storage_failed"

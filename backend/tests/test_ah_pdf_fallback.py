"""Regression gates for authenticated AH original-PDF recovery."""
import base64
from types import SimpleNamespace

import pytest

from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt
from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
from app.services import ah_pdf_fallback as recovery
from app.services.retailer_receipt_import_service import _sanitize_envelope_and_snapshot


PDF = b"%PDF-1.4\nsynthetic test document\n%%EOF\n"


def envelope(*, date="2026-01-02T10:00:00", total=2, pdf=True):
    data = {"id": "test-id", "products": [], "dateTime": date,
            "totalAmount": total, "total": {"amount": total}}
    if pdf:
        data["_sourcePdfDataUrl"] = "data:application/pdf;base64," + base64.b64encode(PDF).decode()
    return RetailerReceiptEnvelope(provider="ah", external_receipt_id="test-id", receipt=data)


def parsed(**changes):
    values = dict(is_receipt=True, store_name="Albert Heijn",
                  purchase_at="2026-01-02T10:15:00", total_amount=2,
                  parser_diagnostics={}, lines=[
                      {"raw_label": "Testproduct", "normalized_label": "Testproduct",
                       "line_type": "product", "quantity": 1,
                       "unit_price": 2, "line_total": 2},
                      {"raw_label": "Statiegeld", "normalized_label": "Statiegeld",
                       "line_type": "deposit", "line_total": 0},
                  ])
    values.update(changes)
    return SimpleNamespace(**values)


@pytest.fixture
def recovered(monkeypatch):
    monkeypatch.setattr(recovery, "_extract_pdf_text", lambda *_: "Albert Heijn\n2026-01-02")
    monkeypatch.setattr(recovery, "parse_receipt_content", lambda *_: parsed())
    return recovery.prepare_authenticated_ah_pdf_fallback(
        envelope(), SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=2)
    )


def test_success_keeps_external_identity_and_original_api_and_finance(recovered):
    assert recovered.external_receipt_id == "test-id"
    assert recovered.receipt["products"] == []
    assert len(recovered.receipt["_ah_pdf_fallback_lines"]) == 2
    assert recovered.receipt["_ah_pdf_fallback_lines"][1]["lineType"] == "deposit"
    stripped, doc = _sanitize_envelope_and_snapshot(recovered, trusted_ah_pdf_fallback=True)
    assert doc == PDF
    import hashlib
    assert stripped.receipt["_ah_pdf_sha256"] == hashlib.sha256(PDF).hexdigest()
    canonical = normalize_retailer_receipt(stripped, scan_id="test", document_sha256="a" * 64)
    parsed_receipt = canonical_to_receipt_parse_result(canonical)
    assert canonical.receipt.lines[1].quantity is None  # no invented deposit count
    assert parsed_receipt.parse_status == "review_needed"
    assert parsed_receipt.parser_diagnostics["ah_pdf_fallback_review"] is True
    assert [l["line_type"] for l in parsed_receipt.lines] == ["product", "deposit"]


def test_untrusted_input_cannot_inject_recovered_rows(recovered):
    stripped, _ = _sanitize_envelope_and_snapshot(recovered)
    assert "_ah_pdf_fallback_lines" not in stripped.receipt
    assert "_ah_pdf_fallback_source" not in stripped.receipt
    with pytest.raises(ValueError, match="geen artikelregels"):
        normalize_retailer_receipt(stripped, scan_id="test", document_sha256="a" * 64)


@pytest.mark.parametrize("changes,problem", [
    ({"is_receipt": False}, "geen bruikbare"),
    ({"store_name": "Andere winkel"}, "Winkelidentiteit"),
    ({"purchase_at": "2026-01-03T10:00:00"}, "Aankoopdatum"),
    ({"total_amount": 3}, "Bontotaal"),
    ({"parser_diagnostics": {"blocking_error": True}}, "onzekere parserregels"),
    ({"lines": [{"raw_label": "Onbekend", "line_type": "unknown", "line_total": 2}]}, "typering"),
    ({"lines": [{"raw_label": "Artikel", "line_type": "product", "line_total": 2}]}, "onvolledige fysieke"),
])
def test_invalid_pdf_fails_closed(monkeypatch, changes, problem):
    monkeypatch.setattr(recovery, "_extract_pdf_text", lambda *_: "AH text")
    monkeypatch.setattr(recovery, "parse_receipt_content", lambda *_: parsed(**changes))
    with pytest.raises(ValueError, match=problem):
        recovery.prepare_authenticated_ah_pdf_fallback(
            envelope(), SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=2),
        )


def test_missing_pdf_and_conflicting_api_identity_rejected():
    with pytest.raises(ValueError, match="ontbreekt"):
        recovery.prepare_authenticated_ah_pdf_fallback(
            envelope(pdf=False), SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=2))
    with pytest.raises(ValueError, match="identiteit"):
        recovery.prepare_authenticated_ah_pdf_fallback(
            envelope(), SimpleNamespace(receipt_id="other", date_time="2026-01-02T10:00:00", total_amount=2))



def test_fallback_reparse_rejects_missing_or_tampered_pdf_and_manual_edits(recovered, tmp_path):
    import hashlib
    from contextlib import contextmanager
    from pathlib import Path
    from app.services.receipt_service import _assert_safe_original_ah_pdf_reparse

    class Engine:
        protected = False

        @contextmanager
        def begin(self):
            yield self

        def execute(self, query, params):
            assert params == {"receipt_table_id": "table", "household_id": "home"}
            assert "rtl.matched_article_id" in str(query)
            return self

        def mappings(self):
            return self

        def first(self):
            return {"approved_at": None, "has_user_or_identity_changes": self.protected}

    sanitized, _ = _sanitize_envelope_and_snapshot(recovered, trusted_ah_pdf_fallback=True)
    source = sanitized.model_dump_json().encode()
    file_path = tmp_path / "source.json"
    file_path.write_bytes(source)
    record = {
        "mime_type": "application/vnd.inhuis.retailer-receipt+json",
        "original_filename": "ah-test-id.inhuis-receipt.json",
        "sha256_hash": hashlib.sha256(source).hexdigest(),
        "storage_path": str(file_path), "receipt_table_id": "table",
        "household_id": "home",
    }
    engine = Engine()
    with pytest.raises(ValueError, match="veilig beschikbaar"):
        _assert_safe_original_ah_pdf_reparse(engine, tmp_path, record, source)
    doc = Path(str(file_path) + ".source-preview.pdf")
    doc.write_bytes(PDF)
    _assert_safe_original_ah_pdf_reparse(engine, tmp_path, record, source)
    engine.protected = True
    with pytest.raises(ValueError, match="handmatige controle"):
        _assert_safe_original_ah_pdf_reparse(engine, tmp_path, record, source)
    engine.protected = False
    doc.write_bytes(PDF + b"\nmodified")
    with pytest.raises(ValueError, match="bronbewijs is gewijzigd"):
        _assert_safe_original_ah_pdf_reparse(engine, tmp_path, record, source)

@pytest.mark.parametrize("pdf_text,detail_total,expected_code", [
    ("Albert Heijn\nTOTAAL 2,00", {"amount": 2}, None),
    ("Albert Heijn\nTOTAAL 2,00\nTE BETALEN 3,00", {"amount": 2}, "ah_pdf_original_total_unproven"),
    ("Albert Heijn\nTOTAAL 3,00", {"amount": 2}, "ah_pdf_original_total_unproven"),
    ("Albert Heijn\nTOTAAL 2,00 3,00", {"amount": 2}, "ah_pdf_original_total_unproven"),
    ("Albert Heijn\nTOTAA 2,00", {"amount": 2}, "ah_pdf_original_total_unproven"),
    ("Albert Heijn\nTOTAAL 2,00", None, "ah_pdf_detail_total_missing"),
    ("Albert Heijn\nTOTAAL 2,00", {"amount": 3}, "ah_pdf_api_totals_conflict"),
    ("Albert Heijn\nTOTAAL 2,00", {"amount": "invalid"}, "ah_pdf_api_totals_conflict"),
])
def test_pdf_header_recovery_requires_unambiguous_original_total_and_both_api_totals(
    monkeypatch, pdf_text, detail_total, expected_code
):
    monkeypatch.setattr(recovery, "_extract_pdf_text", lambda *_: pdf_text)
    monkeypatch.setattr(recovery, "parse_receipt_content", lambda *_: parsed(total_amount=3))
    source = envelope()
    source.receipt["total"] = detail_total
    summary = SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=2)
    if expected_code is not None:
        with pytest.raises(recovery.AHPdfTotalConflict) as exc:
            recovery.prepare_authenticated_ah_pdf_fallback(source, summary)
        assert exc.value.evidence_code == expected_code
        return
    recovered = recovery.prepare_authenticated_ah_pdf_fallback(source, summary)
    assert source.receipt["products"] == []
    assert "_ah_pdf_fallback_lines" not in source.receipt
    assert recovered.receipt["totalAmount"] == 2
    stripped, doc = _sanitize_envelope_and_snapshot(recovered, trusted_ah_pdf_fallback=True)
    assert doc == PDF
    canonical = normalize_retailer_receipt(stripped, scan_id="test", document_sha256="a"*64)
    assert canonical.quality.requires_review
    assert canonical_to_receipt_parse_result(canonical).parser_diagnostics["ah_pdf_fallback_review"] is True


@pytest.mark.parametrize(("changes", "code"), [
    ({"is_receipt": False}, "no_usable_lines"),
    ({"parser_diagnostics": {"blocking_error": True}}, "parser_blocking"),
    ({"lines": [None]}, "unclassified_line"),
    ({"lines": [{"raw_label": "X", "line_type": "unknown", "line_total": 2}]}, "unsupported_line_type"),
    ({"lines": [{"raw_label": "X", "line_type": "product"}]}, "incomplete_line"),
    ({"lines": [{"raw_label": "X", "line_type": "product", "line_total": 2}]}, "invalid_physical_values"),
    ({"lines": [{"raw_label": "X", "line_type": "deposit", "line_total": 2}]}, "no_physical_lines"),
    ({"lines": [{}] * 2001}, "line_limit"),
])
def test_verification_checkpoint_is_specific_without_relaxing_rejection(monkeypatch, changes, code):
    from app.services.ah_receipt_sync_service import _safe_ah_import_failure_reason
    monkeypatch.setattr(recovery, "_extract_pdf_text", lambda *_: "AH text")
    monkeypatch.setattr(recovery, "parse_receipt_content", lambda *_: parsed(**changes))
    with pytest.raises(recovery.AHPdfVerificationFailure) as exc:
        recovery.prepare_authenticated_ah_pdf_fallback(
            envelope(), SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=2)
        )
    assert exc.value.evidence_code == "ah_pdf_fallback_" + code
    assert _safe_ah_import_failure_reason(exc.value, "import") == "ah_pdf_unverifiable"


def test_empty_pdf_text_checkpoint(monkeypatch):
    monkeypatch.setattr(recovery, "_extract_pdf_text", lambda *_: "")
    with pytest.raises(recovery.AHPdfVerificationFailure) as exc:
        recovery.prepare_authenticated_ah_pdf_fallback(
            envelope(), SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=2)
        )
    assert exc.value.evidence_code == "ah_pdf_fallback_text_layer_missing"


# Synthetic zero-article payment document; no personal source data.
_EMPTY_PURCHASE_TEXT = (
    "AANTAL OMSCHRIJVING PRIJS BEDRAG\n"
    "AH BONUS NR. XX1234\nAIRMILES NR. * XX1234\n"
    "0 SUBTOTAAL 0,00\nUW VOORDEEL 0,00\nWAARVAN\n"
    "BONUS BOX PREMIUM 0,00\nTOTAAL 0,00\n"
    "BETAALD MET:\nKOOPZEGELS 25,00\nTERUG:\nRETOUR PIN 25,00\nPOI: TEST"
)


def _empty_purchase_source(monkeypatch, text=_EMPTY_PURCHASE_TEXT):
    monkeypatch.setattr(recovery, "_extract_pdf_text", lambda *_: text)
    monkeypatch.setattr(recovery, "parse_receipt_content", lambda *_: parsed(
        total_amount=0, lines=[{"raw_label": "Totaal", "line_type": "total", "line_total": 0}]))
    source = envelope(total=0)
    source.receipt["returnPayment"] = {"method": "PIN", "amount": {"amount": 25}}
    source.receipt["subtotalProducts"] = {"quantity": 0, "amount": {"amount": 0}}
    source.receipt["stamps"] = {"quantity": 0, "amount": {"amount": 0}}
    source.receipt["_ah_structure_diagnostic"] = {"basic_query_status": "basic_query_no_products"}
    return source, SimpleNamespace(receipt_id="test-id", date_time="2026-01-02T10:00:00", total_amount=0)


@pytest.mark.parametrize("with_api_refund", [True, False])
def test_exclusive_stamp_redemption_is_saved_as_financial_only_review(monkeypatch, with_api_refund):
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    from decimal import Decimal
    source, summary = _empty_purchase_source(monkeypatch)
    if not with_api_refund:
        source.receipt.pop("returnPayment")
    recovered = recovery.prepare_authenticated_ah_pdf_fallback(source, summary)
    assert source.receipt["products"] == []
    assert "_ah_pdf_fallback_lines" not in source.receipt
    assert ("returnPayment" in recovered.receipt) is with_api_refund
    stripped, doc = _sanitize_envelope_and_snapshot(recovered, trusted_ah_pdf_fallback=True)
    assert doc == PDF
    import hashlib
    assert stripped.receipt["_ah_pdf_sha256"] == hashlib.sha256(doc).hexdigest()
    canonical = normalize_retailer_receipt(stripped, scan_id="test", document_sha256="b"*64)
    assert canonical.receipt.totals.grand_total == Decimal(0)
    assert [line.line_type for line in canonical.receipt.lines] == ["payment", "payment"]
    assert [line.line_total for line in canonical.receipt.lines] == [Decimal(25), Decimal(25)]
    assert [line.raw_text for line in canonical.receipt.lines] == ["Retourbetaling", "Koopzegels verzilverd"]
    assert all(line.quantity is None and line.identifiers is None for line in canonical.receipt.lines)
    legacy = canonical_to_receipt_parse_result(canonical)
    assert all(derive_receipt_line_semantics(line) == {"line_role": "financial", "inventory_eligible": False} for line in legacy.lines)
    assert determine_final_parse_status(legacy) == "review_needed"
    # Verify both the adapter-created model and the serialized contract boundary.
    from app.integrations.receipt_scanners.schemas.canonical_receipt_v1 import CanonicalReceiptV1
    assert CanonicalReceiptV1.model_validate_json(canonical.model_dump_json()).receipt.lines == canonical.receipt.lines
    # Trust is not transferable to a browser-supplied envelope.
    untrusted, _ = _sanitize_envelope_and_snapshot(recovered)
    with pytest.raises(ValueError, match="geen artikelregels"):
        normalize_retailer_receipt(untrusted, scan_id="test", document_sha256="b"*64)


@pytest.mark.parametrize("update", [
    {"returnPayment": {"amount": {"amount": 24}}},
    {"returnPayment": {"amount": {"amount": 0}}},
    {"subtotalProducts": {"quantity": 1, "amount": {"amount": 0}}},
    {"stamps": {"quantity": 1, "amount": {"amount": 0.1}}},
    {"discounts": [{"amount": {"amount": 1}}]},
    {"giftCards": {"activations": [{"price": {"amount": 25}}]}},
    {"change": {"amount": 24}},
    {"_ah_structure_diagnostic": {"basic_query_status": "basic_query_has_products"}},
])
def test_empty_redemption_conflicting_structured_evidence_stays_rejected(monkeypatch, update):
    source, summary = _empty_purchase_source(monkeypatch)
    source.receipt.update(update)
    with pytest.raises(recovery.AHPdfVerificationFailure) as exc:
        recovery.prepare_authenticated_ah_pdf_fallback(source, summary)
    assert exc.value.evidence_code == "ah_pdf_fallback_no_physical_lines"


@pytest.mark.parametrize("text", [
    _EMPTY_PURCHASE_TEXT.replace("0 SUBTOTAAL 0,00", "1 PRODUCT 0,00 0,00\n0 SUBTOTAAL 0,00"),
    _EMPTY_PURCHASE_TEXT.replace("0 SUBTOTAAL 0,00", "1 SUBTOTAAL 0,00"),
    _EMPTY_PURCHASE_TEXT.replace("RETOUR PIN 25,00", "RETOUR PIN 24,00"),
    _EMPTY_PURCHASE_TEXT.replace("KOOPZEGELS 25,00", "PIN 25,00"),
    _EMPTY_PURCHASE_TEXT.replace("POI: TEST", "CONTANT 1,00"),
])
def test_empty_redemption_pdf_conflicts_stay_rejected(monkeypatch, text):
    source, summary = _empty_purchase_source(monkeypatch, text)
    with pytest.raises(recovery.AHPdfVerificationFailure) as exc:
        recovery.prepare_authenticated_ah_pdf_fallback(source, summary)
    assert exc.value.evidence_code == "ah_pdf_fallback_no_physical_lines"


@pytest.mark.parametrize("conflict", [
    "provider", "mime", "approved", "amount", "nonzero_total", "no_warning",
    "quantity", "identifier", "arbitrary_payment_label",
])
def test_payment_only_contract_rejects_nonqualifying_context(monkeypatch, conflict):
    from app.integrations.receipt_scanners.schemas.canonical_receipt_v1 import CanonicalReceiptV1
    source, summary = _empty_purchase_source(monkeypatch)
    recovered = recovery.prepare_authenticated_ah_pdf_fallback(source, summary)
    sanitized, _ = _sanitize_envelope_and_snapshot(recovered, trusted_ah_pdf_fallback=True)
    canonical = normalize_retailer_receipt(sanitized, scan_id="test", document_sha256="b"*64)
    payload = canonical.model_dump(mode="json")
    if conflict == "provider":
        payload["provider"]["code"] = "fake-test"
    elif conflict == "mime":
        payload["document"]["mime_type"] = "image/jpeg"
    elif conflict == "approved":
        payload["quality"]["requires_review"] = False
    elif conflict == "amount":
        payload["receipt"]["lines"][0]["line_total"] = "24"
    elif conflict == "nonzero_total":
        payload["receipt"]["totals"]["grand_total"] = "1"
    elif conflict == "no_warning":
        payload["receipt"]["warnings"] = []
    elif conflict == "quantity":
        payload["receipt"]["lines"][0]["quantity"] = "1"
    elif conflict == "identifier":
        payload["receipt"]["lines"][0]["identifiers"] = {"retailer_sku": "123"}
    elif conflict == "arbitrary_payment_label":
        payload["receipt"]["lines"][0]["raw_text"] = "Andere betaling"
        payload["receipt"]["lines"][0]["description"] = "Andere betaling"
    with pytest.raises(ValueError):
        CanonicalReceiptV1.model_validate(payload)

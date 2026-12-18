"""Synthetic Jumbo phase 1 canonical Kassa contract.

No live Jumbo account, credentials, Docker or database are used.
"""
from decimal import Decimal

import pytest

from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status, _receipt_result_total_diff
from app.services.retailer_import_quality import build_import_quality

from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import


@pytest.mark.parametrize("promotion_label", ["Korting koffie", "KIES&MIX BROODJES", "Kies & Mix fruit", "ACTIE TESTPRODUCT A", "Actie generieke combinatie"])
def test_jumbo_products_discount_and_deposit_use_canonical_financial_types(promotion_label):
    envelope = RetailerReceiptEnvelope(
        provider="jumbo",
        external_receipt_id="TXN-20261013-TEST",
        receipt={
            "transactionId": "TXN-20261013-TEST",
            "purchaseDateTime": "2026-10-13T12:30:00",
            "storeName": "Jumbo Test",
            "grandTotal": 7.12,
            "discountTotal": 1.00,
            "depositTotal": 0.25,
            "items": [
                {"description": "BANANEN", "quantity": 2, "unitPrice": 0.94, "lineTotal": 1.88, "lineType": "product"},
                {"description": "KOFFIE", "quantity": 1, "unitPrice": 5.99, "lineTotal": 5.99, "lineType": "product"},
                {"description": promotion_label, "quantity": 1, "unitPrice": -1, "lineTotal": -1, "lineType": "discount"},
                {"description": "STATIEGELD", "quantity": 1, "unitPrice": 0.25, "lineTotal": 0.25, "lineType": "deposit"},
            ],
        },
    )
    validate_jumbo_receipt_for_import(envelope)
    result = normalize_retailer_receipt(envelope, scan_id="jumbo_phase1", document_sha256="e" * 64)
    assert result.receipt is not None
    assert result.receipt.store.name == "Jumbo"
    assert result.receipt.transaction.receipt_number == "TXN-20261013-TEST"
    assert result.receipt.totals.grand_total == Decimal("7.12")
    assert result.receipt.totals.discount_total == Decimal("1.0")
    assert result.receipt.totals.deposit_total == Decimal("0.25")
    assert [line.line_type for line in result.receipt.lines] == [
        "product", "product", "discount", "deposit",
    ]
    assert len([line for line in result.receipt.lines if line.line_type == "product"]) == 2
    assert result.receipt.lines[0].quantity == Decimal("2")
    assert result.receipt.lines[2].line_total == Decimal("-1")
    assert result.receipt.lines[2].description == promotion_label
    assert derive_receipt_line_semantics(result.receipt.lines[2].model_dump())["inventory_eligible"] is False
    assert derive_receipt_line_semantics(result.receipt.lines[0].model_dump())["inventory_eligible"] is True
    parsed = canonical_to_receipt_parse_result(result)
    assert _receipt_result_total_diff(parsed) == Decimal("0")
    assert determine_final_parse_status(parsed) == "approved"
    assert build_import_quality(parsed, "jumbo")["financial_check"] == "conditional_arithmetic_match"

@pytest.mark.parametrize("label", ["ONBEKENDE BRONREGEL", "RETOUR TEST", "CREDIT WILLEKEURIG"])
def test_jumbo_unresolved_signed_amount_survives_canonical_review_boundary(label):
    envelope = RetailerReceiptEnvelope(
        provider="jumbo", external_receipt_id="TXN-UNKNOWN-CREDIT",
        receipt={
            "transactionId": "TXN-UNKNOWN-CREDIT",
            "purchaseDateTime": "2026-10-13T12:30:00",
            "grandTotal": 3.25, "discountTotal": 1.0, "depositTotal": -0.25,
            "items": [
                {"description": "TEST PRODUCT", "quantity": 2, "unitPrice": 2.5,
                 "lineTotal": 5, "lineType": "product"},
                {"description": "Actie combinatie", "quantity": 1, "unitPrice": -1,
                 "lineTotal": -1, "lineType": "discount"},
                {"description": "Statiegeld retour", "quantity": 1, "unitPrice": -0.25,
                 "lineTotal": -0.25, "lineType": "deposit"},
                {"description": label, "quantity": 1, "unitPrice": -0.5,
                 "lineTotal": -0.5, "lineType": "unknown"},
            ],
        },
    )
    validate_jumbo_receipt_for_import(envelope)
    canonical = normalize_retailer_receipt(envelope, scan_id="jumbo_unknown", document_sha256="e" * 64)
    assert canonical.receipt.totals.grand_total == Decimal("3.25")
    assert canonical.receipt.totals.discount_total == Decimal("1.0")
    assert canonical.receipt.totals.deposit_total == Decimal("-0.25")
    assert [line.line_type for line in canonical.receipt.lines] == ["product", "discount", "deposit", "unknown"]
    assert sum(line.line_total for line in canonical.receipt.lines) == Decimal("3.25")
    assert canonical.quality.requires_review
    assert canonical.receipt.warnings[0]["code"] == "JUMBO_UNRESOLVED_NEGATIVE_LINE"
    assert canonical.receipt.warnings[0]["count"] == 1
    legacy = canonical_to_receipt_parse_result(canonical)
    assert legacy.parser_diagnostics["jumbo_unresolved_negative_lines"] == 1
    assert legacy.parse_status == determine_final_parse_status(legacy) == "review_needed"
    assert legacy.lines[-1]["raw_label"] == label
    assert legacy.lines[-1]["line_total"] == -0.5
    assert legacy.lines[-1]["unit_price"] == -0.5
    assert [derive_receipt_line_semantics(line)["inventory_eligible"] for line in legacy.lines] == [
        True, False, False, False
    ]
    assert derive_receipt_line_semantics(legacy.lines[-1])["line_role"] == "unknown"


def _signed_repair_fixture():
    from copy import copy
    from hashlib import sha256
    from app.services.retailer_import_quality import build_import_quality
    envelope = RetailerReceiptEnvelope(
        provider="jumbo", external_receipt_id="TXN-SYNTH-STATUS",
        receipt={"transactionId": "TXN-SYNTH-STATUS", "purchaseDateTime": "2026-10-13T12:30:00",
                 "grandTotal": 8.5, "discountTotal": 2.5, "depositTotal": 0.25,
                 "items": [
                     {"description": "TEST PRODUCT", "quantity": 1, "unitPrice": 10.75,
                      "lineTotal": 10.75, "lineType": "product"},
                     {"description": "ACTIE TEST", "quantity": 1, "unitPrice": -2.5,
                      "lineTotal": -2.5, "lineType": "discount"},
                     {"description": "STATIEGELD", "quantity": 1, "unitPrice": .25,
                      "lineTotal": .25, "lineType": "deposit"},
                 ]},
    )
    raw = envelope.stable_json_bytes()
    h = sha256(raw).hexdigest()
    parsed = canonical_to_receipt_parse_result(normalize_retailer_receipt(
        envelope, scan_id="synthetic", document_sha256=h, exclusion_rules=()))
    old = copy(parsed)
    old.parser_diagnostics = {k: v for k, v in parsed.parser_diagnostics.items()
                              if k not in {"jumbo_signed_amounts_source", "jumbo_financial_review"}}
    original = build_import_quality(old, "jumbo")
    assert original["parser_status"] == "review_needed"
    row = dict(sha256_hash=h, retailer_import_quality_json=original, parse_status="review_needed",
               workflow_state="active", approved_at=None, reviewed_at=None, totals_overridden=False,
               store_name="Jumbo", currency="EUR", purchase_at="2026-10-13T12:30:00",
               purchase_at_source="detected", total_amount=parsed.total_amount,
               discount_total=parsed.discount_total, line_count=len(parsed.lines))
    stored = [dict(line, line_index=i, external_article_code=line.get("retailer_sku"),
                   is_deleted=False, is_validated=False,
                   corrected_raw_label=None, corrected_quantity=None, corrected_unit=None,
                   corrected_unit_price=None, corrected_line_total=None,
                   **derive_receipt_line_semantics(line)) for i, line in enumerate(parsed.lines)]
    return row, stored, raw


def test_jumbo_existing_status_repair_demands_exact_source_and_original_verdict():
    from copy import deepcopy
    from app.maintenance.repair_jumbo_financial_status import proven_status_correction
    row, stored, raw = _signed_repair_fixture()
    assert proven_status_correction(row, stored, raw, exclusion_rules=()) == "proven"
    for field, value in (("sha256_hash", "bad"), ("total_amount", 99),
                         ("discount_total", 99), ("approved_at", "manual"),
                         ("reviewed_at", "manual"), ("totals_overridden", True),
                         ("retailer_import_quality_json", {}), ("purchase_at_source", "import_default"),
                         ("workflow_state", "archived")):
        change = dict(row, **{field: value})
        assert proven_status_correction(change, stored, raw, exclusion_rules=()) != "proven", field
    for field, value in (("line_total", 99), ("unit_price", 99), ("quantity", 99),
                         ("is_deleted", True), ("is_validated", True),
                         ("corrected_quantity", 1), ("raw_label", "changed"),
                         ("inventory_eligible", True), ("line_role", "product")):
        lines = deepcopy(stored)
        lines[1][field] = value
        assert proven_status_correction(row, lines, raw, exclusion_rules=()) != "proven", field
    assert proven_status_correction(row, stored, raw+b" ", exclusion_rules=()) == "source_hash_mismatch"


def test_jumbo_invalid_signed_header_and_legacy_source_do_not_gain_approval():
    from copy import deepcopy
    import hashlib
    row, _, raw = _signed_repair_fixture()
    envelope = RetailerReceiptEnvelope.model_validate_json(raw)
    for field, value in (("discountTotal", 0), ("grandTotal", 9.5), ("depositTotal", 0),
                         ("items", [{"description":"TEST","quantity":1,"unitPrice":1,"lineTotal":1,"lineType":"product"}])):
        invalid = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id=envelope.external_receipt_id,
                                           receipt={**deepcopy(envelope.receipt), field: value})
        parsed = canonical_to_receipt_parse_result(normalize_retailer_receipt(
            invalid, scan_id="invalid", document_sha256=hashlib.sha256(invalid.stable_json_bytes()).hexdigest()))
        assert determine_final_parse_status(parsed) == "review_needed", field
        assert build_import_quality(parsed, "jumbo")["financial_check"] == "not_proven", field
    legacy = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id="LEGACY-TEST",
        receipt={"receiptNumber":"LEGACY-TEST", "dateTime":"2026-10-13T12:30:00",
                 "totalAmount":3, "products":[{"description":"Legacy","quantity":1,"lineTotal":3}]})
    legacy_parsed = canonical_to_receipt_parse_result(normalize_retailer_receipt(
        legacy, scan_id="legacy", document_sha256="b"*64))
    assert not (legacy_parsed.parser_diagnostics or {}).get("jumbo_signed_amounts_source")

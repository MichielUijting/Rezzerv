"""Synthetic Jumbo phase 1 canonical Kassa contract.

No live Jumbo account, credentials, Docker or database are used.
"""
from decimal import Decimal

import pytest

from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status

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

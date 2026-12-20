from decimal import Decimal
import json
from app.receipt_ingestion.service_parts.receipt_result_helpers import ReceiptParseResult
from app.services.retailer_import_quality import build_import_quality, encode_import_quality


def parsed(**changes):
    values = dict(is_receipt=True,parse_status="approved",confidence_score=1,
                  store_name="Synthetic shop",purchase_at="2026-01-01",
                  total_amount=Decimal("2.00"),lines=[
                      {"line_type":"product","raw_label":"private synthetic label",
                       "quantity":1,"unit_price":2,"line_total":2}],
                  parser_diagnostics={"ah_financial_source":True,"ah_financial_review":False})
    values.update(changes)
    return ReceiptParseResult(**values)


def test_ah_reuses_existing_financial_authority():
    quality=build_import_quality(parsed(),"ah")
    assert quality["financial_check"]=="canonical_ah_reconciled"
    assert quality["issues"]==[]
    assert quality["original_document_independently_verified"] is False
    assert "private synthetic label" not in encode_import_quality(parsed(),"ah")


def test_review_and_missing_amount_are_not_financial_success():
    quality=build_import_quality(parsed(total_amount=Decimal("9.00"),
        parser_diagnostics={"ah_financial_source":True,"ah_financial_review":True,
                            "ah_review_reasons":["AH_TOTAL_RECONCILIATION_REQUIRED","private text"]}),"ah")
    assert quality["financial_check"]=="not_proven"
    assert "AH_TOTAL_RECONCILIATION_REQUIRED" in quality["issues"]
    assert "OTHER_REVIEW" in quality["issues"]
    assert "private text" not in json.dumps(quality)


def test_financial_and_loyalty_are_not_physical_lines():
    result=parsed(lines=[{"line_type":"deposit","line_total":2},
                         {"line_type":"loyalty","line_total":0}])
    quality=build_import_quality(result,"ah")
    assert quality["line_roles"]=={"financial":1,"loyalty":1}
    assert "no_product_lines" in quality["issues"]


def test_other_retailer_arithmetic_is_only_conditional():
    quality=build_import_quality(parsed(parser_diagnostics={}),"jumbo")
    assert quality["financial_check"]=="conditional_arithmetic_match"
    assert not quality["original_document_independently_verified"]


def test_financial_deposit_koopzegel_payment_and_discount_never_book_stock():
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    # Synthetic contracts for discounts, statiegeld, koopzegels, charges and
    # payment totals across AH/Jumbo/Lidl. No labels or real receipt data.
    financial_types = {
        "discount", "deposit", "fee", "shipping", "subtotal",
        "total", "tax", "payment", "loyalty",
    }
    for line_type in sorted(financial_types):
        semantics = derive_receipt_line_semantics({
            "line_type": line_type, "raw_label": "opaque synthetic",
            "quantity": 1, "unit_price": 1, "line_total": 1,
        })
        assert semantics["inventory_eligible"] is False
        assert semantics["line_role"] != "product"
        sample = parsed(lines=[
            {"line_type": "product", "raw_label": "synthetic physical item",
             "quantity": 1, "unit_price": 2, "line_total": 2},
            {"line_type": line_type, "raw_label": "synthetic nonphysical",
             "quantity": 1, "unit_price": 1, "line_total": 1},
        ])
        for retailer in ("ah", "jumbo", "lidl"):
            result = build_import_quality(sample, retailer)
            assert result["line_roles"]["product"] == 1
            assert sum(result["line_roles"].values()) == 2
            assert result["original_document_independently_verified"] is False

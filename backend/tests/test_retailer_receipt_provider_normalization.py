from __future__ import annotations

from decimal import Decimal

import json

import pytest

from app.integrations.receipt_scanners.adapters.retailer_structured import StructuredRetailerReceiptScannerAdapter
from app.integrations.receipt_scanners.gateway import ReceiptScannerGateway
from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
from app.integrations.receipt_scanners.registry import ProviderRegistry
from app.integrations.receipt_scanners.schemas.scan_request_v1 import ScanRequestV1
from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt


@pytest.mark.parametrize(
    ("provider", "external_id", "receipt", "expected_store", "expected_barcode"),
    [
        (
            "ah",
            "ah-20260929-1",
            {
                "transactionId": "ah-20260929-1",
                "purchaseAt": "2026-09-29T18:30:00",
                "totalAmount": "5.48",
                "store": {"name": "AH testfiliaal", "city": "Arnhem"},
                "items": [
                    {"name": "Halfvolle melk", "quantity": 2, "unitPrice": "1.49", "totalPrice": "2.98", "ean": "8712345678906"},
                    {"name": "Brood", "quantity": 1, "unitPrice": "2.50", "totalPrice": "2.50"},
                ],
            },
            "Albert Heijn",
            "8712345678906",
        ),
        (
            "jumbo",
            "jumbo-20260929-1",
            {
                "receipt": {
                    "receiptNumber": "jumbo-20260929-1",
                    "transactionDateTime": "2026-09-29T17:15:00",
                    "grandTotal": "4.25",
                    "shop": {"name": "Jumbo testfiliaal"},
                    "products": [
                        {"description": "Yoghurt", "count": 1, "unitPrice": "1.75", "lineTotal": "1.75", "barcode": "8711111111116"},
                        {"description": "Fruit", "count": 2, "unitPrice": "1.25", "lineTotal": "2.50"},
                    ],
                }
            },
            "Jumbo",
            "8711111111116",
        ),
        (
            "lidl",
            "lidl-20260929-1",
            {
                "ticket": {
                    "id": "lidl-20260929-1",
                    "dateTime": "2026-09-29T16:45:00",
                    "total": "6.00",
                    "store": {"name": "Lidl testfiliaal"},
                    "basketItems": [
                        {"name": "Pasta", "quantity": 2, "currentUnitPrice": "1.50", "totalPrice": "3.00", "codeInput": "4056489000012"},
                        {"name": "Tomaten", "quantity": 1, "currentUnitPrice": "3.00", "totalPrice": "3.00"},
                    ],
                }
            },
            "Lidl",
            "4056489000012",
        ),
    ],
)
def test_structured_retailer_receipts_use_existing_canonical_contract(
    provider,
    external_id,
    receipt,
    expected_store,
    expected_barcode,
):
    envelope = RetailerReceiptEnvelope(
        provider=provider,
        external_receipt_id=external_id,
        receipt=receipt,
    )
    canonical = normalize_retailer_receipt(
        envelope,
        scan_id="rscan_test",
        document_sha256="a" * 64,
    )

    assert canonical.status == "completed"
    assert canonical.receipt is not None
    assert canonical.receipt.store.name == expected_store
    assert canonical.receipt.transaction.receipt_number == external_id
    assert canonical.receipt.totals.grand_total > Decimal("0")
    assert len(canonical.receipt.lines) == 2
    assert canonical.receipt.lines[0].identifiers is not None
    assert canonical.receipt.lines[0].identifiers.barcode == expected_barcode

    legacy = canonical_to_receipt_parse_result(canonical)
    assert legacy.is_receipt is True
    assert legacy.store_name == expected_store
    assert legacy.total_amount == canonical.receipt.totals.grand_total
    assert len(legacy.lines or []) == 2
    assert legacy.lines[0]["barcode"] == expected_barcode


def test_retailer_receipt_requires_lines():
    envelope = RetailerReceiptEnvelope(
        provider="ah",
        external_receipt_id="empty",
        receipt={"totalAmount": "1.00", "items": []},
    )
    with pytest.raises(ValueError, match="geen artikelregels"):
        normalize_retailer_receipt(
            envelope,
            scan_id="rscan_empty",
            document_sha256="b" * 64,
        )


def test_retailer_receipt_requires_total_or_line_totals():
    envelope = RetailerReceiptEnvelope(
        provider="jumbo",
        external_receipt_id="missing-total",
        receipt={"products": [{"description": "Onbekend artikel", "quantity": 1}]},
    )
    with pytest.raises(ValueError, match="totaalbedrag"):
        normalize_retailer_receipt(
            envelope,
            scan_id="rscan_missing_total",
            document_sha256="c" * 64,
        )


def test_structured_retailer_adapter_uses_receipt_scanner_gateway():
    envelope = RetailerReceiptEnvelope(
        provider="ah",
        external_receipt_id="gateway-test",
        receipt={
            "purchaseAt": "2026-09-29T19:00:00",
            "totalAmount": "2.49",
            "items": [
                {
                    "name": "Testartikel",
                    "quantity": 1,
                    "unitPrice": "2.49",
                    "totalPrice": "2.49",
                    "ean": "8712345678906",
                }
            ],
        },
    )
    raw = json.dumps(envelope.model_dump(mode="json"), sort_keys=True).encode("utf-8")
    request = ScanRequestV1.from_bytes(
        scan_id="rscan_retailer_gateway",
        file_bytes=raw,
        filename="ah-gateway-test.inhuis-receipt.json",
        mime_type="application/vnd.inhuis.retailer-receipt+json",
    )
    provider = StructuredRetailerReceiptScannerAdapter()
    gateway = ReceiptScannerGateway(
        ProviderRegistry([provider], active_provider_code=provider.provider_code),
        timeout_seconds=1,
        poll_interval_seconds=0,
    )

    canonical = gateway.scan(request)
    normalized = canonical_to_receipt_parse_result(canonical)

    assert canonical.provider is not None
    assert canonical.provider.code == "retailer-ah"
    assert canonical.document is not None
    assert canonical.document.sha256 == request.document.sha256
    assert normalized.store_name == "Albert Heijn"
    assert normalized.lines[0]["barcode"] == "8712345678906"


def test_lidl_web_receipt_preserves_rich_product_semantics():
    envelope = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="22000742902026090914942",
        receipt={
            "id": "22000742902026090914942",
            "dateTime": "2026-09-09T14:42:00",
            "totalAmount": "6.15",
            "discountTotal": "1.00",
            "depositTotal": "0.25",
            "paidTotal": "6.15",
            "products": [
                {
                    "name": "FRISDRANK 1,5L",
                    "quantity": "2",
                    "unit": "1.5 l",
                    "unitPrice": "2.50",
                    "grossAmount": "5.00",
                    "discountAmount": "1.00",
                    "lineTotal": "4.00",
                    "articleId": "123456",
                    "retailerSku": "123456",
                    "barcode": "4056489000012",
                    "codeInput": "4056489000012",
                    "taxRate": "21",
                    "discounts": [{"description": "Lidl Plus korting", "amount": "1.00"}],
                },
                {
                    "name": "Statiegeld",
                    "quantity": "1",
                    "unitPrice": "0.25",
                    "lineTotal": "0.25",
                    "lineType": "deposit",
                },
                {
                    "name": "BROOD",
                    "quantity": "1",
                    "unitPrice": "1.90",
                    "lineTotal": "1.90",
                    "articleId": "654321",
                    "retailerSku": "654321",
                    "taxRate": "9",
                },
            ],
        },
    )

    canonical = normalize_retailer_receipt(
        envelope,
        scan_id="rscan_lidl_web_rich",
        document_sha256="d" * 64,
    )
    assert canonical.receipt is not None
    assert canonical.receipt.totals.discount_total == Decimal("1.00")
    assert canonical.receipt.totals.deposit_total == Decimal("0.25")
    assert canonical.receipt.totals.paid_total == Decimal("6.15")

    first = canonical.receipt.lines[0]
    assert first.description == "FRISDRANK 1,5L"
    assert first.quantity == Decimal("2")
    assert first.unit == "1.5 l"
    assert first.unit_price == Decimal("2.50")
    assert first.gross_amount == Decimal("5.00")
    assert first.discount_amount == Decimal("1.00")
    assert first.line_total == Decimal("4.00")
    assert first.identifiers is not None
    assert first.identifiers.gtin == "4056489000012"
    assert first.identifiers.retailer_sku == "123456"
    assert first.tax is not None
    assert first.tax.rate == Decimal("21")

    legacy = canonical_to_receipt_parse_result(canonical)
    assert legacy.lines[0]["quantity"] == 2.0
    assert legacy.lines[0]["unit"] == "1.5 l"
    assert legacy.lines[0]["unit_price"] == 2.5
    assert legacy.lines[0]["discount_amount"] == 1.0
    assert legacy.lines[0]["line_total"] == 4.0
    assert legacy.lines[0]["barcode"] == "4056489000012"
    assert legacy.lines[0]["retailer_sku"] == "123456"

    assert canonical.receipt.lines[1].line_type == "deposit"
    assert canonical.receipt.lines[1].line_total == Decimal("0.25")


def test_lidl_weight_detail_row_is_metadata_not_second_purchase_component():
    envelope = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="lidl-weight-detail",
        receipt={
            "totalAmount": "4.42",
            "products": [
                {
                    "name": "Gewogen artikel",
                    "quantity": "0.122",
                    "unitPrice": "19.90",
                    "grossAmount": "2.43",
                    "lineTotal": "2.43",
                    "articleId": "6612989",
                },
                {
                    "name": "Gewogen artikel",
                    "quantity": "0.122",
                    "unit": "0.122 kg",
                    "unitPrice": "19.90",
                    "grossAmount": None,
                    "lineTotal": None,
                    "packageSize": "0.122 kg",
                    "articleId": "6612989",
                },
                {
                    "name": "Ander artikel",
                    "quantity": "1",
                    "unitPrice": "1.99",
                    "grossAmount": "1.99",
                    "lineTotal": "1.99",
                    "articleId": "1234567",
                },
            ],
        },
    )

    canonical = normalize_retailer_receipt(
        envelope,
        scan_id="rscan_lidl_weight_detail",
        document_sha256="e" * 64,
    )

    assert canonical.receipt is not None
    assert len(canonical.receipt.lines) == 2
    weighted = canonical.receipt.lines[0]
    assert weighted.description == "Gewogen artikel"
    assert weighted.quantity == Decimal("0.122")
    assert weighted.unit_price == Decimal("19.90")
    assert weighted.line_total == Decimal("2.43")
    assert weighted.identifiers is not None
    assert weighted.identifiers.retailer_sku == "6612989"
    assert sum(
        line.line_total or Decimal("0")
        for line in canonical.receipt.lines
        if line.line_type in {"product", "deposit"}
    ) == Decimal("4.42")


@pytest.mark.parametrize('detail_amount', ['0', '0.56', None])
def test_explicit_weight_text_with_duplicated_amount_cannot_create_second_product(detail_amount):
    products = [
        {'name':'Gewogen artikel', 'quantity':'0.094', 'unitPrice':'5.99', 'lineTotal':'0.56', 'articleId':'test-sku'},
        {'name':'Gewogen artikel', 'rawText':'0,094 kg x 5,99 EUR', 'quantity':'0.094',
         'unitPrice':'5.99', 'lineTotal':detail_amount, 'articleId':'test-sku'},
    ]
    result = normalize_retailer_receipt(RetailerReceiptEnvelope(provider='lidl', external_receipt_id='weight-duplicate',
        receipt={'totalAmount':'0.56','products':products}),scan_id='weight-test',document_sha256='e'*64)
    assert len(result.receipt.lines) == 1
    line = result.receipt.lines[0]
    assert line.line_type == 'product'
    assert line.quantity == Decimal('0.094')
    assert line.line_total == Decimal('0.56')


@pytest.mark.parametrize('position', ['first', 'conflicting-sku'])
@pytest.mark.parametrize('provider', ['lidl', 'ah', 'jumbo', 'picnic'])
def test_unresolved_weight_detail_stays_reviewable_without_inventory_permission(position, provider):
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    products = [{'name':'0,094 kg x 5,99 EUR', 'rawText':'0,094 kg x 5,99 EUR',
                 'quantity':'0.094', 'unitPrice':'5.99', 'lineTotal':'0.56', 'articleId':'detail-sku'}]
    if position == 'conflicting-sku':
        products.insert(0, {'name':'Ander artikel','quantity':'0.094','unitPrice':'5.99','lineTotal':'0.56','articleId':'other-sku'})
    result = normalize_retailer_receipt(RetailerReceiptEnvelope(provider=provider,external_receipt_id='weight-unresolved',
        receipt={'totalAmount':'0.56','products':products}),scan_id='weight-test',document_sha256='f'*64)
    assert result.quality.requires_review is True
    legacy = canonical_to_receipt_parse_result(result)
    assert legacy.lines[-1]['line_type'] == 'unknown'
    assert derive_receipt_line_semantics(legacy.lines[-1])['inventory_eligible'] is False


def test_two_real_weighted_purchases_are_not_collapsed():
    products = [dict(name='Gewogen artikel', quantity='0.094', unitPrice='5.99', lineTotal='0.56', articleId='test-sku') for _ in range(2)]
    result = normalize_retailer_receipt(RetailerReceiptEnvelope(provider='lidl',external_receipt_id='two-real-purchases',
        receipt={'totalAmount':'1.12','products':products}),scan_id='weight-test',document_sha256='e'*64)
    assert len(result.receipt.lines) == 2


def test_lidl_weight_detail_discount_is_applied_to_priced_article():
    envelope = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="lidl-weight-discount",
        receipt={
            "totalAmount": "3.06",
            "discountTotal": "1.17",
            "products": [
                {
                    "name": "Gewogen artikel",
                    "quantity": "1.224",
                    "unitPrice": "2.65",
                    "grossAmount": "3.24",
                    "lineTotal": "3.24",
                    "articleId": "0080755",
                },
                {
                    "name": "Gewogen artikel",
                    "quantity": "1.224",
                    "unit": "1.224 kg",
                    "unitPrice": "2.65",
                    "grossAmount": None,
                    "lineTotal": "0.00",
                    "discountAmount": "1.17",
                    "packageSize": "1.224 kg",
                    "articleId": "0080755",
                },
                {
                    "name": "Ander artikel",
                    "quantity": "1",
                    "unitPrice": "0.99",
                    "grossAmount": "0.99",
                    "lineTotal": "0.99",
                    "articleId": "7654321",
                },
            ],
        },
    )

    canonical = normalize_retailer_receipt(
        envelope,
        scan_id="rscan_lidl_weight_discount",
        document_sha256="f" * 64,
    )

    assert canonical.receipt is not None
    assert len(canonical.receipt.lines) == 2
    weighted = canonical.receipt.lines[0]
    assert weighted.gross_amount == Decimal("3.24")
    assert weighted.discount_amount == Decimal("1.17")
    assert weighted.line_total == Decimal("2.07")
    assert canonical.receipt.totals.discount_total == Decimal("1.17")
    assert sum(
        line.line_total or Decimal("0")
        for line in canonical.receipt.lines
        if line.line_type in {"product", "deposit"}
    ) == Decimal("3.06")


def test_lidl_ger_statiegeld_is_financial_not_unpack_inventory():
    """Real-world deposit label remains on the financial receipt, not in Uitpakken."""
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics

    receipt = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="lidl-deposit-6pak-regression",
        receipt={
            "dateTime": "2024-03-11T12:00:00",
            "totalAmount": "9.25",
            "products": [
                {"name": "6pak Ger. Statiegeld", "quantity": "1", "lineTotal": "1.50", "lineType": "deposit"},
                {"name": "Bockworst Bl", "quantity": "1", "lineTotal": "7.75", "lineType": "product"},
            ],
        },
    )
    canonical = normalize_retailer_receipt(receipt, scan_id="deposit_test", document_sha256="f" * 64)
    assert canonical.receipt is not None
    assert canonical.receipt.lines[0].line_type == "deposit"
    assert canonical.receipt.lines[0].line_total == Decimal("1.50")
    assert canonical.receipt.totals.grand_total == Decimal("9.25")

    legacy = canonical_to_receipt_parse_result(canonical)
    deposit = derive_receipt_line_semantics(legacy.lines[0])
    product = derive_receipt_line_semantics(legacy.lines[1])
    assert deposit == {"line_role": "financial", "inventory_eligible": False}
    assert product == {"line_role": "product", "inventory_eligible": True}


@pytest.mark.parametrize("provider", ["lidl", "ah", "jumbo"])
@pytest.mark.parametrize("label", [
    "6pak Ger. statiegeld", "Statiegeld retour", "Emballage", "Fust retour",
    "6-pk ger.st.geld", "8-pk blik st.geld",
])
@pytest.mark.parametrize("explicit_type", [None, "product"])
def test_deposit_never_enters_inventory_across_retailers(provider, label, explicit_type):
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics

    deposit_line = {"name": label, "quantity": 1, "lineTotal": "0.60"}
    if explicit_type is not None:
        deposit_line["lineType"] = explicit_type
    envelope = RetailerReceiptEnvelope(
        provider=provider,
        external_receipt_id=f"{provider}-deposit-check",
        receipt={
            "dateTime": "2026-10-11T12:00:00",
            "totalAmount": "2.60",
            "products": [
                deposit_line,
                {"name": "Melk", "lineType": "product", "quantity": 1, "lineTotal": "2.00"},
            ],
        },
    )
    canonical = normalize_retailer_receipt(
        envelope, scan_id="shared_deposit_test", document_sha256="a" * 64,
    )
    assert canonical.receipt is not None
    assert canonical.receipt.totals.grand_total == Decimal("2.60")
    assert canonical.receipt.lines[0].line_type == "deposit"
    assert canonical.receipt.lines[0].line_total == Decimal("0.60")
    assert canonical.receipt.lines[1].line_type == "product"
    legacy = canonical_to_receipt_parse_result(canonical)
    assert derive_receipt_line_semantics(legacy.lines[0]) == {
        "line_role": "financial", "inventory_eligible": False,
    }
    assert derive_receipt_line_semantics(legacy.lines[1]) == {
        "line_role": "product", "inventory_eligible": True,
    }


@pytest.mark.parametrize("provider", ["lidl", "ah", "jumbo"])
@pytest.mark.parametrize("label", ["Statiegeldvrije fles", "st.geldvrije fles", "kunst.geld speelgoed"])
def test_product_name_containing_deposit_word_is_not_automatically_removed(provider, label):
    envelope = RetailerReceiptEnvelope(
        provider=provider,
        external_receipt_id=f"{provider}-ordinary-product",
        receipt={
            "totalAmount": "2.00",
            "products": [{"name": label, "lineTotal": "2.00"}],
        },
    )
    canonical = normalize_retailer_receipt(
        envelope, scan_id="non_deposit_test", document_sha256="b" * 64,
    )
    assert canonical.receipt.lines[0].line_type == "product"


def test_explicit_payment_line_is_not_reinterpreted_as_deposit():
    envelope = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="explicit-payment",
        receipt={
            "totalAmount": "3.00",
            "products": [
                {"name": "Statiegeld", "lineType": "payment", "lineTotal": "1.00"},
                {"name": "Brood", "lineType": "product", "lineTotal": "2.00"},
            ],
        },
    )
    canonical = normalize_retailer_receipt(
        envelope, scan_id="payment_test", document_sha256="c" * 64,
    )
    assert canonical.receipt.lines[0].line_type == "payment"


@pytest.mark.parametrize(("raw_label", "expected_name", "expected_count", "expected_total"), [
    ("Feta kaas 2 x 1,69 3,38 B", "Feta kaas", 2, "3.38"),
    ("Verse halfvolle melk 0,88 B", "Verse halfvolle melk", 1, "0.88"),
    ("Verse halfvolle melk 0,99 B", "Verse halfvolle melk", 1, "0.99"),
    ("Courgette groen 3 x 0,89 2,67 B", "Courgette groen", 3, "2.67"),
    ("Pinot Grigio 6 x 3,85 23,10 C", "Pinot Grigio", 6, "23.10"),
    ("Lasagnebladen 500g 1,69 B", "Lasagnebladen 500g", 1, "1.69"),
    ("Rundergehakt 12% 3,49 B", "Rundergehakt 12%", 1, "3.49"),
])
def test_lidl_receipt_transaction_tail_preserves_identity_and_source(
    raw_label, expected_name, expected_count, expected_total,
):
    envelope = RetailerReceiptEnvelope(
        provider="lidl",
        external_receipt_id="synthetic-lidl-transaction-line",
        receipt={"date": "2026-10-15", "totalAmount": expected_total,
                 "items": [{"name": raw_label}]},
    )
    result = normalize_retailer_receipt(
        envelope, scan_id="synthetic-lidl", document_sha256="c" * 64,
    )
    line = result.receipt.lines[0]
    assert line.description == expected_name
    assert line.raw_text == raw_label
    assert line.quantity == Decimal(expected_count)
    assert line.line_total == Decimal(expected_total)


def test_lidl_conflicting_explicit_financial_facts_do_not_strip_name():
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
    name = "Verse halfvolle melk 0,88 B"
    cleaned, count, unit, total = clean_lidl_transaction_label(
        name, line_total=Decimal("0.99"),
    )
    assert cleaned == name
    assert count is None and unit is None and total is None


def test_lidl_product_properties_are_not_transaction_suffixes():
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
    for label in ("Lasagnebladen 500g", "Rundergehakt 12%", "Vitamine B12", "Kwastenset"):
        assert clean_lidl_transaction_label(label)[0] == label


def test_lidl_short_store_code_is_not_a_barcode():
    envelope = RetailerReceiptEnvelope(
        provider="lidl", external_receipt_id="synthetic-lidl-code",
        receipt={"date": "2026-10-15", "totalAmount": "0.99",
                 "items": [{"name": "Verse halfvolle melk 0,99 B",
                            "codeInput": "123456", "articleNumber": "123456"}]},
    )
    canonical = normalize_retailer_receipt(
        envelope, scan_id="synthetic-code", document_sha256="d" * 64,
    )
    identifiers = canonical.receipt.lines[0].identifiers
    assert identifiers.retailer_sku == "123456"
    assert identifiers.barcode is None
    assert identifiers.gtin is None


def test_lidl_proven_gtin_shape_is_preserved():
    envelope = RetailerReceiptEnvelope(
        provider="lidl", external_receipt_id="synthetic-lidl-gtin",
        receipt={"date": "2026-10-15", "totalAmount": "0.99",
                 "items": [{"name": "Verse halfvolle melk 0,99 B",
                            "codeInput": "8712345678906"}]},
    )
    canonical = normalize_retailer_receipt(
        envelope, scan_id="synthetic-gtin", document_sha256="e" * 64,
    )
    identifiers = canonical.receipt.lines[0].identifiers
    assert identifiers.gtin == "8712345678906"
    assert identifiers.barcode == "8712345678906"


@pytest.mark.parametrize(("provider", "raw_label", "expected_description"), [
    ("ah", "Verse halfvolle melk 0,99 B", "Verse halfvolle melk 0,99 B"),
    ("jumbo", "Verse halfvolle melk 0,99 B", "Verse halfvolle melk 0,99 B"),
    ("lidl", "Verse halfvolle melk 0,99 B", "Verse halfvolle melk"),
])
def test_provider_normalization_preserves_original_source_line(
    provider, raw_label, expected_description,
):
    """Structured normalization must keep source facts for all three chains."""
    envelope = RetailerReceiptEnvelope(
        provider=provider,
        external_receipt_id=f"{provider}-source-preservation",
        receipt={
            "dateTime": "2026-10-15T12:00:00",
            "totalAmount": "0.99",
            "items": [{"name": raw_label, "quantity": 1, "lineTotal": "0.99"}],
        },
    )
    result = normalize_retailer_receipt(
        envelope, scan_id="synthetic-source-preservation",
        document_sha256="a" * 64,
    )
    assert result.receipt is not None
    assert len(result.receipt.lines) == 1
    line = result.receipt.lines[0]
    assert line.raw_text == raw_label
    assert line.description == expected_description
    assert line.quantity == Decimal("1")
    assert line.line_total == Decimal("0.99")


@pytest.mark.parametrize("total,header_discount,gross,line_total,discount,expected", [
    ("4.00", "1.00", "5.00", "4.00", "1.00", "approved"),
    ("4.00", "0.50", "5.00", "4.00", "1.00", "review_needed"),
    ("4.00", "1.00", "6.00", "4.00", "1.00", "review_needed"),
    ("5.00", "1.00", "5.00", "4.00", "1.00", "review_needed"),
    ("5.00", "0.00", "5.00", "5.00", "0.00", "approved"),
])
def test_lidl_net_discount_is_not_applied_twice(total, header_discount, gross, line_total, discount, expected):
    from app.receipt_ingestion.service_parts.receipt_result_helpers import (
        determine_final_parse_status, _receipt_result_net_sum,
    )
    from app.services.retailer_import_quality import build_import_quality

    canonical = normalize_retailer_receipt(RetailerReceiptEnvelope(
        provider="lidl", external_receipt_id="synthetic-net-discount",
        receipt={"dateTime": "2026-01-01T10:00:00", "totalAmount": total,
                 "discountTotal": header_discount, "products": [
                     {"name": "Synthetic", "quantity": 1, "unitPrice": gross,
                      "grossAmount": gross, "lineTotal": line_total,
                      "discountAmount": discount},
                 ]}), scan_id="synthetic", document_sha256="a" * 64)
    parsed = canonical_to_receipt_parse_result(canonical)
    assert _receipt_result_net_sum(parsed) == Decimal(line_total)
    assert determine_final_parse_status(parsed) == expected
    assert parsed.discount_total == Decimal(header_discount)
    assert parsed.lines[0]["discount_amount"] == float(discount)
    quality = build_import_quality(parsed, "lidl")
    assert quality["financial_check"] == (
        "conditional_arithmetic_match" if expected == "approved" else "not_proven")
    assert quality["original_document_independently_verified"] is False


@pytest.mark.parametrize("label", ["BRABANTIAZGL", "DISNEY ZEGEL", "GLAZENZEGEL", "MINI", "  MiNi  "])
def test_ah_zero_value_campaign_is_metadata_not_physical_stock(label):
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    receipt = {"totalAmount": "2.50", "items": [
        {"name": "CI product", "articleNumber": "123", "quantity": 1, "unitPrice": "2.50", "lineTotal": "2.50"},
        {"name": label, "articleNumber": 0, "quantity": 1, "unitPrice": "0.00", "lineTotal": "0.00"},
    ]}
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-campaign", receipt=receipt)
    canonical = normalize_retailer_receipt(envelope, scan_id="rscan_campaign", document_sha256="b"*64)
    assert canonical.receipt.lines[1].line_type == "footer"
    assert canonical.receipt.lines[1].identifiers is None
    assert canonical.receipt.totals.grand_total == Decimal("2.50")
    assert not canonical.quality.requires_review
    legacy = canonical_to_receipt_parse_result(canonical)
    assert derive_receipt_line_semantics(legacy.lines[1]) == {"line_role": "metadata", "inventory_eligible": False}
    assert envelope.receipt["items"][1]["articleNumber"] == 0


def test_ah_zero_code_is_no_product_identity_and_ambiguous_free_entry_requires_review():
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-zero",
        receipt={"totalAmount": "2.50", "items": [
            {"name": "CI ordinary product", "articleNumber": "0", "quantity": 1, "unitPrice": "2.50", "lineTotal": "2.50"},
            {"name": "CI UNKNOWN FREE ITEM", "articleNumber": "0", "quantity": 1, "unitPrice": "0", "lineTotal": "0"},
        ]})
    canonical = normalize_retailer_receipt(envelope, scan_id="rscan_zero", document_sha256="b"*64)
    assert canonical.receipt.lines[0].line_type == "product"
    assert canonical.receipt.lines[0].identifiers is None
    assert canonical.receipt.lines[1].line_type == "unknown"
    assert canonical.quality.requires_review
    assert "AH_ZERO_CODE_PRODUCT_UNVERIFIED" in {w["code"] for w in canonical.receipt.warnings}


def test_ah_zero_code_paid_koopzegels_preserve_charge_without_inventory():
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-stamps",
        receipt={"totalAmount": "2.70", "stamps": {"amount": "0.20"}, "items": [
            {"name": "CI product", "articleNumber": 123, "quantity": 1, "unitPrice": "2.50", "lineTotal": "2.50"},
            {"name": "Koopzegels", "articleNumber": 0, "quantity": 2, "unitPrice": "0.10", "lineTotal": "0.20"},
        ]})
    canonical = normalize_retailer_receipt(envelope, scan_id="rscan_paid", document_sha256="b"*64)
    assert len(canonical.receipt.lines) == 2
    assert canonical.receipt.lines[1].line_type == "loyalty"
    assert not canonical.quality.requires_review
    legacy = canonical_to_receipt_parse_result(canonical)
    assert derive_receipt_line_semantics(legacy.lines[1]) == {"line_role": "loyalty", "inventory_eligible": False}


def test_ah_campaign_name_alone_does_not_remove_real_numbered_product():
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-numbered",
        receipt={"totalAmount": "2.50", "items": [
            {"name": "DISNEY ZEGEL", "articleNumber": 123, "quantity": 1, "unitPrice": "2.50", "lineTotal": "2.50"},
        ]})
    canonical = normalize_retailer_receipt(envelope, scan_id="rscan_numbered", document_sha256="b"*64)
    assert canonical.receipt.lines[0].line_type == "product"
    assert canonical.receipt.lines[0].identifiers.retailer_sku == "123"



def _stamp_example():
    return RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-tender",
        receipt={"purchaseAt": "2026-01-03T11:00:00", "totalAmount": "12.00",
                 "returnPayment": {"amount": "8.00"},
                 "items": [{"name": "CI product", "articleNumber": 123,
                            "quantity": 1, "unitPrice": "12.00", "lineTotal": "12.00"}]})


def test_ah_explicit_stamp_tender_is_not_a_product_or_charge(monkeypatch):
    import hashlib
    from app.receipt_ingestion.profiles.ah import savings
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    pdf = b"%PDF-1.4\nsynthetic\n%%EOF"
    envelope = _stamp_example()
    envelope.receipt["_ah_pdf_sha256"] = hashlib.sha256(pdf).hexdigest()
    monkeypatch.setattr(savings, "_extract_pdf_text", lambda _: (
        "TOTAAL 12,00\nBETAALD MET:\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 8,00\nPOI: TEST"))
    canonical = normalize_retailer_receipt(envelope, scan_id="synthetic",
                                           document_sha256="b"*64, original_ah_pdf=pdf)
    assert not canonical.quality.requires_review, canonical.receipt.warnings
    assert canonical.receipt.totals.grand_total == Decimal("12")
    assert [line.line_type for line in canonical.receipt.lines] == ["product", "payment", "payment"]
    assert canonical.receipt.lines[-1].line_total == Decimal("20")
    parsed = canonical_to_receipt_parse_result(canonical)
    assert determine_final_parse_status(parsed) == "approved"
    assert derive_receipt_line_semantics(parsed.lines[-1]) == {"line_role": "financial", "inventory_eligible": False}
    for invalid_pdf in (None, pdf + b"changed"):
        replay = normalize_retailer_receipt(envelope, scan_id="synthetic",
                                           document_sha256="b"*64, original_ah_pdf=invalid_pdf)
        assert replay.quality.requires_review
    envelope.receipt["items"][0]["quantity"] = -1
    assert normalize_retailer_receipt(envelope, scan_id="synthetic",
        document_sha256="b"*64, original_ah_pdf=pdf).quality.requires_review


@pytest.mark.parametrize("text", [
    "TOTAAL 12,00\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 8,00",
    "TOTAAL 12,00\nBETAALD MET:\nKOOPZEGELS 21,00\nTERUG:\nRETOUR PIN 8,00",
    "TOTAAL 12,00\nBETAALD MET:\nKOOPZEGELS 20,00\nPIN 1,00\nTERUG:\nRETOUR PIN 8,00",
    "TOTAAL 13,00\nBETAALD MET:\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 8,00",
    "TOTAAL 12,00\nBETAALD MET:\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 8,00\nCONTANT 1,00",
])
def test_ah_stamp_tender_rejects_ambiguous_or_conflicting_blocks(text):
    from app.receipt_ingestion.profiles.ah.savings import explicit_stamp_settlement
    assert explicit_stamp_settlement(text, total=Decimal("12"), refund=Decimal("8")) is None


def test_purchase_stamp_settlement_still_requires_refund_api_evidence():
    from app.receipt_ingestion.profiles.ah.savings import explicit_stamp_settlement
    text = "TOTAAL 12,00\nBETAALD MET:\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 8,00"
    assert explicit_stamp_settlement(text, total=Decimal("12"), refund=None) is None
    assert explicit_stamp_settlement(text, total=Decimal("12"), refund=Decimal("8")) == Decimal("20")
    assert explicit_stamp_settlement("TOTAAL 0,00\nBETAALD MET:\nKOOPZEGELS 20,00\nTERUG:\nRETOUR PIN 20,00", total=Decimal(0), refund=Decimal("20")) is None


def test_purchase_stamp_settlement_cannot_use_empty_purchase_document(monkeypatch):
    import hashlib
    from app.receipt_ingestion.profiles.ah import savings
    pdf = b"%PDF-1.4\nsynthetic\n%%EOF"
    text = ("AANTAL OMSCHRIJVING PRIJS BEDRAG\n0 SUBTOTAAL 0,00\nTOTAAL 0,00\n"
            "BETAALD MET:\nKOOPZEGELS 25,00\nTERUG:\nRETOUR PIN 25,00")
    monkeypatch.setattr(savings, "_extract_pdf_text", lambda _: text)
    assert savings.explicit_stamp_settlement(text, total=Decimal(0), refund=Decimal(25)) == Decimal(25)
    assert savings.verified_stamp_settlement(
        pdf, expected_sha256=hashlib.sha256(pdf).hexdigest(),
        total=Decimal(0), refund=Decimal(25),
    ) is None


@pytest.mark.parametrize("candidate", [
    {"name": "AH MINI", "articleNumber": "0", "lineTotal": "0"},
    {"name": "MINI", "articleNumber": "123", "lineTotal": "0"},
    {"name": "MINI", "articleNumber": "0", "lineTotal": "0.49"},
    {"name": "MINI", "articleNumber": "0", "lineTotal": "0", "barcode": "8712345678906"},
    {"name": "MINI", "articleNumber": "0", "lineTotal": "0", "unitPrice": "0.49"},
    {"name": "MINI", "articleNumber": "0", "lineTotal": "0", "discountAmount": "0.49"},
])
def test_mini_exclusion_requires_exact_nonconflicting_zero_value_source(candidate):
    item = {"quantity": 1, "unitPrice": candidate["lineTotal"], **candidate}
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-mini-guard",
        receipt={"totalAmount": str(Decimal("2.50") + Decimal(item["lineTotal"])), "items": [
            {"name": "CI ordinary product", "articleNumber": "321", "quantity": 1,
             "unitPrice": "2.50", "lineTotal": "2.50"}, item]})
    canonical = normalize_retailer_receipt(envelope, scan_id="rscan_mini_guard", document_sha256="b"*64)
    assert canonical.receipt.lines[1].line_type != "footer"


@pytest.mark.parametrize("provider", ["ah", "jumbo", "lidl", "picnic"])
def test_explicit_exclusion_register_snapshot_is_provider_and_date_specific(provider):
    from datetime import date
    from app.receipt_ingestion.receipt_exclusion_rules import ReceiptExclusionRule
    rule = ReceiptExclusionRule(provider, "ci free gift", "0", valid_from=date(2026, 12, 1),
                                valid_until=date(2026, 12, 31))
    def classify(day, item, rules):
        envelope = RetailerReceiptEnvelope(provider=provider, external_receipt_id="ci-exclusion",
            receipt={"purchaseAt": day, "totalAmount": "2.50", "items": [
                {"name": "CI ordinary product", "articleNumber": "123", "quantity": 1,
                 "unitPrice": "2.50", "lineTotal": "2.50"}, item]})
        return normalize_retailer_receipt(envelope, scan_id="ci-exclusion", document_sha256="b"*64,
                                          exclusion_rules=rules).receipt.lines[1].line_type
    item = {"name": " CI FREE GIFT ", "articleNumber": "0", "quantity": 1, "lineTotal": "0"}
    assert classify("2026-12-01", item, [rule]) == "footer"
    assert classify("2026-12-31", item, [rule]) == "footer"
    assert classify("2027-01-01", item, [rule]) != "footer"
    assert classify("2026-11-30", item, [rule]) != "footer"
    assert classify("2026-12-01", item, []) != "footer"
    for other in [{**item, "articleNumber": "1"}, {**item, "name": "CI FREE GIFTS"},
                  {**item, "barcode": "8712345678906"}, {**item, "unitPrice": "0.49"},
                  {**item, "unitPrice": "0", "currentUnitPrice": "0.49"}]:
        assert classify("2026-12-01", other, [rule]) != "footer"


def test_empty_runtime_snapshot_does_not_restore_seed_mini():
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="ci-deactivation",
        receipt={"totalAmount": "2.50", "items": [
            {"name": "CI ordinary product", "articleNumber": "123", "quantity": 1,
             "unitPrice": "2.50", "lineTotal": "2.50"},
            {"name": "MINI", "articleNumber": "0", "quantity": 1, "lineTotal": "0"}]})
    assert normalize_retailer_receipt(envelope, scan_id="ci-seed", document_sha256="b"*64).receipt.lines[1].line_type == "footer"
    assert normalize_retailer_receipt(envelope, scan_id="ci-empty", document_sha256="b"*64,
                                     exclusion_rules=()).receipt.lines[1].line_type == "unknown"


@pytest.mark.parametrize("offer_lines,expected,header", [
    ("BBOX LU BISCUIT -0,70\nBBOX AHGRILLWPL -0,50", [Decimal("-0.70"), Decimal("-0.50"), None], Decimal("0")),
    ("BBOX LU BISCUIT -0,70\nBBOX UNRELATED -0,50", [Decimal("-0.70"), None, None], Decimal("-0.50")),
])
def test_ah_verified_offer_markers_allocate_only_unique_lines(monkeypatch, offer_lines, expected, header):
    import hashlib
    from app.receipt_ingestion.service_parts import text_extraction
    from app.receipt_ingestion.service_parts.receipt_result_helpers import _receipt_result_total_diff

    pdf = b"%PDF-1.7\nsynthetic evidence\n%%EOF"
    monkeypatch.setattr(text_extraction, "_extract_pdf_text", lambda _: (
        "AANTAL OMSCHRIJVING PRIJS BEDRAG\n"
        "1 BISCUIT 3,00 BB\n1 GRILLWORST 2,00 BB\n1 PASTA 1,00\n"
        "3 SUBTOTAAL 6,00\n" + offer_lines + "\n"
        "UW VOORDEEL 1,20\nWaarvan\nBONUS BOX PREMIUM 1,20\n"
        "SUBTOTAAL 4,80\nTOTAAL 4,80\nBETAALD MET:\nPINNEN 4,80\n"
    ))
    detail = [{"name": row.split(" ", 1)[1].rsplit(" ", 1)[0],
               "amount": {"amount": row.rsplit(" ", 1)[1].replace(",", ".")}}
              for row in offer_lines.splitlines()]
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-bbox",
        receipt={"dateTime": "2026-03-01T10:00:00", "totalAmount": "4.80",
                 "subtotalProducts": {"amount": "6.00"}, "discountTotal": "1.20",
                 "discounts": detail, "_ah_pdf_sha256": hashlib.sha256(pdf).hexdigest(),
                 "products": [{"name": name, "quantity": 1, "lineTotal": gross,
                               "articleNumber": str(i+100)} for i,(name,gross) in
                              enumerate([("BISCUIT","3.00"),("GRILLWORST","2.00"),("PASTA","1.00")])]})
    result = normalize_retailer_receipt(envelope, scan_id="test", document_sha256="a"*64, original_ah_pdf=pdf)
    assert not result.quality.requires_review
    assert [line.discount_amount for line in result.receipt.lines] == expected
    assert result.receipt.totals.discount_total == header
    parsed = canonical_to_receipt_parse_result(result)
    assert _receipt_result_total_diff(parsed) == 0
    assert parsed.discount_total == header
    assert [line.line_total for line in result.receipt.lines] == [Decimal("3"), Decimal("2"), Decimal("1")]
    # Without the original bytes, or on digest mismatch, retain the boncorrectie.
    for source in (None, pdf + b" "):
        unverified = normalize_retailer_receipt(envelope, scan_id="test", document_sha256="a"*64, original_ah_pdf=source)
        assert all(line.discount_amount is None for line in unverified.receipt.lines)
        assert abs(unverified.receipt.totals.discount_total) == Decimal("1.20")


def test_ranked_discount_names_and_ambiguity():
    from app.integrations.receipt_scanners.schemas.canonical_receipt_v1 import ReceiptLineV1, IdentifiersV1
    from app.receipt_ingestion.parsing.discount_helpers import (
        _receipt_discount_name_score, _rank_receipt_discount_targets,
    )
    def item(name, code):
        return ReceiptLineV1(line_number=int(code), line_type="product", raw_text=name,
                             quantity=1, line_total=Decimal("3"),
                             identifiers=IdentifiersV1(retailer_sku=code))
    assert _receipt_discount_name_score("PRINCE", "LU PRINCE") == 75
    assert _receipt_discount_name_score("GRILLWORST", "AHGRILLWPL") == 55
    assert _receipt_discount_name_score("HALF VOLLE MELK", "HV MELK") == 70
    assert _receipt_discount_name_score("REMIA SAUS", "ALLEREMIA") == 65
    assert _receipt_discount_name_score("MELK 1L", "MELK 2L") == 0
    assert _receipt_discount_name_score("WALDK HALF", "ELLWALDKORN") == 65
    products = [item("BISCUIT", "1"), item("BISCUIT CHOC", "2")]
    entries = [("BISCUIT", Decimal(".50")), ("BISCUIT CHOC", Decimal(".60"))]
    assert set(_rank_receipt_discount_targets(products, [0,1], entries, "BBOX", {})) == {
        (0,0,False),(1,1,False)}
    # No order-based tie breaking, and no use of a weaker edge after a tie.
    entries = [("LU BISCUIT", Decimal(".50")), ("LU BISCUIT", Decimal(".60"))]
    assert _rank_receipt_discount_targets(products, [0,1], entries, "BBOX", {}) == []
    products = [item("CI MIX", "1"), item("REMIA SAUS", "2")]
    entries = [("WEEKACTIE", Decimal(".50")), ("ALLEREMIA", Decimal(".60"))]
    assert _rank_receipt_discount_targets(products, [0,1], entries, "BBOX", {}) == [(1,1,False)]
    aliases = {("BBOX","weekactie"): ("1","ci mix")}
    assert set(_rank_receipt_discount_targets(products, [0,1], entries, "BBOX", aliases)) == {
        (0,0,False),(1,1,False)}
    assert _rank_receipt_discount_targets(products, [0,1], entries, "BONUS", aliases) == [(1,1,False)]
    # A changed SKU never inherits the remembered promotion.
    products[0] = item("CI MIX", "3")
    assert _rank_receipt_discount_targets(products, [0,1], entries, "BBOX", aliases) == [(1,1,False)]
    assert _rank_receipt_discount_targets(products, [0], [entries[0]], "BBOX", {}) == [(0,0,True)]


def test_ah_discount_learning_requires_independent_source_and_reuses_exact_tuple(monkeypatch):
    import hashlib
    from app.receipt_ingestion.service_parts import text_extraction

    pdf = b"%PDF-1.7\nsynthetic alias evidence\n%%EOF"
    def normalize(products, offers, *, aliases=None, evidence=None):
        subtotal = sum((Decimal(p["lineTotal"]) for p in products), Decimal(0))
        discount = sum((Decimal(o["amount"]) for o in offers), Decimal(0))
        total = subtotal + discount
        rows = ["AANTAL OMSCHRIJVING PRIJS BEDRAG"]
        rows.extend(f"1 {p['name']} {Decimal(p['lineTotal']):.2f} BB" for p in products)
        rows.append(f"{len(products)} SUBTOTAAL {subtotal:.2f}")
        rows.extend(f"BBOX {o['name']} {Decimal(o['amount']):.2f}" for o in offers)
        rows.extend([f"UW VOORDEEL {-discount:.2f}", f"TOTAAL {total:.2f}", "BETAALD MET:", f"PINNEN {total:.2f}"])
        monkeypatch.setattr(text_extraction, "_extract_pdf_text", lambda _: "\n".join(rows))
        envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-alias",
            receipt={"purchaseAt":"2026-03-01", "totalAmount":str(total),
                     "subtotalProducts":{"amount":str(subtotal)}, "discountTotal":str(-discount),
                     "discounts":offers, "products":products, "_ah_pdf_sha256":hashlib.sha256(pdf).hexdigest()})
        return normalize_retailer_receipt(envelope, scan_id="test", document_sha256="b"*64,
            original_ah_pdf=pdf, discount_aliases=aliases, discount_evidence=evidence)
    item = {"name":"CI MIX","articleNumber":"123","quantity":1,"lineTotal":"3.00"}
    offer = {"name":"WEEKACTIE","amount":"-0.50"}
    evidence = []
    first = normalize([item], [offer], evidence=evidence)
    assert first.receipt.lines[0].discount_amount == Decimal("-0.50")
    assert evidence == [("BBOX","weekactie","123","ci mix")]
    other = {"name":"CI PASTA","articleNumber":"456","quantity":1,"lineTotal":"2.00"}
    offers = [offer, {"name":"CI PASTA","amount":"-0.25"}]
    evidence = []
    unlearned = normalize([item,other], offers, evidence=evidence)
    assert [l.discount_amount for l in unlearned.receipt.lines] == [None,Decimal("-0.25")]
    assert evidence == []
    learned = normalize([item,other], offers,
                        aliases={("BBOX","weekactie"):("123","ci mix")}, evidence=evidence)
    assert [l.discount_amount for l in learned.receipt.lines] == [Decimal("-0.50"),Decimal("-0.25")]
    assert learned.receipt.totals.discount_total == 0
    assert evidence == [], "Remembered or lexical matches must not produce new proof"



@pytest.mark.parametrize("label", ["Statiegeld retour", "Emballage", "Fust retour", "6pak Ger. statiegeld"])
def test_jumbo_signed_deposit_validates_and_stays_out_of_stock(label):
    from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics

    envelope = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id="TEST-SIGNED-01", receipt={
        "transactionId": "TEST-SIGNED-01", "purchaseDateTime": "2026-10-11T12:00:00",
        "grandTotal": "2.50", "depositTotal": "-0.50", "discountTotal": "0.00",
        "items": [
            {"description": "Brood", "lineType": "product", "quantity": 1,
             "unitPrice": "3.00", "lineTotal": "3.00"},
            {"description": label, "lineType": "deposit", "quantity": 1,
             "unitPrice": "-0.50", "lineTotal": "-0.50"},
        ],
    })
    original = envelope.stable_json_bytes()
    validate_jumbo_receipt_for_import(envelope)
    assert envelope.stable_json_bytes() == original
    canonical = normalize_retailer_receipt(envelope, scan_id="signed_jumbo", document_sha256="d" * 64)
    assert canonical.receipt.totals.grand_total == Decimal("2.50")
    assert canonical.receipt.totals.deposit_total == Decimal("-0.50")
    assert canonical.receipt.lines[1].line_total == Decimal("-0.50")
    assert canonical.receipt.lines[1].line_type == "deposit"
    legacy = canonical_to_receipt_parse_result(canonical)
    assert derive_receipt_line_semantics(legacy.lines[0])["inventory_eligible"] is True
    assert derive_receipt_line_semantics(legacy.lines[1])["inventory_eligible"] is False

    envelope.receipt["depositTotal"] = "0.50"
    with pytest.raises(ValueError, match="statiegeldtotaal"):
        validate_jumbo_receipt_for_import(envelope)


@pytest.mark.parametrize("kind", ["product", "deposit"])
def test_jumbo_unknown_negative_line_cannot_be_passed_off_as_deposit(kind):
    from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import

    envelope = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id="TEST-SIGNED-02", receipt={
        "transactionId": "TEST-SIGNED-02", "purchaseDateTime": "2026-10-11T12:00:00",
        "grandTotal": "2.50", "depositTotal": "-0.50" if kind == "deposit" else "0.00",
        "discountTotal": "0.00", "items": [
            {"description": "Brood", "lineType": "product", "quantity": 1,
             "unitPrice": "3.00", "lineTotal": "3.00"},
            {"description": "Onbekende correctie", "lineType": kind, "quantity": 1,
             "unitPrice": "-0.50", "lineTotal": "-0.50"},
        ],
    })
    with pytest.raises(ValueError, match=r"Negatieve Jumbo-.*regel 2"):
        validate_jumbo_receipt_for_import(envelope)


@pytest.mark.parametrize("label", ["Korting brood", "Prijsvoordeel", "In prijs verlaagd"])
def test_jumbo_signed_discount_retains_financial_sign_and_excludes_inventory(label):
    from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics

    envelope = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id="TEST-SIGNED-03", receipt={
        "transactionId": "TEST-SIGNED-03", "purchaseDateTime": "2026-10-11T12:00:00",
        "grandTotal": "2.50", "depositTotal": "0.00", "discountTotal": "0.50", "items": [
            {"description": "Brood", "lineType": "product", "quantity": 1,
             "unitPrice": "3.00", "lineTotal": "3.00"},
            {"description": label, "lineType": "discount", "quantity": 1,
             "unitPrice": "-0.50", "lineTotal": "-0.50"},
        ],
    })
    validate_jumbo_receipt_for_import(envelope)
    canonical = normalize_retailer_receipt(envelope, scan_id="signed_jumbo", document_sha256="d" * 64)
    assert canonical.receipt.totals.grand_total == Decimal("2.50")
    assert canonical.receipt.lines[1].line_total == Decimal("-0.50")
    assert canonical.receipt.lines[1].line_type == "discount"
    legacy = canonical_to_receipt_parse_result(canonical)
    assert derive_receipt_line_semantics(legacy.lines[1])["inventory_eligible"] is False
    envelope.receipt["discountTotal"] = "0.00"
    with pytest.raises(ValueError, match="kortingstotaal"):
        validate_jumbo_receipt_for_import(envelope)


@pytest.mark.parametrize("provider", ["ah", "lidl"])
def test_jumbo_validator_leaves_other_retailer_payloads_untouched(provider):
    from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import

    envelope = RetailerReceiptEnvelope(provider=provider, external_receipt_id="UNCHANGED", receipt={
        "items": [{"description": "Onbekende correctie", "lineTotal": "-0.50"}],
    })
    original = envelope.stable_json_bytes()
    validate_jumbo_receipt_for_import(envelope)
    assert envelope.stable_json_bytes() == original



@pytest.mark.parametrize("label,barcode,expected_type", [
    ("KOOPZEGEL DIGITAAL", None, "loyalty"),
    ("  Koopzegel   Digitaal ", None, "loyalty"),
    ("Koopzegel digitaal map", None, "product"),
    ("KOOPZEGEL DIGITAAL", "8712345678906", "product"),
])
def test_jumbo_signed_digital_stamp_keeps_money_and_canonical_role(label, barcode, expected_type):
    from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status

    stamp = {"description": label, "lineType": "product", "quantity": 2,
             "unitPrice": "0.10", "lineTotal": "0.20"}
    if barcode:
        stamp["barcode"] = barcode
    envelope = RetailerReceiptEnvelope(
        provider="jumbo", external_receipt_id="CI-STAMPS-01", receipt={
            "transactionId": "CI-STAMPS-01", "purchaseDateTime": "2026-10-11T12:00:00",
            "grandTotal": "2.20", "depositTotal": "0.00", "discountTotal": "0.00",
            "items": [{"description": "CI brood", "lineType": "product", "quantity": 1,
                       "unitPrice": "2.00", "lineTotal": "2.00"}, stamp],
        },
    )
    original = envelope.stable_json_bytes()
    validate_jumbo_receipt_for_import(envelope)
    canonical = normalize_retailer_receipt(envelope, scan_id="signed_stamp", document_sha256="d" * 64)
    assert envelope.stable_json_bytes() == original
    assert canonical.receipt.totals.grand_total == Decimal("2.20")
    assert canonical.receipt.lines[1].line_total == Decimal("0.20")
    assert canonical.receipt.lines[1].line_type == expected_type
    legacy = canonical_to_receipt_parse_result(canonical)
    assert derive_receipt_line_semantics(legacy.lines[0])["inventory_eligible"] is True
    assert derive_receipt_line_semantics(legacy.lines[1])["inventory_eligible"] == (expected_type == "product")
    assert determine_final_parse_status(legacy) == "approved"


def test_jumbo_stamp_is_not_proof_of_a_physical_product():
    from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import

    envelope = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id="CI-STAMPS-02", receipt={
        "transactionId": "CI-STAMPS-02", "purchaseDateTime": "2026-10-11T12:00:00",
        "grandTotal": "0.20", "depositTotal": "0.00", "discountTotal": "0.00",
        "items": [{"description": "KOOPZEGEL DIGITAAL", "lineType": "product",
                   "quantity": 2, "unitPrice": "0.10", "lineTotal": "0.20"}],
    })
    with pytest.raises(ValueError, match="geen producten"):
        validate_jumbo_receipt_for_import(envelope)

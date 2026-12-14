from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.integrations.retailer_accounts.ah import (
    AHAccountSession,
    AHReceiptClient,
    AHReceiptSummary,
    build_ah_login_url,
    extract_ah_authorization_code,
)
from app.integrations.retailer_receipts.normalizer import normalize_retailer_receipt
from app.services.retailer_account_runtime_store import (
    ah_session_status,
    delete_ah_session,
    get_ah_session,
    set_ah_session,
)


def test_ah_login_url_uses_browser_oauth_contract() -> None:
    parsed = urlparse(build_ah_login_url())
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "login.ah.nl"
    assert parsed.path == "/login"
    assert query["client_id"] == ["appie-ios"]
    assert query["response_type"] == ["code"]
    assert query["redirect_uri"] == ["appie://login-exit"]


def test_extract_ah_authorization_code_accepts_raw_code_and_redirect() -> None:
    assert extract_ah_authorization_code("abc123") == "abc123"
    assert (
        extract_ah_authorization_code("appie://login-exit?code=abc%2B123")
        == "abc+123"
    )


def test_exchange_code_never_requires_password() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["json"] = request.content.decode()
        return httpx.Response(
            200,
            json={
                "access_token": "access-value",
                "refresh_token": "refresh-value",
                "expires_in": 7200,
            },
        )

    http = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://api.ah.nl",
    )
    client = AHReceiptClient(http_client=http, base_url="https://api.ah.nl")
    session = client.exchange_code("appie://login-exit?code=one-time-code")

    assert seen["path"] == "/mobile-auth/v1/auth/token"
    assert '"clientId":"appie-ios"' in str(seen["json"])
    assert '"code":"one-time-code"' in str(seen["json"])
    assert "password" not in str(seen["json"]).lower()
    assert session.access_token == "access-value"
    assert session.refresh_token == "refresh-value"


def test_expired_session_refreshes_before_graphql_receipt_list() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/mobile-auth/v1/auth/token/refresh":
            return httpx.Response(
                200,
                json={
                    "access_token": "new-access",
                    "refresh_token": "new-refresh",
                    "expires_in": 7200,
                },
            )
        assert request.headers["authorization"] == "Bearer new-access"
        return httpx.Response(
            200,
            json={
                "data": {
                    "posReceiptsPage": {
                        "posReceipts": [
                            {
                                "id": "receipt-1",
                                "dateTime": "2026-03-20T16:27:00",
                                "totalAmount": {"amount": 5.02},
                            }
                        ]
                    }
                }
            },
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = AHReceiptClient(http_client=http)
    expired = AHAccountSession(
        access_token="old-access",
        refresh_token="old-refresh",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )

    active, receipts = client.list_receipts(expired)

    assert paths == ["/mobile-auth/v1/auth/token/refresh", "/graphql"]
    assert active.access_token == "new-access"
    assert receipts == [
        AHReceiptSummary(
            receipt_id="receipt-1",
            date_time="2026-03-20T16:27:00",
            total_amount=5.02,
        )
    ]


def test_ah_receipt_details_map_to_existing_retailer_envelope_and_canonical_contract() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/graphql"
        return httpx.Response(
            200,
            json={
                "data": {
                    "posReceiptDetails": {
                        "id": "receipt-1",
                        "memberId": "member-1",
                        "products": [
                            {
                                "id": 111,
                                "quantity": 1,
                                "name": "POEDERSUIKER",
                                "price": {"amount": 1.19},
                                "amount": {"amount": 1.19},
                            },
                            {
                                "id": 222,
                                "quantity": 1,
                                "name": "AH POFFERTJE",
                                "price": {"amount": 2.19},
                                "amount": {"amount": 2.19},
                            },
                        ],
                        "discounts": [
                            {"name": "BONUS BOX PREMIUM", "amount": {"amount": -0.15}}
                        ],
                        "payments": [
                            {"method": "PIN", "amount": {"amount": 5.02}}
                        ],
                    }
                }
            },
        )

    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    session = AHAccountSession("access", "refresh")
    summary = AHReceiptSummary("receipt-1", "2026-03-20T16:27:00", 5.02)

    _, envelope = client.get_receipt_envelope(session, summary)

    assert envelope.provider == "ah"
    assert envelope.external_receipt_id == "receipt-1"
    assert envelope.receipt["discountTotal"] == 0.15
    assert envelope.receipt["products"][0]["retailerSku"] == 111

    canonical = normalize_retailer_receipt(
        envelope,
        scan_id="scan-1",
        document_sha256="a" * 64,
    )
    assert canonical.receipt.transaction.purchase_date.isoformat() == "2026-03-20"
    assert str(canonical.receipt.totals.grand_total) == "5.02"
    assert [line.description for line in canonical.receipt.lines] == [
        "POEDERSUIKER",
        "AH POFFERTJE",
    ]


def test_runtime_session_store_is_household_scoped_and_exposes_no_tokens() -> None:
    delete_ah_session("household-a")
    delete_ah_session("household-b")
    session = AHAccountSession("secret-access", "secret-refresh")
    set_ah_session("household-a", session)

    assert get_ah_session("household-a") == session
    assert get_ah_session("household-b") is None
    status = ah_session_status("household-a")
    assert status["connected"] is True
    assert "secret-access" not in str(status)
    assert "secret-refresh" not in str(status)

    delete_ah_session("household-a")


def test_ah_discount_reconciliation_keeps_nonphysical_discounts_out_of_stock_lines() -> None:
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope

    source = RetailerReceiptEnvelope(
        provider="ah",
        external_receipt_id="synthetic-discount-receipt",
        receipt={
            "id": "synthetic-discount-receipt",
            "dateTime": "2026-10-01T12:00:00",
            "totalAmount": 3.23,
            "discountTotal": 0.15,
            "products": [
                {"name": "Artikel A", "quantity": 1, "unitPrice": 1.19, "lineTotal": 1.19},
                {"name": "Artikel B", "quantity": 1, "unitPrice": 2.19, "lineTotal": 2.19},
            ],
            "discounts": [{"name": "Bonus", "amount": {"amount": -0.15}}],
            "payments": [{"method": "PIN", "amount": {"amount": 3.23}}],
        },
    )
    result = normalize_retailer_receipt(
        source, scan_id="synthetic-1", document_sha256="a" * 64,
    )
    assert str(result.receipt.totals.discount_total) == '0.15'
    assert str(result.receipt.totals.grand_total) == '3.23'
    assert len(result.receipt.lines) == 2
    assert all(line.line_type == "product" for line in result.receipt.lines)
    assert result.quality.requires_review is False


def test_ah_unreconciled_total_is_flagged_for_review() -> None:
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope

    source = RetailerReceiptEnvelope(
        provider="ah",
        external_receipt_id="synthetic-mismatch",
        receipt={
            "id": "synthetic-mismatch",
            "dateTime": "2026-10-01T12:00:00",
            "totalAmount": 5.02,
            "discountTotal": 0.15,
            "products": [
                {"name": "Artikel A", "quantity": 1, "lineTotal": 1.19},
                {"name": "Artikel B", "quantity": 1, "lineTotal": 2.19},
            ],
        },
    )
    result = normalize_retailer_receipt(
        source, scan_id="synthetic-2", document_sha256="b" * 64,
    )
    assert result.quality.requires_review is True
    assert any(
        warning["code"] == "AH_TOTAL_RECONCILIATION_REQUIRED"
        for warning in result.receipt.warnings
    )
    assert str(result.receipt.totals.grand_total) == '5.02'
    assert len(result.receipt.lines) == 2


def test_ah_empty_products_exposes_only_safe_structure_counts() -> None:
    """Empty AH receipt details must be diagnosable without exposing source data."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"posReceiptDetails": {
            "id": "private-receipt",
            "memberId": "private-member",
            "products": [],
            "items": [{"name": "PRIVATE ARTICLE", "amount": {"amount": 123}}],
            "discounts": [{"name": "PRIVATE DISCOUNT"}],
            "payments": [{"method": "PRIVATE PAYMENT"}],
            "access_token": "private-token",
        }}})

    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    _, envelope = client.get_receipt_envelope(
        AHAccountSession("private-access", "private-refresh"),
        AHReceiptSummary("private-receipt", "2026-10-01T12:00:00", 1.0),
    )
    report = envelope.receipt["_ah_structure_diagnostic"]
    assert report == {
        "products_type": "list",
        "raw_products_count": 0,
        "mapped_products_count": 0,
        "alternate_fields": ["items"],
        "discounts_count": 1,
        "payments_count": 1,
        "basic_query_status": "basic_query_no_products",
        "original_pdf_available": False,
    }
    assert "private" not in str(report).lower()


def test_ah_receipt_list_supports_real_offset_pagination():
    requests = []
    def handler(request: httpx.Request) -> httpx.Response:
        import json
        payload = json.loads(request.content)
        offset = payload["variables"]["offset"]
        requests.append(offset)
        return httpx.Response(200, json={"data":{"posReceiptsPage":{"posReceipts":[
            {"id": "receipt-" + str(offset), "dateTime": "2026-01-02T10:00:00Z",
             "totalAmount": {"amount": 1.99}}
        ]}}})
    client = AHReceiptClient(
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        base_url="https://api.ah.nl",
    )
    session = AHAccountSession(access_token="valid", refresh_token="token", expires_at=None, member_id="member")
    session, page = client.list_receipts(session, offset=100, limit=100)
    assert requests == [100]
    assert [row.receipt_id for row in page] == ["receipt-100"]


def test_ah_explicit_stamps_and_discount_reconcile_through_final_parser():
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    import json

    def handler(request):
        query = json.loads(request.content)["query"]
        if "posReceiptPdf" in query:
            return httpx.Response(200, json={"data": {"posReceiptPdf": None}})
        assert "stamps { quantity amount { amount } }" in query
        assert "deposit { amount }" in query
        return httpx.Response(200, json={"data": {"posReceiptDetails": {
            "id": "synthetic", "products": [{"id": 123, "name": "Testartikel", "quantity": 2,
                "price": {"amount": 10}, "amount": {"amount": 20}}],
            "discounts": [{"name": "Bonus", "amount": {"amount": -5}}],
            "discountTotal": {"amount": 5}, "stamps": {"quantity": 30, "amount": {"amount": 3}},
            "payments": [{"method": "PIN", "amount": {"amount": 18}}],
        }}})
    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    _, envelope = client.get_receipt_envelope(AHAccountSession("test", "test"), AHReceiptSummary("synthetic", "2026-01-01T10:00:00", 18))
    canonical = normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="a"*64)
    assert [line.line_type for line in canonical.receipt.lines] == ["product", "loyalty"]
    assert canonical.quality.requires_review is False
    assert determine_final_parse_status(canonical_to_receipt_parse_result(canonical)) == "approved"
    # An unexplained balance must not be approved even with the new fields.
    envelope.receipt["totalAmount"] = 19
    canonical = normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="a"*64)
    assert determine_final_parse_status(canonical_to_receipt_parse_result(canonical)) == "review_needed"


def test_ah_explicit_financial_components_keep_stock_and_discount_contracts():
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    from decimal import Decimal
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-financial", receipt={
        "dateTime": "2026-01-01T10:00:00", "totalAmount": 11.55,
        "total": {"amount": 11.55}, "discountTotal": 1,
        "products": [{"name": "Synthetic product", "quantity": 2, "lineTotal": 10,
                      "deposit": {"amount": 0.5}, "packageTax": {"amount": 0.05}}],
        "stamps": {"quantity": 20, "amount": {"amount": 2}},
    })
    canonical = normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="b"*64)
    result = canonical_to_receipt_parse_result(canonical)
    assert result.discount_total == Decimal("-1")
    assert [line["line_type"] for line in result.lines] == ["product", "deposit", "fee", "loyalty"]
    assert [derive_receipt_line_semantics(line)["inventory_eligible"] for line in result.lines] == [True, False, False, False]
    assert result.lines[-1]["unit_price"] == 0.1
    assert determine_final_parse_status(result) == "approved"
    envelope.receipt["total"] = {"amount": 12}
    result = canonical_to_receipt_parse_result(normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="b"*64))
    assert determine_final_parse_status(result) == "review_needed"


def test_ah_return_payment_is_retained_and_requires_review_without_stock_line():
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    from decimal import Decimal

    payload = {
        "dateTime": "2026-01-01T10:00:00", "totalAmount": 10,
        "products": [{"name": "Synthetic product", "quantity": 1, "lineTotal": 10}],
        "returnPayment": {"method": "PIN", "amount": {"amount": 2}},
    }
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-return", receipt=payload)
    canonical = normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="c"*64)
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    assert [line.line_type for line in canonical.receipt.lines] == ["product", "payment"]
    assert canonical.receipt.lines[1].line_total == Decimal("2")
    assert canonical.receipt.lines[1].quantity is None
    assert canonical.receipt.lines[1].unit_price is None
    assert canonical.receipt.totals.grand_total == Decimal("10")
    assert envelope.receipt["returnPayment"]["amount"]["amount"] == 2
    assert derive_receipt_line_semantics(canonical_to_receipt_parse_result(canonical).lines[1]) == {
        "line_role": "financial", "inventory_eligible": False,
    }
    assert any(w["code"] == "AH_RETURN_PAYMENT_REVIEW_REQUIRED" for w in canonical.receipt.warnings)
    assert determine_final_parse_status(canonical_to_receipt_parse_result(canonical)) == "review_needed"
    payload["products"].append({"name": "Retourbetaling", "lineType": "payment", "lineTotal": "2"})
    canonical = normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="c"*64)
    assert [line.line_type for line in canonical.receipt.lines].count("payment") == 1
    assert determine_final_parse_status(canonical_to_receipt_parse_result(canonical)) == "review_needed"
    payload["products"].pop()
    for value in (None, {"method": "PIN", "amount": {"amount": 0}}):
        envelope.receipt["returnPayment"] = value
        canonical = normalize_retailer_receipt(envelope, scan_id="synthetic", document_sha256="c"*64)
        assert determine_final_parse_status(canonical_to_receipt_parse_result(canonical)) == "approved"


def test_ah_original_pdf_is_requested_for_same_receipt_and_kept_separate():
    import base64
    import json
    pdf = b"%PDF-1.4\nsynthetic source\n%%EOF\n"
    requests = []
    def handler(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.url.host == "api.ah.nl"
        payload = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer synthetic-access"
        assert payload["variables"] == {"id": "synthetic-pdf"}
        if "posReceiptPdf" in payload["query"]:
            assert "posReceiptPdf(id: $id) { pdfBase64 }" in payload["query"]
            return httpx.Response(200, json={"data": {"posReceiptPdf": {"pdfBase64": base64.b64encode(pdf).decode("ascii")}}})
        return httpx.Response(200, json={"data": {"posReceiptDetails": {"id": "synthetic-pdf", "products": [{"name": "Synthetic item", "quantity": 1, "amount": {"amount": 2}}]}}})
    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    _, envelope = client.get_receipt_envelope(AHAccountSession("synthetic-access", "synthetic-refresh"), AHReceiptSummary("synthetic-pdf", "2026-01-01T10:00:00", 2))
    assert len(requests) == 2
    from app.services.retailer_receipt_import_service import _sanitize_envelope_and_snapshot
    sanitized, document = _sanitize_envelope_and_snapshot(envelope)
    assert document == pdf
    assert "_sourcePdfDataUrl" not in sanitized.receipt
    assert base64.b64encode(pdf).decode("ascii") not in repr(sanitized.receipt)
    assert len(sanitized.receipt["products"]) == 1


def test_ah_pdf_never_fetches_a_returned_url():
    import json
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "POST"
        assert "pdfBase64" in json.loads(request.content)["query"]
        return httpx.Response(200, json={"data": {"posReceiptPdf": {
            "url": "https://127.0.0.1/private",
        }}})

    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    session = AHAccountSession("synthetic-access", "synthetic-refresh")
    assert client.get_original_receipt_pdf_observation(session, "synthetic") == (
        None, "document_base64_missing",
    )
    assert len(requests) == 1


@pytest.mark.parametrize("value,expected", [
    (None, "document_base64_missing"),
    ("", "document_base64_missing"),
    (42, "query_shape_unverified"),
    ("not!base64", "document_content_rejected"),
    ("bm90IGEgcGRm", "document_content_rejected"),
    ("JVBERi0xLjQK", "document_content_rejected"),
])
def test_ah_pdf_base64_validation(value, expected):
    from app.integrations.retailer_accounts.ah import _decode_original_pdf
    assert _decode_original_pdf(value) == (None, expected)


def test_ah_pdf_rejects_oversize_encoded_and_decoded_payload(monkeypatch):
    import base64
    from app.integrations.retailer_accounts import ah
    monkeypatch.setattr(ah, "_MAX_RECEIPT_PDF_BYTES", 13)
    # 16 bytes exceed the encoded cap; 14 bytes fit the encoded cap but
    # exceed the decoded cap (base64 padding rounds to a multiple of four).
    for value in (b"x" * 16, b"x" * 14):
        assert ah._decode_original_pdf(base64.b64encode(value).decode("ascii")) == (
            None, "document_size_rejected",
        )


@pytest.mark.parametrize("status,expected", [
    (400, "query_http_bad_request"),
    (401, "query_http_auth_rejected"),
    (403, "query_http_auth_rejected"),
    (429, "query_http_rate_limited"),
    (503, "query_http_server_error"),
    (404, "query_http_rejected"),
])
def test_ah_pdf_http_failures_are_distinguished_without_provider_details(status, expected):
    def handler(request):
        return httpx.Response(status, json={"error": "private provider detail"})

    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    session = AHAccountSession("synthetic-access", "synthetic-refresh")
    assert client.get_original_receipt_pdf_observation(session, "synthetic") == (None, expected)


def test_ah_pdf_failure_does_not_discard_usable_receipt():
    import json
    def handler(request):
        if "posReceiptPdf" in json.loads(request.content)["query"]:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": {"posReceiptDetails": {"id": "synthetic-pdf", "products": [{"name": "Synthetic item", "quantity": 1, "amount": {"amount": 2}}]}}})
    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    _, envelope = client.get_receipt_envelope(AHAccountSession("synthetic-access", "synthetic-refresh"), AHReceiptSummary("synthetic-pdf", "2026-01-01T10:00:00", 2))
    assert "_sourcePdfDataUrl" not in envelope.receipt
    assert len(envelope.receipt["products"]) == 1


def test_ah_missing_source_fields_are_not_approved_by_arithmetic():
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    for line, reason in [
        ({"name": "Synthetic", "quantity": 2, "unitPrice": 5}, "MISSING_LINE_TOTAL"),
        ({"name": "Synthetic", "lineTotal": 10}, "AH_PRODUCT_FIELDS_MISSING"),
        ({"quantity": 1, "lineTotal": 10}, "AH_PRODUCT_FIELDS_MISSING"),
    ]:
        envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-fields",
            receipt={"totalAmount": 10, "products": [line]})
        result = canonical_to_receipt_parse_result(normalize_retailer_receipt(
            envelope, scan_id="synthetic", document_sha256="a"*64))
        assert determine_final_parse_status(result) == "review_needed"
        assert reason in result.parser_diagnostics["ah_review_reasons"]


def test_ah_null_products_compares_basic_query_and_original_pdf_without_inventing_lines():
    import json
    import base64
    calls = []
    def handler(request):
        calls.append(request)
        assert request.method == "POST"
        body = json.loads(request.content)
        assert body["variables"] == {"id": "synthetic"}
        assert request.headers["authorization"] == "Bearer synthetic-access"
        if "posReceiptPdf" in body["query"]:
            return httpx.Response(200, json={"data":{"posReceiptPdf":{
                "pdfBase64": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode("ascii")}}})
        products = [{"name":"Synthetic", "quantity":1, "amount":{"amount":2}}] if "FetchReceiptBasic" in body["query"] else None
        return httpx.Response(200, json={"data":{"posReceiptDetails":{"id":"synthetic","memberId":"synthetic-member",
            "products":products,"payments":[{"amount":{"amount":2}}]}}})
    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    session = AHAccountSession("synthetic-access","synthetic-refresh",member_id="synthetic-member")
    active, envelope = client.get_receipt_envelope(session, AHReceiptSummary("synthetic","2026-01-01T10:00:00",2))
    assert active == session
    assert envelope.receipt["products"] == []
    diagnostic = envelope.receipt["_ah_structure_diagnostic"]
    assert diagnostic["basic_query_status"] == "basic_query_has_products"
    assert diagnostic["original_pdf_available"] is True
    assert envelope.receipt["_sourcePdfDataUrl"].startswith("data:application/pdf;base64,")
    assert len(calls) == 3


def test_ah_explicit_member_conflict_rejects_receipt_before_pdf_or_probe():
    import pytest
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={"data":{"posReceiptDetails":{
            "id":"synthetic","memberId":"different-member","products":None}}})
    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ValueError, match="actieve winkelidentiteit"):
        client.get_receipt_envelope(AHAccountSession("access","refresh",member_id="expected-member"),
                                    AHReceiptSummary("synthetic",None,2))
    assert len(calls) == 1


def test_ah_explicit_financial_representations_are_not_added_twice():
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from decimal import Decimal
    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-overlap", receipt={
        "totalAmount": "10.30", "discountTotal": "1.00",
        "subtotalProducts": {"amount": {"amount": "10.00"}},
        "products": [
            {"name": "Testproduct", "quantity": 1, "lineTotal": "10.00", "deposit": {"amount": "0.30"}},
            {"name": "Statiegeld", "lineType": "deposit", "lineTotal": "0.30"},
            {"name": "Koopzegels", "lineType": "loyalty", "lineTotal": "1.00"},
            {"name": "Bonus", "lineType": "discount", "lineTotal": "-1.00"},
        ],
        "stamps": {"amount": {"amount": "1.00"}},
        "discounts": [{"amount": {"amount": "-1.00"}}],
    })
    result = normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    assert not result.quality.requires_review
    assert [line.line_type for line in result.receipt.lines] == ["product", "deposit", "loyalty", "discount"]
    assert result.receipt.totals.deposit_total == Decimal("0.30")
    assert result.receipt.lines[2].quantity is None
    source.receipt["stamps"]["amount"]["amount"] = "2.00"
    result = normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    assert result.quality.requires_review


def test_ah_net_discount_needs_subtotal_evidence_and_consistent_discount_details():
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-net", receipt={
        "totalAmount": "9.00", "discountTotal": "1.00",
        "products": [{"name": "Testproduct", "quantity": 1, "lineTotal": "9.00"}],
        "discounts": [{"amount": {"amount": "-1.00"}}],
    })
    def normalize():
        return normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    assert normalize().quality.requires_review
    source.receipt["subtotalProducts"] = {"amount": {"amount": "10.00"}}
    # AH subtotalProducts has a nested money object; use the actual query shape.
    assert not normalize().quality.requires_review
    source.receipt["discounts"][0]["amount"]["amount"] = "-2.00"
    assert normalize().quality.requires_review


@pytest.mark.parametrize("response,expected", [
    ({"errors": [{"message": "private provider detail"}]}, "query_graphql_rejected"),
    ({"data": {}}, "query_shape_unverified"),
    ({"data": {"posReceiptPdf": None}}, "document_unavailable"),
    ({"data": {"posReceiptPdf": {}}}, "document_base64_missing"),
    ({"data": {"posReceiptPdf": {"url": "https://untrusted.invalid/private"}}}, "document_base64_missing"),
    ({"data": {"posReceiptPdf": {"pdfBase64": "private-invalid-data!"}}}, "document_content_rejected"),
])
def test_ah_pdf_retrieval_observations_do_not_expose_provider_details(response, expected):
    def handler(request):
        assert request.method == "POST"
        return httpx.Response(200, json=response)
    client = AHReceiptClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    session = AHAccountSession("synthetic-access", "synthetic-refresh")
    assert client.get_original_receipt_pdf_observation(session, "synthetic") == (None, expected)
    assert client.get_original_receipt_pdf(session, "synthetic") is None


def test_ah_pdf_retrieval_observation_is_not_part_of_stored_source():
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.services.retailer_receipt_import_service import _sanitize_envelope_and_snapshot
    envelope = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic",
        receipt={"products": [{"name": "Synthetic"}],
                 "_ah_pdf_retrieval_observation": "query_failed"})
    sanitized, document = _sanitize_envelope_and_snapshot(envelope)
    assert "_ah_pdf_retrieval_observation" not in sanitized.receipt
    assert document is None


def test_ah_legacy_arithmetic_uses_canonical_charge_components_only():
    from decimal import Decimal
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import (
        _receipt_result_total_diff, determine_final_parse_status,
    )
    from app.services.retailer_import_quality import build_import_quality

    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-charges",
        receipt={"dateTime": "2026-01-01T10:00:00", "totalAmount": "9.50", "discountTotal": "1.00",
                 "products": [
                     {"name": "Synthetic", "quantity": 1, "unitPrice": "10.00", "lineTotal": "10.00"},
                     {"name": "Deposit", "lineType": "deposit", "lineTotal": "0.50"},
                     {"name": "Discount", "lineType": "discount", "lineTotal": "-1.00"},
                     {"name": "Payment", "lineType": "payment", "lineTotal": "9.50"},
                 ]})
    def parse():
        return canonical_to_receipt_parse_result(normalize_retailer_receipt(
            source, scan_id="synthetic", document_sha256="a"*64))
    parsed = parse()
    assert _receipt_result_total_diff(parsed) == Decimal("0")
    assert determine_final_parse_status(parsed) == "approved"
    assert build_import_quality(parsed, "ah")["financial_check"] == "canonical_ah_reconciled"
    source.receipt["totalAmount"] = "9.47"
    parsed = parse()
    assert _receipt_result_total_diff(parsed) == Decimal("0.03")
    assert determine_final_parse_status(parsed) == "review_needed"

@pytest.mark.parametrize("quantity,amount,extra,expected", [
    (1, "1.25", {}, "1.25"),
    (2, "3.60", {}, "1.80"),
    (4, "0.05", {}, "0.0125"),
    (1, "0.00", {}, "0.00"),
    (3, "1.00", {}, None),
    (None, "2.00", {}, None),
    (0, "2.00", {}, None),
    ("0.4", "2.00", {}, None),
    (1, "-2.00", {}, None),
    (1, None, {}, None),
    (1, "2.00", {"weight": {"amount": "0.4", "unit": "kg"}}, None),
    (1, "2.00", {"unit": "kg"}, None),
    (2, "3.00", {"discountAmount": "1.00"}, None),
    (2, "3.00", {"grossAmount": "4.00"}, None),
    (2, "3.00", {"unitPrice": "2.00"}, "2.00"),
    (2, "3.00", {"unitPrice": "unknown"}, None),
])
def test_ah_missing_count_price_is_derived_only_from_proven_facts(quantity, amount, extra, expected):
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from decimal import Decimal
    from copy import deepcopy

    product = {"name": "Synthetic item", "quantity": quantity, "lineTotal": amount, **extra}
    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-price",
        receipt={"totalAmount": "3.00", "products": [product]})
    before = deepcopy(source.receipt)
    canonical = normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    line = canonical.receipt.lines[0]
    assert line.unit_price == (Decimal(expected) if expected is not None else None)
    if expected is not None and "unitPrice" not in extra:
        assert line.confidence.unit_price is None
    assert source.receipt == before


def test_ah_included_package_levy_is_not_a_second_charge():
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status
    from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
    from decimal import Decimal
    from copy import deepcopy

    # Synthetic amounts: three included levies, one additional fee, a discount,
    # and a separate stamp charge. Do not retain any private receipt fixture.
    included = {"name": "INCL.HEF.SUP", "amount": "0.01", "currency": "EUR"}
    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-levy",
        receipt={"totalAmount": "14.30", "discountTotal": "1.00",
                 "subtotalProducts": {"amount": {"amount": "14.00"}},
                 "products": [
                     {"name": "Synthetic A", "quantity": 1, "lineTotal": "4.00", "packageTax": included},
                     {"name": "Synthetic B", "quantity": 2, "lineTotal": "6.00", "packageTax": included},
                     {"name": "Synthetic C", "quantity": 1, "lineTotal": "3.00", "packageTax": included},
                     {"name": "Synthetic D", "quantity": 1, "lineTotal": "1.00",
                      "packageTax": {"name": "Separate levy", "amount": "0.30"}},
                 ],
                 "discounts": [{"amount": {"amount": "-1.00"}}],
                 "stamps": {"quantity": 10, "amount": {"amount": "1.00"}}})
    before = deepcopy(source.receipt)
    canonical = normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    assert source.receipt == before
    assert [line.line_type for line in canonical.receipt.lines] == ["product"]*4 + ["fee", "loyalty"]
    assert canonical.receipt.lines[4].line_total == Decimal("0.30")
    assert canonical.receipt.lines[5].line_total == Decimal("1.00")
    assert canonical.receipt.lines[1].unit_price == Decimal("3.00")
    assert not canonical.quality.requires_review
    parsed = canonical_to_receipt_parse_result(canonical)
    assert determine_final_parse_status(parsed) == "approved"
    assert [derive_receipt_line_semantics(line)["inventory_eligible"] for line in parsed.lines] == [True]*4 + [False, False]
    # A different explicit charge with the same amount is still additive;
    # neither unknown labels nor a coincidentally closing total prove inclusion.
    source.receipt["products"][0]["packageTax"] = {"name": "Separate levy", "amount": "0.03"}
    canonical = normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    assert canonical.quality.requires_review
    assert [line.line_total for line in canonical.receipt.lines if line.line_type == "fee"] == [Decimal("0.03"), Decimal("0.30")]
    # Bad included metadata is still reviewable, not silently trusted.
    source.receipt["products"][0]["packageTax"] = {"name": "INCL.HEF.SUP", "amount": "unknown"}
    assert normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64).quality.requires_review

@pytest.mark.parametrize("subtotal, total, deposit, discount, explicit_deposit, refund, expected", [
    ("12.30", "11.30", "0.30", "2.00", None, None, "approved"),
    ("12.30", "13.30", "0.30", "0.00", None, None, "approved"),
    ("12.00", "11.30", "0.30", "2.00", None, None, "approved"),
    ("12.30", "11.30", "0.30", "2.00", "0.30", None, "approved"),
    ("12.60", "11.30", "0.30", "2.00", None, None, "review_needed"),
    ("12.30", "11.00", "0.30", "2.00", None, None, "review_needed"),
    ("12.30", "11.30", None, "2.00", "0.30", None, "review_needed"),
    ("12.30", "11.30", "0.60", "2.00", "0.30", None, "review_needed"),
    ("12.30", "11.30", "0.30", "2.00", None, "5.00", "review_needed"),
])
def test_ah_structured_gross_subtotal_with_product_deposit(
    subtotal, total, deposit, discount, explicit_deposit, refund, expected
):
    from decimal import Decimal
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status

    product = {"name": "Synthetic product", "quantity": 2, "unitPrice": "6.00", "lineTotal": "12.00"}
    if deposit is not None:
        product["deposit"] = {"amount": deposit}
    products = [product]
    if explicit_deposit is not None:
        products.append({"name": "Statiegeld", "lineType": "deposit", "lineTotal": explicit_deposit})
    payload = {
        "totalAmount": total, "total": {"amount": total},
        "subtotalProducts": {"amount": {"amount": subtotal}},
        "discountTotal": discount, "discounts": [{"amount": {"amount": discount}}],
        "products": products, "stamps": {"amount": {"amount": "1.00"}},
    }
    if refund is not None:
        payload["returnPayment"] = {"amount": {"amount": refund}}
    source = RetailerReceiptEnvelope(provider="ah", external_receipt_id="synthetic-deposit-subtotal", receipt=payload)
    from copy import deepcopy
    original = deepcopy(source.receipt)
    canonical = normalize_retailer_receipt(source, scan_id="synthetic", document_sha256="a"*64)
    assert source.receipt == original
    assert canonical.quality.requires_review == (expected == "review_needed")
    parsed = canonical_to_receipt_parse_result(canonical)
    assert determine_final_parse_status(parsed) == expected
    assert [line.line_type for line in canonical.receipt.lines].count("product") == 1
    assert sum(line.line_total for line in canonical.receipt.lines if line.line_type == "product") == Decimal("12.00")
    assert [line.line_type for line in canonical.receipt.lines].count("deposit") == 1
    assert canonical.receipt.totals.grand_total == Decimal(total)

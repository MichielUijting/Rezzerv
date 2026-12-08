"""
Albert Heijn digital receipt account connector.

This module deliberately contains no persistent credential storage. Runtime
sessions are supplied by the caller and never written to Git, logs or fixtures.
The upstream AH API is undocumented and may change without notice.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from app.integrations.retailer_receipts import RetailerReceiptEnvelope

AH_API_BASE_URL = "https://api.ah.nl"
AH_LOGIN_BASE_URL = "https://login.ah.nl"
AH_CLIENT_ID = "appie-ios"
AH_REDIRECT_URI = "appie://login-exit"
AH_USER_AGENT = "Appie/9.28 (iPhone17,3; iPhone; CPU OS 26_1 like Mac OS X)"
AH_CLIENT_VERSION = "9.28"
AH_APPLICATION = "AHWEBSHOP"

_RECEIPTS_QUERY = """query FetchPosReceipts($offset: Int!, $limit: Int!) {
  posReceiptsPage(pagination: {offset: $offset, limit: $limit}) {
    posReceipts { id dateTime totalAmount { amount } }
  }
}"""

_RECEIPT_DETAILS_QUERY = """query FetchReceipt($id: String!) {
  posReceiptDetails(id: $id) {
    id
    memberId
    products {
      id
      quantity
      name
      price { amount }
      amount { amount }
      deposit { amount }
      packageTax { name amount currency }
      weight { amount unit }
    }
    discounts { type name amount { amount } }
    discountTotal { amount }
    discountPersonal { amount { amount } }
    subtotalProducts { quantity amount { amount } }
    subtotalDiscount { amount }
    total { amount }
    stamps { quantity amount { amount } }
    returnPayment { method amount { amount } }
    change { amount }
    giftCards { activations { price { amount } status } }
    payments { method amount { amount } }
  }
}"""


_RECEIPT_BASIC_DETAILS_QUERY = """query FetchReceiptBasic($id: String!) {
  posReceiptDetails(id: $id) {
    id
    memberId
    products { id quantity name price { amount } amount { amount } }
    discounts { type name amount { amount } }
    payments { method amount { amount } }
  }
}"""


_RECEIPT_PDF_QUERY = """query FetchReceiptPdf($id: String!) {
  posReceiptPdf(id: $id) { url }
}"""
_MAX_RECEIPT_PDF_BYTES = 8 * 1024 * 1024


def _allowed_pdf_download_url(value: Any) -> httpx.URL | None:
    if not isinstance(value, str) or len(value) > 8192:
        return None
    try:
        url = httpx.URL(value)
        host = url.host.lower()
        # Only the retailer's HTTPS domain is admitted. No guessed cloud
        # storage host, IP literal, alternate port, credentials or redirect.
        if (url.scheme != "https" or not (host == "ah.nl" or host.endswith(".ah.nl"))
                or url.port not in (None, 443) or url.username or url.password or url.fragment):
            return None
        return url
    except (httpx.InvalidURL, ValueError):
        return None


@dataclass(frozen=True)
class AHAccountSession:
    access_token: str
    refresh_token: str
    expires_at: datetime | None = None
    member_id: str | None = None

    def is_expired(self, *, skew_seconds: int = 60) -> bool:
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) >= self.expires_at - timedelta(seconds=skew_seconds)


@dataclass(frozen=True)
class AHReceiptSummary:
    receipt_id: str
    date_time: str | None
    total_amount: float | None


def build_ah_login_url() -> str:
    return f"{AH_LOGIN_BASE_URL}/login?" + urlencode(
        {
            "client_id": AH_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": AH_REDIRECT_URI,
        }
    )


def extract_ah_authorization_code(value: str) -> str:
    candidate = str(value or "").strip()
    if not candidate:
        raise ValueError("AH autorisatiecode ontbreekt")
    if "://" not in candidate:
        return candidate
    parsed = urlparse(candidate)
    values = parse_qs(parsed.query).get("code") or []
    code = values[0].strip() if values else ""
    if not code:
        raise ValueError("AH redirect bevat geen autorisatiecode")
    return code


class AHReceiptClient:
    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        base_url: str = AH_API_BASE_URL,
    ) -> None:
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=20.0)
        self._base_url = base_url.rstrip("/")

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self, access_token: str | None = None) -> dict[str, str]:
        headers = {
            "User-Agent": AH_USER_AGENT,
            "x-client-name": AH_CLIENT_ID,
            "x-client-version": AH_CLIENT_VERSION,
            "x-application": AH_APPLICATION,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        access_token: str | None = None,
    ) -> dict[str, Any]:
        response = self._client.post(
            f"{self._base_url}{path}",
            json=payload,
            headers=self._headers(access_token),
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("AH API gaf geen geldig object terug")
        return data

    def _download_receipt_pdf(self, value: Any) -> str | None:
        document, _ = self._download_receipt_pdf_observation(value)
        return document

    def _download_receipt_pdf_observation(self, value: Any) -> tuple[str | None, str]:
        url = _allowed_pdf_download_url(value)
        if url is None:
            return None, "url_rejected"
        # The provider returns a document URL, not a base64 scalar. Build the
        # request without inherited cookies or bearer credentials; do not
        # follow redirects or persist the URL. Bound the decoded response.
        request = httpx.Request("GET", url, headers={"Accept": "application/pdf"})
        response = self._client.send(request, stream=True, auth=None, follow_redirects=False)
        try:
            if response.status_code != 200:
                return None, "download_http_rejected"
            if response.headers.get("content-type", "").split(";")[0].strip().lower() not in {
                "application/pdf", "application/octet-stream",
            }:
                return None, "download_media_rejected"
            chunks = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                if len(chunks) + len(chunk) > _MAX_RECEIPT_PDF_BYTES:
                    return None, "download_size_rejected"
                chunks.extend(chunk)
            pdf = bytes(chunks)
            if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
                return None, "download_content_rejected"
            return "data:application/pdf;base64," + base64.b64encode(pdf).decode("ascii"), "retrieved"
        finally:
            response.close()

    @staticmethod
    def _session_from_token_payload(payload: dict[str, Any]) -> AHAccountSession:
        access_token = str(payload.get("access_token") or "").strip()
        refresh_token = str(payload.get("refresh_token") or "").strip()
        if not access_token or not refresh_token:
            raise ValueError("AH tokenantwoord bevat geen bruikbare tokens")
        expires_in = payload.get("expires_in")
        expires_at = None
        try:
            if expires_in is not None:
                expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        except (TypeError, ValueError):
            expires_at = None
        return AHAccountSession(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            member_id=str(payload.get("member_id") or payload.get("memberId") or "").strip() or None,
        )

    def exchange_code(self, code_or_redirect: str) -> AHAccountSession:
        code = extract_ah_authorization_code(code_or_redirect)
        payload = self._post_json(
            "/mobile-auth/v1/auth/token",
            {"clientId": AH_CLIENT_ID, "code": code},
        )
        return self._session_from_token_payload(payload)

    def refresh_session(self, session: AHAccountSession) -> AHAccountSession:
        payload = self._post_json(
            "/mobile-auth/v1/auth/token/refresh",
            {"clientId": AH_CLIENT_ID, "refreshToken": session.refresh_token},
        )
        refreshed = self._session_from_token_payload(payload)
        if refreshed.member_id is None and session.member_id is not None:
            refreshed = replace(refreshed, member_id=session.member_id)
        return refreshed

    def ensure_fresh_session(self, session: AHAccountSession) -> AHAccountSession:
        return self.refresh_session(session) if session.is_expired() else session

    def _graphql(
        self,
        session: AHAccountSession,
        query: str,
        variables: dict[str, Any],
    ) -> tuple[AHAccountSession, dict[str, Any]]:
        active = self.ensure_fresh_session(session)
        payload = self._post_json(
            "/graphql",
            {"query": query, "variables": variables},
            access_token=active.access_token,
        )
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0] if isinstance(errors[0], dict) else {}
            message = first.get("message") if isinstance(first, dict) else None
            raise ValueError(f"AH GraphQL-fout: {message or 'onbekende fout'}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ValueError("AH GraphQL-antwoord bevat geen data")
        return active, data

    def list_receipts(
        self,
        session: AHAccountSession,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[AHAccountSession, list[AHReceiptSummary]]:
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("Ongeldige AH-bonnenpagina")
        active, data = self._graphql(
            session,
            _RECEIPTS_QUERY,
            {"offset": offset, "limit": max(1, min(int(limit), 100))},
        )
        page = data.get("posReceiptsPage") or {}
        rows = page.get("posReceipts") if isinstance(page, dict) else []
        result: list[AHReceiptSummary] = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            receipt_id = str(row.get("id") or "").strip()
            if not receipt_id:
                continue
            total = row.get("totalAmount") or {}
            amount = total.get("amount") if isinstance(total, dict) else None
            result.append(
                AHReceiptSummary(
                    receipt_id=receipt_id,
                    date_time=str(row.get("dateTime") or "").strip() or None,
                    total_amount=float(amount) if amount is not None else None,
                )
            )
        return active, result

    def get_original_receipt_pdf(self, session: AHAccountSession, receipt_id: str) -> str | None:
        """Retrieve optional evidence without rotating the caller's session."""
        document, _ = self.get_original_receipt_pdf_observation(session, receipt_id)
        return document

    def get_original_receipt_pdf_observation(self, session: AHAccountSession, receipt_id: str) -> tuple[str | None, str]:
        """Return document and fixed diagnostic code, never URL or error text."""
        try:
            response = self._post_json(
                "/graphql", {"query": _RECEIPT_PDF_QUERY, "variables": {"id": receipt_id}},
                access_token=session.access_token,
            )
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return None, "query_failed"
        if response.get("errors"):
            return None, "query_graphql_rejected"
        data = response.get("data")
        if not isinstance(data, dict) or "posReceiptPdf" not in data:
            return None, "query_shape_unverified"
        document = data["posReceiptPdf"]
        if document is None:
            return None, "document_unavailable"
        if not isinstance(document, dict):
            return None, "query_shape_unverified"
        if not document.get("url"):
            return None, "document_url_missing"
        try:
            return self._download_receipt_pdf_observation(document["url"])
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return None, "download_failed"

    def get_receipt_envelope(
        self,
        session: AHAccountSession,
        summary: AHReceiptSummary,
    ) -> tuple[AHAccountSession, RetailerReceiptEnvelope]:
        active, data = self._graphql(
            session,
            _RECEIPT_DETAILS_QUERY,
            {"id": summary.receipt_id},
        )
        details = data.get("posReceiptDetails")
        if not isinstance(details, dict) or not details.get("id"):
            raise ValueError(f"AH kassabon {summary.receipt_id} bevat geen details")
        if str(details["id"]) != summary.receipt_id:
            raise ValueError("AH bonidentiteit wijkt af van de aangevraagde bon")

        # A nonempty authenticated member identifier must agree when both
        # sides supply it. Do not retry under a different account.
        if active.member_id and details.get("memberId") and str(details["memberId"]) != active.member_id:
            raise ValueError("AH bon hoort niet bij de actieve winkelidentiteit")

        probe_status = None
        if not isinstance(details.get("products"), list) or not details["products"]:
            # One bounded read-only comparison with the original field set.
            # A reduced query is diagnostic only: missing financial fields
            # cannot establish that its product rows are a complete receipt.
            probe_status = "unavailable"
            try:
                probe = self._post_json("/graphql", {
                    "query": _RECEIPT_BASIC_DETAILS_QUERY,
                    "variables": {"id": summary.receipt_id},
                }, access_token=active.access_token)
                candidate = (probe.get("data") or {}).get("posReceiptDetails")
                if not probe.get("errors") and isinstance(candidate, dict):
                    if str(candidate.get("id") or "") != summary.receipt_id:
                        probe_status = "identity_conflict"
                    elif active.member_id and candidate.get("memberId") and str(candidate["memberId"]) != active.member_id:
                        probe_status = "identity_conflict"
                    elif isinstance(candidate.get("products"), list) and any(isinstance(row, dict) for row in candidate["products"]):
                        probe_status = "basic_query_has_products"
                    else:
                        probe_status = "basic_query_no_products"
            except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                pass

        products: list[dict[str, Any]] = []
        for row in details.get("products") if isinstance(details.get("products"), list) else []:
            if not isinstance(row, dict):
                continue
            unit_price = row.get("price") or {}
            amount = row.get("amount") or {}
            products.append(
                {
                    "name": row.get("name"),
                    "quantity": row.get("quantity"),
                    "unitPrice": unit_price.get("amount") if isinstance(unit_price, dict) else None,
                    "lineTotal": amount.get("amount") if isinstance(amount, dict) else None,
                    "retailerSku": row.get("id"),
                    **{key: row[key] for key in ("deposit", "packageTax", "weight") if key in row},
                }
            )

        discounts = details.get("discounts") or []
        discount_total = 0.0
        for discount in discounts:
            if not isinstance(discount, dict):
                continue
            amount = discount.get("amount") or {}
            value = amount.get("amount") if isinstance(amount, dict) else None
            if value is not None:
                discount_total += abs(float(value))

        # Only for an empty mapped product list: expose a fixed, non-sensitive
        # structural summary for troubleshooting the failed import. Never store
        # raw provider keys, identifiers, product names or values.
        empty_products_diagnostic = None
        if not products:
            raw_products = details.get("products")
            known_alternates = ("items", "lines", "receiptLines", "basketItems", "entries")
            empty_products_diagnostic = {
                "products_type": (
                    "missing" if "products" not in details else
                    "list" if isinstance(raw_products, list) else
                    "null" if raw_products is None else
                    "other"
                ),
                "raw_products_count": len(raw_products) if isinstance(raw_products, list) else 0,
                "mapped_products_count": 0,
                "alternate_fields": [
                    key for key in known_alternates
                    if isinstance(details.get(key), list) and len(details[key]) > 0
                ],
                "discounts_count": len(details.get("discounts")) if isinstance(details.get("discounts"), list) else 0,
                "payments_count": len(details.get("payments")) if isinstance(details.get("payments"), list) else 0,
                "basic_query_status": probe_status or "not_needed",
            }

        source_discount = details.get("discountTotal")
        if isinstance(source_discount, dict) and source_discount.get("amount") is not None:
            discount_total = source_discount["amount"]
        receipt_payload: dict[str, Any] = {
            **{key: details[key] for key in ("stamps", "subtotalProducts", "subtotalDiscount", "discountPersonal", "total", "returnPayment", "change", "giftCards") if key in details},
            "id": str(details.get("id")),
            "dateTime": summary.date_time,
            "totalAmount": summary.total_amount,
            "products": products,
            "discountTotal": discount_total or None,
            "discounts": discounts,
            "payments": details.get("payments") or [],
        }
        if empty_products_diagnostic is not None:
            receipt_payload["_ah_structure_diagnostic"] = empty_products_diagnostic
        # Also investigate the original PDF when article details are absent.
        # Evidence only: no automatic OCR-to-stock fallback or synthetic lines.
        # Never retry with another account or refresh credentials here.
        pdf_url, pdf_observation = self.get_original_receipt_pdf_observation(active, summary.receipt_id)
        # Transport observation only; stripped before storing the source JSON.
        receipt_payload["_ah_pdf_retrieval_observation"] = pdf_observation
        if empty_products_diagnostic is not None:
            empty_products_diagnostic["original_pdf_available"] = pdf_url is not None
        if pdf_url is not None:
            receipt_payload["_sourcePdfDataUrl"] = pdf_url
        return active, RetailerReceiptEnvelope(
            provider="ah",
            external_receipt_id=summary.receipt_id,
            receipt=receipt_payload,
        )

"""Conservative authenticated AH PDF fallback using the existing receipt parser.

Only personal AH history sync may call this function. The original PDF is
separate durable evidence; converted parser observations remain review-only and
must never establish automatic stock or invent a retailer product identity.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.integrations.retailer_receipts import RetailerReceiptEnvelope
from app.integrations.receipt_scanners.adapters.rezzerv_legacy import _canonical_line_type_from_legacy
from app.receipt_ingestion.service_parts.text_extraction import _extract_pdf_text
from app.services.receipt_service import parse_receipt_content
from app.services.retailer_receipt_import_service import _decode_source_pdf_data_url

_SUPPORTED_TYPES = frozenset({
    "product", "deposit", "discount", "loyalty", "fee", "tax",
    "payment", "subtotal", "total",
})


def _amount(value: Any) -> Decimal | None:
    if isinstance(value, dict):
        value = value.get("amount")
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def prepare_authenticated_ah_pdf_fallback(envelope: RetailerReceiptEnvelope, summary: Any) -> RetailerReceiptEnvelope:
    """Recover missing AH API rows with the same authenticated PDF.

    The caller already checked member identity and external ID in
    get_receipt_envelope(). Any identity/total/parse uncertainty fails closed.
    """
    if envelope.provider != "ah" or envelope.external_receipt_id != summary.receipt_id:
        raise ValueError("AH-PDF en API-bon hebben een conflicterende identiteit")
    if isinstance(envelope.receipt.get("products"), list) and any(
        isinstance(row, dict) for row in envelope.receipt["products"]
    ):
        raise ValueError("AH-PDF-terugval mag bestaande API-artikelen niet vervangen")
    pdf = _decode_source_pdf_data_url(envelope.receipt.get("_sourcePdfDataUrl"))
    if pdf is None:
        raise ValueError("Originele AH-PDF ontbreekt voor controle")
    if not _extract_pdf_text(pdf).strip():
        raise ValueError("Originele AH-PDF bevat geen verifieerbare tekstlaag")

    parsed = parse_receipt_content(pdf, "originele-ah-bon.pdf", "application/pdf")
    if not parsed.is_receipt or not parsed.lines:
        raise ValueError("Originele AH-PDF bevat geen bruikbare artikelregels")
    if "albert heijn" not in " ".join(str(parsed.store_name or "").casefold().split()):
        raise ValueError("Winkelidentiteit in AH-PDF wijkt af")
    if (parsed.parser_diagnostics or {}).get("blocking_error"):
        raise ValueError("Originele AH-PDF bevat onzekere parserregels")

    expected_date = _date(summary.date_time)
    pdf_date = _date(parsed.purchase_at)
    api_date = _date(envelope.receipt.get("dateTime"))
    if not expected_date or not pdf_date or pdf_date != expected_date or (api_date and api_date != expected_date):
        raise ValueError("Aankoopdatum van AH-PDF en API komt niet overeen")

    expected_total = _amount(summary.total_amount)
    pdf_total = _amount(parsed.total_amount)
    api_total = _amount(envelope.receipt.get("totalAmount"))
    detail_total = _amount(envelope.receipt.get("total"))
    if (expected_total is None or pdf_total is None or api_total is None
            or any(abs(amount - expected_total) > Decimal("0.01")
                   for amount in (pdf_total, api_total, detail_total) if amount is not None)):
        raise ValueError("Bontotaal van AH-PDF en API komt niet overeen")

    lines = []
    physical_lines = 0
    if len(parsed.lines) > 2000:
        raise ValueError("AH-PDF heeft te veel regels voor gecontroleerde verwerking")
    for item in parsed.lines:
        if not isinstance(item, dict):
            raise ValueError("AH-PDF bevat niet-geclassificeerde regels")
        line_type = _canonical_line_type_from_legacy(item)
        if line_type not in _SUPPORTED_TYPES:
            raise ValueError("AH-PDF bevat financiële of artikelregels zonder betrouwbare typering")
        name = str(item.get("normalized_label") or item.get("raw_label") or "").strip()
        raw = str(item.get("raw_label") or name).strip()
        total = _amount(item.get("line_total"))
        quantity = _amount(item.get("quantity"))
        price = _amount(item.get("unit_price"))
        if not name or not raw or total is None:
            raise ValueError("AH-PDF bevat onvolledige regelgegevens")
        if line_type == "product":
            if quantity is None or quantity <= 0 or price is None or price < 0 or total < 0:
                raise ValueError("AH-PDF bevat onvolledige fysieke artikelgegevens")
            physical_lines += 1
        line = {"name": name, "rawText": raw, "lineType": line_type, "lineTotal": str(total)}
        if quantity is not None:
            line["quantity"] = str(quantity)
        if price is not None:
            line["unitPrice"] = str(price)
        if item.get("unit") not in (None, ""):
            line["unit"] = str(item["unit"])
        discount = _amount(item.get("discount_amount"))
        if discount is not None:
            line["discountAmount"] = str(discount)
        # PDF text is NOT an authoritative retailer SKU or GTIN.
        lines.append(line)
    if not physical_lines:
        raise ValueError("Originele AH-PDF heeft geen bewezen fysieke artikelregels")

    receipt = dict(envelope.receipt)
    receipt["_ah_pdf_fallback_source"] = "authenticated_original_pdf_v1"
    receipt["_ah_pdf_fallback_lines"] = lines
    return RetailerReceiptEnvelope(
        provider="ah", external_receipt_id=envelope.external_receipt_id,
        receipt=receipt,
    )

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
from app.receipt_ingestion.profiles.ah.totals import AMOUNT_RE, extract_ah_total_amount
from app.receipt_ingestion.profiles.ah.savings import explicit_stamp_settlement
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


class AHPdfVerificationFailure(ValueError):
    """Fixed verification checkpoint, without receipt text or private values."""

    def __init__(self, evidence_code: str, message: str):
        super().__init__(message)
        self.evidence_code = evidence_code


class AHPdfTotalConflict(ValueError):
    """Fixed diagnostic category; never carry source text or monetary values."""

    def __init__(self, evidence_code: str):
        super().__init__("Bontotaal van AH-PDF en API komt niet overeen")
        self.evidence_code = evidence_code


def _explicit_pdf_total_matches(pdf_text: str, expected: Decimal, store_name: str) -> bool:
    # Reuse the existing AH total authority. Do not choose an alternative
    # candidate merely because it matches the API: every observed candidate
    # must agree and at least one must have an exact (not fuzzy) anchor.
    observed = extract_ah_total_amount(pdf_text.splitlines(), store_name=store_name)
    if not observed.explicit_total_found or not observed.candidates:
        return False
    exact_anchor = False
    for candidate in observed.candidates:
        amount = _amount(candidate.get("amount"))
        if amount is None or abs(amount - expected) > Decimal("0.01"):
            return False
        label = " ".join(AMOUNT_RE.sub("", candidate["raw_line"]).strip(" .:-\t|").upper().split())
        if label == candidate["anchor"]:
            exact_anchor = True
    # Ambiguous multi-amount total lines cannot be used to recover a total.
    for rejected in observed.rejected:
        if rejected.get("reason") == "multiple_amounts":
            raw = str(rejected.get("raw_line") or "").upper()
            if "TOTAAL" in raw or "TE BETALEN" in raw:
                return False
    return exact_anchor


def _zero_purchase_stamp_payment_lines(payload: dict, pdf_text: str, *,
                                       expected_total, api_total, detail_total) -> list[dict] | None:
    """Existing PDF authority, narrowly extended to an exclusive redemption.

    Preserve the original API payload. A missing refund observation is not
    manufactured; an explicitly conflicting refund or charge blocks recovery.
    As for other PDF fallback receipts, the canonical import remains review-only.
    """
    if (expected_total != 0 or api_total != 0
            or (payload.get("total") is not None and detail_total != 0)
            or payload.get("products") != []):
        return None
    diagnostic = payload.get("_ah_structure_diagnostic")
    if isinstance(diagnostic, dict) and diagnostic.get("basic_query_status") not in (None, "basic_query_no_products"):
        return None
    # Do not let the normalizer create an extra purchased-stamp or other
    # charge from a contradictory structured observation.
    for key in ("stamps", "subtotalProducts", "subtotalDiscount", "discountPersonal", "discountTotal"):
        value = payload.get(key)
        if value is None:
            continue
        if isinstance(value, dict):
            if value.get("quantity") is not None and _amount(value["quantity"]) != 0:
                return None
            if value.get("amount") is not None and _amount(value["amount"]) != 0:
                return None
        elif _amount(value) != 0:
            return None
    discounts = payload.get("discounts")
    if discounts is not None and (not isinstance(discounts, list) or any(
        not isinstance(row, dict) or _amount(row.get("amount")) != 0 for row in discounts
    )):
        return None
    gift_cards = payload.get("giftCards")
    if gift_cards and (not isinstance(gift_cards, dict) or gift_cards.get("activations")):
        return None
    refund = payload.get("returnPayment")
    amount = None
    if refund is not None:
        if not isinstance(refund, dict):
            return None
        amount = _amount(refund.get("amount"))
        if amount is None or amount <= 0:
            return None
    redeemed = explicit_stamp_settlement(pdf_text, total=Decimal(0), refund=amount)
    if redeemed is None:
        return None
    change = payload.get("change")
    if change is not None and _amount(change) not in (Decimal(0), redeemed):
        return None
    # Same non-additive payment labels as the existing stamp-settlement
    # normalizer. No fabricated quantity, unit price, SKU, or stamp purchase.
    return [
        {"name": "Retourbetaling", "rawText": "Retourbetaling", "lineType": "payment", "lineTotal": str(redeemed)},
        {"name": "Koopzegels verzilverd", "rawText": "Koopzegels verzilverd", "lineType": "payment", "lineTotal": str(redeemed)},
    ]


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
    pdf_text = _extract_pdf_text(pdf)
    if not pdf_text.strip():
        raise AHPdfVerificationFailure("ah_pdf_fallback_text_layer_missing", "Originele AH-PDF bevat geen verifieerbare tekstlaag")

    parsed = parse_receipt_content(pdf, "originele-ah-bon.pdf", "application/pdf")
    if not parsed.is_receipt or not parsed.lines:
        raise AHPdfVerificationFailure("ah_pdf_fallback_no_usable_lines", "Originele AH-PDF bevat geen bruikbare artikelregels")
    if "albert heijn" not in " ".join(str(parsed.store_name or "").casefold().split()):
        raise ValueError("Winkelidentiteit in AH-PDF wijkt af")
    if (parsed.parser_diagnostics or {}).get("blocking_error"):
        raise AHPdfVerificationFailure("ah_pdf_fallback_parser_blocking", "Originele AH-PDF bevat onzekere parserregels")

    expected_date = _date(summary.date_time)
    pdf_date = _date(parsed.purchase_at)
    api_date = _date(envelope.receipt.get("dateTime"))
    if not expected_date or not pdf_date or pdf_date != expected_date or (api_date and api_date != expected_date):
        raise ValueError("Aankoopdatum van AH-PDF en API komt niet overeen")

    expected_total = _amount(summary.total_amount)
    pdf_total = _amount(parsed.total_amount)
    api_total = _amount(envelope.receipt.get("totalAmount"))
    detail_total = _amount(envelope.receipt.get("total"))
    if expected_total is None or api_total is None:
        raise AHPdfTotalConflict("ah_pdf_api_total_missing")
    if (abs(api_total - expected_total) > Decimal("0.01")
            or (detail_total is not None and abs(detail_total - expected_total) > Decimal("0.01"))
            or (envelope.receipt.get("total") is not None and detail_total is None)):
        raise AHPdfTotalConflict("ah_pdf_api_totals_conflict")
    if pdf_total is None or abs(pdf_total - expected_total) > Decimal("0.01"):
        # A parsed header can be wrong even when the original document has
        # one unambiguous explicit total. Recovery is review-only and uses
        # both independent AH header observations, never a line-sum guess.
        if detail_total is None:
            raise AHPdfTotalConflict("ah_pdf_detail_total_missing")
        if not _explicit_pdf_total_matches(pdf_text, expected_total, parsed.store_name):
            raise AHPdfTotalConflict("ah_pdf_original_total_unproven")

    lines = []
    physical_lines = 0
    if len(parsed.lines) > 2000:
        raise AHPdfVerificationFailure("ah_pdf_fallback_line_limit", "AH-PDF heeft te veel regels voor gecontroleerde verwerking")
    for item in parsed.lines:
        if not isinstance(item, dict):
            raise AHPdfVerificationFailure("ah_pdf_fallback_unclassified_line", "AH-PDF bevat niet-geclassificeerde regels")
        line_type = _canonical_line_type_from_legacy(item)
        if line_type not in _SUPPORTED_TYPES:
            raise AHPdfVerificationFailure("ah_pdf_fallback_unsupported_line_type", "AH-PDF bevat financiële of artikelregels zonder betrouwbare typering")
        name = str(item.get("normalized_label") or item.get("raw_label") or "").strip()
        raw = str(item.get("raw_label") or name).strip()
        total = _amount(item.get("line_total"))
        quantity = _amount(item.get("quantity"))
        price = _amount(item.get("unit_price"))
        if not name or not raw or total is None:
            raise AHPdfVerificationFailure("ah_pdf_fallback_incomplete_line", "AH-PDF bevat onvolledige regelgegevens")
        if line_type == "product":
            if quantity is None or quantity <= 0 or price is None or price < 0 or total < 0:
                raise AHPdfVerificationFailure("ah_pdf_fallback_invalid_physical_values", "AH-PDF bevat onvolledige fysieke artikelgegevens")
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
        settlement_lines = _zero_purchase_stamp_payment_lines(
            envelope.receipt, pdf_text, expected_total=expected_total, api_total=api_total,
            detail_total=detail_total,
        )
        if settlement_lines is None:
            raise AHPdfVerificationFailure("ah_pdf_fallback_no_physical_lines", "Originele AH-PDF heeft geen bewezen fysieke artikelregels")
        lines = settlement_lines

    receipt = dict(envelope.receipt)
    receipt["_ah_pdf_fallback_source"] = "authenticated_original_pdf_v1"
    receipt["_ah_pdf_fallback_lines"] = lines
    return RetailerReceiptEnvelope(
        provider="ah", external_receipt_id=envelope.external_receipt_id,
        receipt=receipt,
    )

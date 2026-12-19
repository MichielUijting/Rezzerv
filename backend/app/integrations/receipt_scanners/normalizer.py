from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from app.integrations.retailer_receipts.contracts import JUMBO_SIGNED_MODEL_VERSION
from app.receipt_ingestion.parser_diagnostics import summarize_lines_parser_diagnostics
from app.receipt_ingestion.service_parts.receipt_result_helpers import ReceiptParseResult

from .errors import ContractValidationError
from .schemas.canonical_receipt_v1 import CanonicalReceiptV1


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _to_legacy_line_number(value: Any) -> float | None:
    """Restore the pre-scanner ReceiptParseResult numeric boundary."""
    if value is None or value == "":
        return None
    return float(Decimal(str(value)))


def _purchase_at_from_canonical(value: CanonicalReceiptV1) -> str | None:
    if value.receipt is None:
        return None
    transaction = value.receipt.transaction
    if transaction.purchase_date is None:
        return None
    if transaction.purchase_time is None:
        return transaction.purchase_date.isoformat()
    return datetime.combine(transaction.purchase_date, transaction.purchase_time).isoformat()


def canonical_to_receipt_parse_result(value: CanonicalReceiptV1) -> ReceiptParseResult:
    """Translate scanner observations without reinterpreting receipt text.

    Canonical ``line_type`` and scanner quality are preserved as structured
    facts. Downstream business routing must consume these facts instead of
    reclassifying raw/description text or reconstructing scanner confidence.
    """
    if value.status == "failed":
        confidence = getattr(value, "_legacy_confidence_score", None)
        return ReceiptParseResult(
            is_receipt=False,
            parse_status=getattr(value, "_legacy_parse_status", None) or "failed",
            confidence_score=confidence,
            store_name=None,
            purchase_at=None,
            total_amount=None,
            discount_total=None,
            currency="EUR",
            lines=[],
            parser_diagnostics=getattr(value, "_legacy_parser_diagnostics", None) or summarize_lines_parser_diagnostics([]),
        )
    if value.status != "completed" or value.receipt is None:
        raise ContractValidationError(f"Cannot normalize scanner status {value.status!r} into persisted receipt data")

    receipt = value.receipt
    lines: list[dict[str, Any]] = []
    for line in receipt.lines:
        line_confidence = None
        if line.confidence is not None:
            line_confidence = line.confidence.line_total if line.confidence.line_total is not None else line.confidence.description
        barcode = None
        retailer_sku = None
        if line.identifiers is not None:
            barcode = line.identifiers.gtin or line.identifiers.barcode
            retailer_sku = line.identifiers.retailer_sku
        legacy_line = {
            "line_type": line.line_type,
            "raw_label": line.raw_text,
            "normalized_label": line.description or line.raw_text,
            "quantity": _to_legacy_line_number(line.quantity),
            "unit": line.unit,
            "unit_price": _to_legacy_line_number(line.unit_price),
            "line_total": _to_legacy_line_number(line.line_total),
            "discount_amount": _to_legacy_line_number(line.discount_amount),
            "barcode": barcode,
            "confidence_score": line_confidence,
        }
        if retailer_sku not in (None, ""):
            legacy_line["retailer_sku"] = retailer_sku
        lines.append(legacy_line)

    parser_diagnostics = getattr(value, "_legacy_parser_diagnostics", None)
    if value.provider is not None and value.provider.code == "retailer-ah":
        parser_diagnostics = dict(parser_diagnostics or summarize_lines_parser_diagnostics(lines))
        parser_diagnostics["ah_financial_source"] = True
        from app.receipt_ingestion.receipt_line_semantics import AH_TOTAL_COMPONENT_LINE_TYPES
        charges = sum((line.line_total or Decimal(0) for line in receipt.lines
                       if line.line_type in AH_TOTAL_COMPONENT_LINE_TYPES), Decimal(0))
        item_discounts = [line.discount_amount for line in receipt.lines
                          if line.discount_amount not in (None, Decimal(0))]
        # The canonical source owns the signed remainder. Recognize it only
        # when this representation actually closes, not on sign alone.
        parser_diagnostics["ah_item_discounts_allocated"] = bool(
            item_discounts and all(d < 0 for d in item_discounts)
            and charges + sum(item_discounts, Decimal(0))
                - abs(receipt.totals.discount_total or Decimal(0)) == receipt.totals.grand_total
            and not any(line.line_type == "discount" for line in receipt.lines))
        parser_diagnostics["ah_pdf_fallback_review"] = any(
            isinstance(item, dict) and item.get("code") == "AH_PDF_FALLBACK_REVIEW_REQUIRED"
            for item in receipt.warnings
        )
        # Preserve source quality at the legacy boundary; no financial acceptance
        # based on a contradictory canonical warning.
        parser_diagnostics["ah_financial_review"] = bool(value.quality is None or value.quality.requires_review)
        allowed = {"AH_PRODUCT_FIELDS_MISSING", "MISSING_LINE_TOTAL", "UNRESOLVED_WEIGHT_DETAIL",
                   "AH_RETURN_PAYMENT_REVIEW_REQUIRED", "AH_TOTAL_SOURCE_CONFLICT",
                   "AH_TOTAL_RECONCILIATION_REQUIRED",
                   "AH_PDF_FALLBACK_REVIEW_REQUIRED", "AH_ZERO_CODE_PRODUCT_UNVERIFIED"}
        parser_diagnostics["ah_review_reasons"] = sorted({
            item.get("code") if isinstance(item.get("code"), str) and item["code"] in allowed
            else "OTHER_REVIEW"
            for item in receipt.warnings if isinstance(item, dict)
        })
    if value.provider is not None and value.provider.code == "retailer-lidl":
        parser_diagnostics = dict(parser_diagnostics or summarize_lines_parser_diagnostics(lines))
        parser_diagnostics["lidl_net_amounts_source"] = True
        parser_diagnostics["lidl_financial_review"] = bool(value.quality is None or value.quality.requires_review)
    if value.provider is not None and value.provider.code == "retailer-jumbo":
        unresolved = sum(line.line_type == "unknown" for line in receipt.lines)
        if value.provider.model_version == JUMBO_SIGNED_MODEL_VERSION or unresolved:
            parser_diagnostics = dict(parser_diagnostics or summarize_lines_parser_diagnostics(lines))
            if value.provider.model_version == JUMBO_SIGNED_MODEL_VERSION:
                parser_diagnostics["jumbo_signed_amounts_source"] = True
                parser_diagnostics["jumbo_financial_review"] = bool(value.quality is None or value.quality.requires_review)
            if unresolved:
                parser_diagnostics["jumbo_unresolved_negative_lines"] = unresolved
    canonical_parse_status = "review_needed"
    if value.quality is not None and value.quality.requires_review is False:
        canonical_parse_status = "approved"

    return ReceiptParseResult(
        is_receipt=True,
        parse_status=canonical_parse_status,
        confidence_score=value.quality.overall_confidence if value.quality else None,
        store_name=receipt.store.name,
        store_branch=receipt.store.branch_name,
        purchase_at=_purchase_at_from_canonical(value),
        total_amount=_to_decimal(receipt.totals.grand_total),
        # Persist the legacy signed discount convention for AH as well; the
        # receipt status authority and review recomputation consume this value.
        discount_total=(-abs(_to_decimal(receipt.totals.discount_total))
                        if value.provider is not None and value.provider.code == "retailer-ah"
                        and receipt.totals.discount_total is not None
                        else _to_decimal(receipt.totals.discount_total)),
        currency=receipt.transaction.currency or "EUR",
        lines=lines,
        parser_diagnostics=parser_diagnostics or summarize_lines_parser_diagnostics(lines),
    )

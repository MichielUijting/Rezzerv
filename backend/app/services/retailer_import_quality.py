"""Allowlisted original-import observations, not a second receipt authority."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import json

from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.receipt_ingestion.service_parts.receipt_result_helpers import (
    _receipt_result_line_sum, _receipt_result_total_diff, determine_final_parse_status,
)

PROVIDERS = frozenset({"ah", "jumbo", "lidl"})
AH_REASONS = frozenset({
    "AH_PRODUCT_FIELDS_MISSING", "MISSING_LINE_TOTAL", "UNRESOLVED_WEIGHT_DETAIL",
    "AH_RETURN_PAYMENT_REVIEW_REQUIRED", "AH_TOTAL_SOURCE_CONFLICT",
    "AH_TOTAL_RECONCILIATION_REQUIRED", "AH_PDF_FALLBACK_REVIEW_REQUIRED", "OTHER_REVIEW",
})


def build_import_quality(parsed, provider):
    if provider not in PROVIDERS:
        raise ValueError("unsupported retailer")
    diagnostics = parsed.parser_diagnostics or {}
    roles = Counter()
    issues = set()
    for line in parsed.lines or []:
        semantics = derive_receipt_line_semantics(line)
        role = semantics["line_role"]
        roles[role if role in {"product","financial","loyalty","metadata","unknown"} else "unknown"] += 1
        if role == "unknown":
            issues.add("untyped_line")
        if role in {"product","financial","loyalty"} and line.get("line_total") is None:
            issues.add("line_amount_missing")
        if role == "product" and any(line.get(k) is None for k in ("quantity","unit_price")):
            issues.add("physical_fields_missing")
    if not roles["product"]:
        issues.add("no_product_lines")
    if parsed.total_amount is None:
        issues.add("receipt_total_missing")
    if not parsed.purchase_at:
        issues.add("purchase_date_missing")
    status = determine_final_parse_status(parsed)
    if status != "approved":
        issues.add("parser_review")
    diff = _receipt_result_total_diff(parsed)
    financial = "not_proven"
    approved_net_source_required = (provider == "lidl" or
        (provider == "jumbo" and diagnostics.get("jumbo_signed_amounts_source") is True))
    if provider == "ah":
        for reason in diagnostics.get("ah_review_reasons", []):
            issues.add(reason if isinstance(reason,str) and reason in AH_REASONS else "OTHER_REVIEW")
        if (diagnostics.get("ah_financial_source") is True
                and diagnostics.get("ah_financial_review") is False
                and status == "approved" and diff is not None
                and not issues.intersection({"line_amount_missing","receipt_total_missing","untyped_line","physical_fields_missing"})):
            # Use the existing AH authority, which distinguishes gross and net
            # conventions and checks alternative observations of discounts.
            financial = "canonical_ah_reconciled"
        else:
            issues.add("financial_reconciliation_not_proven")
    elif (not approved_net_source_required or status == "approved") and diff is not None and diff <= Decimal("0.02") and not issues.intersection(
            {"line_amount_missing","receipt_total_missing","untyped_line"}):
        # Only the existing parser's arithmetic, not independent source proof.
        financial = "conditional_arithmetic_match"
    else:
        issues.add("financial_reconciliation_not_proven")
    return {"schema":1,"provider":provider,"parser_status":status,
            "line_roles":dict(sorted(roles.items())),"financial_check":financial,
            "issues":sorted(issues),"original_document_independently_verified":False}


def encode_import_quality(parsed, provider):
    return json.dumps(build_import_quality(parsed,provider),sort_keys=True,separators=(",",":"))

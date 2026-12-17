"""Read-only AH original PDF comparison. Never repairs or approves a receipt.

PDF parser output is evidence, not independent proof of product identity or
complete financial coverage. Exact label/quantity/value differences are review
candidates, not authorization to change inventory or corrected user data.
"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import sys

from sqlalchemy import text
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.integrations.receipt_scanners.adapters.rezzerv_legacy import _canonical_line_type_from_legacy

from app.integrations.retailer_receipts.source_document_evidence import (
    MAX_SOURCE_DOCUMENT_BYTES as MAX_BYTES, read_bounded as _read_bounded,
    observe_original_pdf,
)
MAX_RECEIPTS = 5000
MAX_LINES = 2000
_SOURCE_REASONS = frozenset({
    "outside_storage", "missing_or_oversized_source", "oversized_source",
    "source_hash_mismatch", "source_not_ah", "invalid_pdf", "pdf_text_unavailable",
})


def _number(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _label(value):
    return " ".join(str(value or "").casefold().split())


def _line_facts(lines, *, include_line_discount=False):
    products = Counter()
    financial = Counter()
    incomplete = False
    for line in lines:
        semantics = derive_receipt_line_semantics(line)
        role = semantics["line_role"]
        label = _label(line.get("normalized_label") or line.get("raw_label"))
        amount = _number(line.get("line_total"))
        if role == "product" and semantics["inventory_eligible"]:
            quantity = _number(line.get("quantity"))
            price = _number(line.get("unit_price"))
            unit = _label(line.get("unit"))
            if unit in {"st", "stuk", "stuks", "pcs", "piece", "pieces"}:
                unit = "stuk"
            if not label or amount is None or quantity is None or price is None:
                incomplete = True
            facts = (label, quantity, unit, price, amount)
            if include_line_discount:
                # For structured source replay the line representation is
                # directly comparable. PDF comparison deliberately keeps its
                # separate header/line-discount reconciliation.
                raw_discount = line.get("discount_amount")
                discount = _number(raw_discount)
                if raw_discount is not None and discount is None:
                    incomplete = True
                facts += (discount,)
            products[facts] += 1
        elif role in {"financial", "loyalty"}:
            if amount is None or not label:
                incomplete = True
            financial[(role, label, amount)] += 1
        elif role not in {"metadata"}:
            incomplete = True
    return products, financial, incomplete


def _difference(left, right):
    def serialize(counter):
        return [{"facts": [str(v) if v is not None else None for v in key],
                 "occurrences": count} for key, count in sorted(counter.items(), key=lambda item: repr(item[0]))]
    return {"pdf_only": serialize(left - right), "stored_only": serialize(right - left)}


def compare_parsed_pdf(parsed, stored_lines, *, stored_total, stored_discount, api_payload=None):
    """Compare visible parser observations, never pronounce full receipt validity."""
    if not parsed.is_receipt or not parsed.lines:
        return {"status": "not_comparable", "reasons": ["pdf_not_recognized"]}
    if len(parsed.lines) > MAX_LINES or len(stored_lines) > MAX_LINES:
        return {"status": "not_comparable", "reasons": ["line_limit"]}
    if "albert heijn" not in _label(parsed.store_name):
        return {"status": "not_comparable", "reasons": ["pdf_store_not_confirmed"]}
    pdf_lines = []
    for line in parsed.lines:
        item = dict(line)
        # Reuse the scanner adapter's existing structured legacy DTO contract.
        # Do not classify by article name or create a new financial authority.
        item["line_type"] = _canonical_line_type_from_legacy(item)
        pdf_lines.append(item)
    pdf_products, pdf_financial, pdf_incomplete = _line_facts(pdf_lines)
    stored_products, stored_financial, stored_incomplete = _line_facts(stored_lines)
    reasons = []
    differences = {}
    pdf_total, db_total = _number(parsed.total_amount), _number(stored_total)
    if pdf_total is None or db_total is None:
        reasons.append("total_unverified")
    elif abs(pdf_total - db_total) > Decimal("0.01"):
        differences["total"] = {"pdf": str(pdf_total), "stored": str(db_total)}
    # The PDF parser may assign discounts to individual articles while API
    # ingestion uses the signed receipt-level amount. Compare only the combined
    # amount and flag unsupported representations instead of inventing zero.
    def discount_total(header, lines):
        values = [_number(header)] + [_number(line.get("discount_amount")) for line in lines]
        return sum((v for v in values if v is not None), Decimal(0))
    pdf_discount = discount_total(parsed.discount_total, pdf_lines)
    db_discount = discount_total(stored_discount, stored_lines)
    if abs(pdf_discount - db_discount) > Decimal("0.01"):
        differences["discount"] = {"pdf": str(pdf_discount), "stored": str(db_discount)}
    if pdf_products != stored_products:
        differences["products"] = _difference(pdf_products, stored_products)
    if pdf_financial != stored_financial:
        differences["financial_or_loyalty"] = _difference(pdf_financial, stored_financial)
    if pdf_incomplete or stored_incomplete:
        reasons.append("untyped_or_incomplete_line")
    if not pdf_products or not stored_products:
        reasons.append("product_coverage_unverified")
    if str(parsed.parse_status).lower() not in {"approved", "parsed"}:
        reasons.append("pdf_parser_review_required")
    # Return/change/gift-card semantics are not represented independently in
    # the persisted receipt DTO; never present them as verified.
    if api_payload and any(api_payload.get(k) for k in ("returnPayment", "change", "giftCards")):
        reasons.append("settlement_components_not_independently_verified")
    status = "review_difference" if differences else ("not_comparable" if reasons else "conditional_match")
    reasons.append("parser_comparison_not_full_source_proof")
    return {"status": status, "reasons": reasons, "differences": differences}


def classify_current_ah_source(raw):
    """Replay only the pure structured parser, never ingestion or persistence."""
    from app.integrations.retailer_receipts import RetailerReceiptEnvelope, normalize_retailer_receipt
    from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
    from app.receipt_ingestion.service_parts.receipt_result_helpers import determine_final_parse_status

    envelope = RetailerReceiptEnvelope.model_validate_json(raw)
    if envelope.provider != "ah":
        raise ValueError("source_not_ah")
    canonical = normalize_retailer_receipt(
        envelope, scan_id="read-only-audit", document_sha256=hashlib.sha256(raw).hexdigest(),
    )
    parsed = canonical_to_receipt_parse_result(canonical)
    status = determine_final_parse_status(parsed)
    reasons = (parsed.parser_diagnostics or {}).get("ah_review_reasons", [])
    return status, reasons or (["UNEXPLAINED_REVIEW"] if status == "review_needed" else [])


def audit(conn, *, household_id, roots, parse_pdf, review_only=False,
          verified_financial_only_receipts=None):
    if not household_id or household_id == "0":
        raise ValueError("regular household required")
    rows = conn.execute(text("""
        SELECT rt.id, rt.purchase_at, rt.total_amount, rt.discount_total, rt.approved_at, rt.parse_status,
               rr.storage_path, rr.sha256_hash
        FROM receipt_tables rt
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
        WHERE rt.household_id=:owner AND rs.type='retailer_api' AND rs.source_path='ah'
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
          AND (:review_only = FALSE OR rt.parse_status = 'review_needed')
        ORDER BY rt.purchase_at, rt.id LIMIT :limit
    """), {"owner": household_id, "limit": MAX_RECEIPTS + 1, "review_only": review_only}).mappings().all()
    if len(rows) > MAX_RECEIPTS:
        raise ValueError("receipt_limit_reached")
    verified_financial_only_receipts = frozenset(verified_financial_only_receipts or ())
    if verified_financial_only_receipts and not review_only:
        raise ValueError("financial-only action evidence requires review scope")
    review_actions = Counter()
    verified_observed = set()
    counts = Counter()
    exceptions = []
    replay_statuses = Counter()
    replay_reasons = Counter()
    transitions = Counter()
    pdf_reasons = Counter()
    pdf_integrity_counts = Counter()
    for row in rows:
        replay_status, reasons = "source_unverified", []
        pdf_state = "source_unverified"
        try:
            path = Path(str(row["storage_path"] or ""))
            root = next((r for r in roots if path.resolve().is_relative_to(r.resolve())), None)
            if root is None:
                raise ValueError("outside_storage")
            raw = _read_bounded(path, root)
            if hashlib.sha256(raw).hexdigest() != str(row["sha256_hash"]):
                raise ValueError("source_hash_mismatch")
            envelope = json.loads(raw)
            if not isinstance(envelope, dict) or envelope.get("provider") != "ah" or not isinstance(envelope.get("receipt"), dict):
                raise ValueError("source_not_ah")
            if review_only:
                try:
                    replay_status, reasons = classify_current_ah_source(raw)
                except ValueError as exc:
                    replay_status = "source_rejected"
                    reasons = ["MISSING_ARTICLE_LINES" if "geen artikelregels" in str(exc).lower()
                               else "SOURCE_VALIDATION_FAILED"]
                except Exception:
                    replay_status, reasons = "source_unverified", ["PARSER_EXECUTION_FAILED"]
            pdf_state, pdf = observe_original_pdf(path, root, envelope["receipt"], str(row["sha256_hash"]))
            if pdf_state in {"missing", "missing_expected_document"}:
                result = {"status": "pdf_missing", "reasons": [pdf_state]}
            elif pdf is None:
                result = {"status": "not_comparable", "reasons": ["pdf_" + pdf_state]}
            else:
                lines = conn.execute(text("""
                    SELECT rtl.raw_label, rtl.normalized_label, rtl.quantity, rtl.unit,
                           rtl.unit_price, rtl.line_total, rtl.discount_amount,
                           rtl.line_role, rtl.inventory_eligible,
                           rtl.is_validated, rtl.corrected_raw_label,
                           rtl.corrected_quantity, rtl.corrected_unit, rtl.corrected_line_total
                    FROM receipt_table_lines rtl
                    JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
                    WHERE rt.household_id=:owner AND rt.id=:receipt
                      AND COALESCE(rtl.is_deleted,FALSE)=FALSE
                    ORDER BY rtl.line_index LIMIT :limit
                """), {"owner": household_id, "receipt": row["id"], "limit": MAX_LINES + 1}).mappings().all()
                result = compare_parsed_pdf(parse_pdf(pdf), lines, stored_total=row["total_amount"],
                                            stored_discount=row["discount_total"], api_payload=envelope["receipt"])
                result["has_protected_edits"] = bool(row["approved_at"] or any(
                    line.get("is_validated") or any(line.get(k) is not None for k in
                    ("corrected_raw_label", "corrected_quantity", "corrected_unit", "corrected_line_total"))
                    for line in lines))
        except (ValueError, OSError, TypeError, KeyError) as exc:
            # Do not disclose raw paths, credentials, PDF text or parser errors.
            code = str(exc) if isinstance(exc, ValueError) and str(exc) in _SOURCE_REASONS else "source_or_parse_unverified"
            result = {"status": "not_comparable", "reasons": [code]}
        result["pdf_integrity_state"] = pdf_state
        pdf_integrity_counts[pdf_state] += 1
        counts[result["status"]] += 1
        if review_only:
            replay_statuses[replay_status] += 1
            replay_reasons.update(set(reasons) or ({"SOURCE_UNVERIFIED"} if replay_status == "source_unverified" else set()))
            transitions[str(row.get("parse_status") or "unknown") + " -> " + replay_status] += 1
            pdf_reasons.update(set(result.get("reasons", [])))
            if (str(row["id"]) in verified_financial_only_receipts
                    and pdf_state == "verified_sha256"):
                # The caller has already checked exact persisted financial
                # facts, source identity and absence of downstream bookings
                # in this same read-only snapshot. Preserve the raw parser/PDF
                # result; this is action evidence, not receipt approval.
                review_actions["verified_financial_only_no_physical_action"] += 1
                verified_observed.add(str(row["id"]))
            else:
                review_actions["retained_review_requires_assessment"] += 1
            # Aggregate-only PO report; do not export product names, receipt IDs,
            # exact dates, amounts, PDF text, or private source payloads.
            continue
        if result["status"] != "conditional_match":
            exceptions.append({"receipt_id": str(row["id"]), "purchase_date": str(row["purchase_at"] or "")[:10], **result})
    if review_only:
        return {"status": "read_only", "receipt_count": len(rows),
                "scope": "stored_ah_review_needed", "current_parser_statuses": dict(replay_statuses),
                "current_parser_reasons": dict(replay_reasons), "status_transitions": dict(transitions),
                "pdf_comparison_counts": dict(counts), "pdf_comparison_reasons": dict(pdf_reasons),
                "pdf_integrity_counts": dict(pdf_integrity_counts),
                "review_action_counts": dict(sorted(review_actions.items())),
                "financial_only_proof_not_observed_in_pdf_scope": len(
                    verified_financial_only_receipts - verified_observed
                ),
                "writes_inventory": False, "writes_receipts": False,
                "limitations": ["Reason counts may overlap; parser approval is not authorization to reprocess.",
                                "PDF comparison describes stored facts, not a fully verified source.",
                                "Verified payment-only action evidence never changes the retained canonical parser or functional receipt status.",
                                "No network requests to AH; missing documents remain missing."]}
    return {"status": "read_only", "receipt_count": len(rows), "counts": dict(counts),
            "pdf_integrity_counts": dict(pdf_integrity_counts),
            "exceptions": exceptions, "writes_inventory": False, "writes_receipts": False,
            "limitations": ["Comparison uses existing PDF parser, exact normalized labels and original stored line facts.",
                            "Differences are review candidates, not proven defects; corrected user facts are protected.",
                            "No full source proof for payments, returns, gift cards, or semantic label equivalence."]}


def parse_original_pdf(data):
    from app.services.receipt_service import parse_receipt_content
    from app.receipt_ingestion.service_parts.text_extraction import _extract_pdf_text
    # Original digital AH PDFs should have a text layer. No OCR fallback.
    if not _extract_pdf_text(data).strip():
        raise ValueError("pdf_text_unavailable")
    return parse_receipt_content(data, "source.pdf", "application/pdf")


def main():
    import os
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    from app.maintenance.pr732_independent_stock_audit import list_audit_households
    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise SystemExit("STOP: PostgreSQL runtime vereist")
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            choices = list_audit_households(conn)
            if sys.argv[1:] == ["--list-households"]:
                for index, option in enumerate(choices, 1):
                    print(f"{index}. {option['name']} ({option['receipts']} bonnen)")
                return
            args = sys.argv[1:]
            review_only = "--review-only" in args
            if review_only:
                args.remove("--review-only")
            if len(args) != 1 or not args[0].startswith("--household-index="):
                raise ValueError("explicit household choice required")
            index = int(args[0].split("=", 1)[1])
            if not 1 <= index <= len(choices):
                raise ValueError("invalid household choice")
            # Existing runtime's data directory and configured retailer root.
            roots = (Path("/app/data"), Path(os.getenv("RETAILER_RECEIPT_STORAGE_ROOT", "/app/data/retailer-receipts/raw")))
            selected = choices[index - 1]
            report = audit(conn, household_id=selected["id"], roots=roots, parse_pdf=parse_original_pdf, review_only=review_only)
            if not review_only:
                report["household_name"] = selected["name"]
            report["runtime_receipt_count"] = selected["receipts"]
            conn.rollback()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except Exception:
        print(json.dumps({"status": "BLOCKED", "reason": "Leescontrole niet volledig; geen gegevens gewijzigd."}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

"""PR745 read-only identity evidence for historical retailer receipt lines.

This is NOT a matcher, repair routine or article creation permission. It reuses
canonical persisted receipt sources, confirmed Catalogus proof and household
read-only evidence. No names, SKU values, source paths or private IDs are output.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
import json
import sys

from sqlalchemy import text

from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.services.catalog_identity_resolution_service import resolve_strict_confirmed_receipt_identity
from app.services.historical_household_stock_source import (
    _HISTORICAL_AUTO_SOURCE_SQL, MAX_HISTORICAL_PURCHASE_LINES, _owned_articles,
    _stock_units,
)
from app.services.receipt_historical_import_policy import (
    historical_history_start_date, read_household_cutover,
)
from app.services.receipt_stock_review_service import find_proven_store_sku_household_article_id


def audit_historical_unlinked_identity(conn, *, household_id: str) -> dict:
    """Only inspect sources for a single authorized household; never mutate."""
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("Regulier huishouden vereist voor diagnose")
    cutoff = read_household_cutover(conn, owner)
    if cutoff is None:
        return {"status": "NO_HISTORICAL_CUTOVER", "writes_database": False}
    rows = conn.execute(text(_HISTORICAL_AUTO_SOURCE_SQL), {
        "household_id": owner,
        "earliest_date": historical_history_start_date(cutoff),
        "row_limit": MAX_HISTORICAL_PURCHASE_LINES + 1,
    }).mappings().all()
    if len(rows) > MAX_HISTORICAL_PURCHASE_LINES:
        raise ValueError("Historische bron is te groot voor volledige controle")
    articles = _owned_articles(conn, owner)
    by_catalog = defaultdict(set)
    by_name = defaultdict(set)
    for aid, article in articles.items():
        name = " ".join(str(article.get("naam") or "").casefold().split())
        if name:
            by_name[name].add(aid)
        product = str(article.get("global_product_id") or "").strip()
        if product and str(article.get("global_product_status") or "").lower() == "active":
            by_catalog[product].add(aid)

    findings = []
    summary = Counter()
    for source in rows:
        row = dict(source)
        provider = str(row.get("source_provider") or "").strip().lower()
        if row.get("source_type") != "retailer_api" or provider not in {"ah", "jumbo", "lidl"}:
            continue
        semantics = derive_receipt_line_semantics(row)
        if semantics.get("line_role") != "product" or not semantics.get("inventory_eligible"):
            continue
        linked = str(row.get("matched_article_id") or "").strip()
        match_status = str(row.get("article_match_status") or "").strip().lower()
        if linked in articles and match_status in {"matched", "product_matched"}:
            continue
        label = " ".join(str(
            row.get("corrected_raw_label") or row.get("raw_label") or ""
        ).split())
        if provider == "lidl":
            label = clean_lidl_transaction_label(label)[0]
        sku = str(row.get("external_article_code") or "").strip()
        source_ok = bool(row.get("sha256_hash"))
        units_ok = _stock_units(row.get("quantity"), row.get("unit"), digital_receipt=True) is not None
        name_ok = bool(label)
        claim = str(row.get("matched_global_product_id") or "").strip()
        claim_ok = not claim or (
            str(row.get("product_status") or "").strip().lower() == "active"
            and match_status in {"matched", "product_matched"}
        )
        strict_product = None
        if sku and label:
            strict_product = resolve_strict_confirmed_receipt_identity(
                conn, retailer_code=provider, external_article_code=sku,
                receipt_text=label, gtin=row.get("barcode"),
            )
        proven_sku_article = None
        if sku and label:
            proven_sku_article = find_proven_store_sku_household_article_id(
                conn, household_id=owner, store_provider_code=provider,
                retailer_sku=sku, article_name=label, barcode=row.get("barcode"),
            )
        already_linked = len(by_catalog.get(strict_product, ())) if strict_product else 0
        collision = bool(by_name.get(" ".join(label.casefold().split()))) if name_ok else False
        preflight = source_ok and units_ok and name_ok and claim_ok and not linked
        if not preflight:
            review_outcome = "source_or_household_evidence_requires_review"
        elif proven_sku_article:
            review_outcome = "proven_existing_household_sku_repair_candidate"
        elif strict_product and already_linked == 1:
            review_outcome = "proven_catalog_household_repair_candidate"
        elif strict_product and already_linked > 1:
            review_outcome = "ambiguous_catalog_household_candidates_review"
        elif strict_product and collision:
            review_outcome = "proven_catalog_but_private_same_name_unproven_review"
        elif collision:
            review_outcome = "private_same_name_not_identity_proof_review"
        else:
            review_outcome = "missing_confirmed_identity_review"
        # This is an evidence-aware review disposition, not a second matcher.
        # The existing Artikelbeheer / receipt reviewer remains the authority.
        repair_candidate = bool(
            preflight and (
                proven_sku_article or strict_product and already_linked == 1
            )
        )
        # These are OBSERVATIONS, not a reconstruction of a writer execution.
        finding = {
            "line_key": sha256(str(row.get("line_id") or "").encode("utf-8")).hexdigest(),
            "provider": provider,
            "parser_status": str(row.get("receipt_parse_status") or "").strip().lower(),
            "receipt_approval_recorded": row.get("receipt_approved_at") is not None,
            "persisted_match_status": match_status,
            "invalid_household_reference": bool(linked and linked not in articles),
            "source_hash_present": source_ok,
            "physical_quantity_proven": units_ok,
            "receipt_label_present": name_ok,
            "catalog_claim_consistent": claim_ok,
            "strict_catalog_identity_proven_now": bool(strict_product),
            "catalog_identity_household_candidates": already_linked,
            "historical_sku_household_match_proven_now": bool(proven_sku_article),
            "same_name_household_candidate_unproven": collision,
            "basic_writer_preflight_only": preflight,
            "review_outcome": review_outcome,
            "proven_repair_candidate": repair_candidate,
            "writer_was_invoked": "NOT_PROVEN",
        }
        findings.append(finding)
        summary[(provider, "unlinked")] += 1
        summary[(provider, review_outcome)] += 1
        for key in ("strict_catalog_identity_proven_now",
                    "historical_sku_household_match_proven_now",
                    "same_name_household_candidate_unproven",
                    "basic_writer_preflight_only"):
            summary[(provider, key)] += int(bool(finding[key]))
    return {
        "status": "READ_ONLY_IDENTITY_EVIDENCE_NOT_REPAIR",
        "writes_database": False,
        "writes_receipts": False,
        "writes_inventory": False,
        "household_id": owner,
        "lines_checked": len(rows),
        "unlinked_physical_lines": len(findings),
        "by_provider_and_evidence": [
            {"provider": provider, "evidence": key, "count": n}
            for (provider, key), n in sorted(summary.items())
        ],
        "limitations": [
            "Current confirmed Catalogus proof is not proof of the original import-time match.",
            "A name collision is a review signal only; it is not product identity.",
            "Source and quantity eligibility do not prove that the historical worker ran.",
            "No write, historical repair, catalogue merge or article creation occurs.",
        ],
        "lines": findings,
    }


def main() -> None:
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    from app.maintenance.pr732_independent_stock_audit import list_audit_households

    if DATASTORE_KIND != "postgresql" or get_runtime_datastore_info().get("policy") != "postgresql-only":
        raise SystemExit("STOP: alleen de bestaande PostgreSQL-runtime is toegestaan")
    if len(sys.argv) != 2 or not (
        sys.argv[1] == "--list-households"
        or sys.argv[1].startswith("--household-index=")
    ):
        raise SystemExit("STOP: gebruik --list-households of --household-index=N")
    listing = sys.argv[1] == "--list-households"
    selection = None
    if not listing:
        value = sys.argv[1].partition("=")[2]
        if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 10000:
            raise SystemExit("STOP: ongeldige huishoudkeuze")
        selection = int(value)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            households = list_audit_households(conn)
            if listing:
                for index, row in enumerate(households, 1):
                    print(f"{index}. {row['name']} ({row['receipts']} bonnen)")
                conn.rollback()
                return
            if selection is None or selection > len(households):
                raise ValueError("Geselecteerd huishouden ontbreekt")
            report = audit_historical_unlinked_identity(
                conn, household_id=str(households[selection - 1]["id"]),
            )
            conn.rollback()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except Exception as exc:
        print(json.dumps({"status": "BLOCKED", "error_type": type(exc).__name__,
                          "writes_database": False}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

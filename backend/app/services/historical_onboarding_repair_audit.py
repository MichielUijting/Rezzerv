"""Read-only, household-scoped evidence for unresolved historical onboarding repairs.

Never treat retailer SKU/receipt text as a verified product match. The counts
help explain why a historical replay did not repair older household identities
or a stored consumable flag. Default reports are aggregate-only. An explicitly
requested local review detail reports exact unresolved source labels and SKU only.
This module never writes and never authorizes a merge or classification change.
"""
from __future__ import annotations

from collections import defaultdict

from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.services.product_taxonomy_store import infer_food_consumable_from_seed
from app.services.receipt_weight_party import stock_units_for_receipt


def _description_conflict_proof(conn, owner, store, sku, claims, articles, cache, *, blockers=None):
    """Reuse exact central and private authorities; no name-based decision."""
    from app.services.receipt_stock_review_service import (
        _transaction_catalog_product, find_proven_store_sku_household_article_id,
    )
    reasons = blockers if blockers is not None else set()
    if any(not aid or aid not in articles or not source_ok or not matched
           for aid, _, _, _, source_ok, matched in claims):
        reasons.add("missing_or_unverified_source_link")
        return "missing_or_unverified_source_link"
    catalog_ids = set()
    private_ids = set()
    incomplete = False
    for aid, name, barcode, persisted, _, _ in sorted(claims):
        article = articles[aid]
        household_catalog = str(article.get("global_product_id") or "")
        confirmed = _transaction_catalog_product(
            conn, store=store, sku=sku, name=name, barcode=barcode or None, proofs=cache,
        )
        if confirmed:
            if (confirmed != household_catalog or (persisted and persisted != confirmed)
                    or str(article.get("global_product_status") or "").lower() != "active"):
                reasons.add("confirmed_catalog_claim_disagrees_with_stored_link")
                return "catalog_claim_disagreement"
            catalog_ids.add(confirmed)
        elif household_catalog or persisted:
            reasons.add("stored_catalog_claim_without_exact_confirmation")
            incomplete = True
        else:
            target = find_proven_store_sku_household_article_id(
                conn, household_id=owner, store_provider_code=store, retailer_sku=sku,
                article_name=name, barcode=barcode or None,
            )
            if target == aid:
                private_ids.add(aid)
            else:
                reasons.add("private_exact_identity_not_confirmed" if not target
                            else "private_exact_identity_points_to_other_article")
                incomplete = True
    targets = {claim[0] for claim in claims}
    if not incomplete and not private_ids and len(catalog_ids) == 1:
        return ("common_catalog_proven" if len(targets) == 1
                else "common_catalog_split_review")
    if not incomplete and not private_ids and len(catalog_ids) > 1:
        return "distinct_catalog_products_proven"
    if not incomplete and not catalog_ids and private_ids == targets:
        return ("private_variant_reuse_proven" if len(targets) == 1
                else "separate_private_identities_proven")
    if catalog_ids and private_ids:
        reasons.add("mixed_catalog_and_private_identity_requires_review")
    if not reasons:
        reasons.add("identity_relationship_not_proven")
    return ("separate_identities_pending_review" if len(targets) > 1
            else "shared_identity_pending_review")


def summarize_historical_repair_evidence(rows, articles: dict, *,
                                         identity_proof_conn=None, household_id=None,
                                         include_review_details=False) -> dict:
    """Summarize trusted digital rows; all article IDs belong to the caller's household.

    Retailer code plus normalized description is only a *review candidate*.
    Confirmation by the canonical identity authorities remains mandatory.
    """
    if include_review_details and identity_proof_conn is None:
        raise ValueError("Expliciet identiteitsbewijs vereist voor detaildiagnose")
    if identity_proof_conn is not None and (not household_id or str(household_id) == "0"):
        raise ValueError("Regulier huishouden vereist voor identiteitsbewijs")
    grouped = defaultdict(lambda: {"days": set(), "ids": set()})
    conflict_claims = defaultdict(set)
    labels_by_code = defaultdict(set)
    linked_by_code = defaultdict(set)
    unlinked_codes = set()
    observed_ids = set()
    unmatched = 0
    unlinked_by_provider = dict.fromkeys(("ah", "jumbo", "lidl"), 0)
    unlinked_parser_approved = 0
    unlinked_receipt_approval_recorded = 0
    invalid_household_reference = 0
    # Non-identifying preflight observations; a source/quantity/name pass is
    # not proof of a Catalogus identity or permission to create an article.
    unlinked_preflight = {
        "source_hash_missing": 0,
        "stock_quantity_not_proven": 0,
        "receipt_label_missing": 0,
        "stored_catalog_claim_unusable": 0,
        "possible_household_name_collision": 0,
        "passes_basic_writer_preflight_only": 0,
    }
    # Name equality is ONLY a review signal; never use it to identify items.
    active_household_names = {
        " ".join(str(a.get("naam") or "").casefold().split())
        for a in articles.values()
        if str(a.get("naam") or "").strip()
    }

    for record in rows:
        row = dict(record)
        if row.get("source_type") != "retailer_api":
            continue
        store = str(row.get("source_provider") or "").lower()
        if store not in {"ah", "jumbo", "lidl"}:
            continue
        # Financial/loyalty lines are not missing article links or purchase
        # occasions. Respect the same persisted semantics as the stock replay.
        semantics = derive_receipt_line_semantics(row)
        if semantics.get("line_role") != "product" or not semantics.get("inventory_eligible"):
            continue
        article_id = str(row.get("matched_article_id") or "").strip()
        linked = bool(article_id and article_id in articles)
        if linked:
            observed_ids.add(article_id)
        else:
            unmatched += 1
            unlinked_by_provider[store] += 1
            if str(row.get("receipt_parse_status") or "").strip().lower() == "approved":
                unlinked_parser_approved += 1
            if row.get("receipt_approved_at") is not None:
                unlinked_receipt_approval_recorded += 1
            if article_id:
                invalid_household_reference += 1
        sku = str(row.get("external_article_code") or "").strip()
        name = " ".join(str(
            row.get("corrected_raw_label") or row.get("raw_label") or ""
        ).split())
        if store == "lidl":
            name = clean_lidl_transaction_label(name)[0]
        label_key = " ".join(str(name).casefold().split())
        if not linked:
            source_ok = bool(row.get("sha256_hash"))
            quantity_ok = stock_units_for_receipt(
                row.get("quantity"), row.get("unit"),
                historical=True, digital_receipt=True,
            ) is not None
            name_ok = bool(label_key)
            claim = str(row.get("matched_global_product_id") or "").strip()
            claim_ok = not claim or (
                str(row.get("product_status") or "").lower() == "active"
                and str(row.get("article_match_status") or "").lower()
                in {"matched", "product_matched"}
            )
            if not source_ok:
                unlinked_preflight["source_hash_missing"] += 1
            if not quantity_ok:
                unlinked_preflight["stock_quantity_not_proven"] += 1
            if not name_ok:
                unlinked_preflight["receipt_label_missing"] += 1
            if not claim_ok:
                unlinked_preflight["stored_catalog_claim_unusable"] += 1
            if name_ok and label_key in active_household_names:
                unlinked_preflight["possible_household_name_collision"] += 1
            if source_ok and quantity_ok and name_ok and claim_ok and not article_id:
                unlinked_preflight["passes_basic_writer_preflight_only"] += 1
        if not sku or not label_key:
            continue
        key = (store, sku, label_key)
        labels_by_code[(store, sku)].add(label_key)
        if identity_proof_conn is not None:
            conflict_claims[(store, sku)].add((
                article_id, name, str(row.get("barcode") or ""),
                str(row.get("matched_global_product_id") or ""),
                bool(row.get("sha256_hash")),
                str(row.get("article_match_status") or "").lower() in {"matched", "product_matched"},
            ))
        if linked:
            linked_by_code[(store, sku)].add(article_id)
        else:
            unlinked_codes.add((store, sku))
        day = str(row.get("purchase_at") or "")[:10]
        if len(day) == 10:
            grouped[key]["days"].add(day)
        if article_id and article_id in articles:
            grouped[key]["ids"].add(article_id)

    by_catalog = defaultdict(set)
    for article_id, article in articles.items():
        product_id = str(article.get("global_product_id") or "").strip()
        if product_id and str(article.get("global_product_status") or "active").lower() == "active":
            by_catalog[product_id].add(str(article_id))

    food_candidates = sum(
        1 for aid in observed_ids
        if articles[aid].get("consumable") is not None
        and not bool(articles[aid]["consumable"])
        and infer_food_consumable_from_seed(articles[aid].get("naam")) is True
    )

    conflict_counts = {store: {"single_stored_household_identity": 0,
                               "multiple_stored_household_identities": 0,
                               "unlinked_or_invalid_reference_present": 0}
                       for store in ("ah", "jumbo", "lidl")}
    proof_counts = {store: defaultdict(int) for store in ("ah", "jumbo", "lidl")}
    proof_cache = {}
    pending_groups = {store: defaultdict(int) for store in proof_counts}
    review_details = []
    for key, labels in labels_by_code.items():
        if len(labels) < 2:
            continue
        category = ("unlinked_or_invalid_reference_present" if key in unlinked_codes else
                    "multiple_stored_household_identities" if len(linked_by_code[key]) > 1 else
                    "single_stored_household_identity")
        conflict_counts[key[0]][category] += 1
        if identity_proof_conn is not None:
            blockers = set()
            proof = _description_conflict_proof(
                identity_proof_conn, str(household_id), *key,
                conflict_claims[key], articles, proof_cache, blockers=blockers,
            )
            proof_counts[key[0]][proof] += 1
            if proof.endswith("_review") or proof in {"catalog_claim_disagreement", "missing_or_unverified_source_link"}:
                pending_groups[key[0]][(proof, tuple(sorted(blockers or {"confirmed_catalog_split_requires_review"})))] += 1
                if include_review_details:
                    # Explicit local operator evidence only. Exact source tuple
                    # can be looked up in existing Artikelbeheer; no new task
                    # or matching decision. Do not export receipt/user IDs,
                    # purchase dates, prices, barcodes or household article IDs.
                    variants = sorted({
                        (claim[1], bool(articles.get(claim[0], {}).get("global_product_id")))
                        for claim in conflict_claims[key]
                    })
                    review_details.append({
                        "retailer": key[0], "retailer_article_number": key[1],
                        "proof_status": proof,
                        "variants": [{"receipt_label": name, "stored_catalog_link": linked}
                                     for name, linked in variants],
                        "review_route": "existing_artikelbeheer_exact_source",
                    })
    return {
        **({"sku_description_conflict_identity_proof": {
            store: dict(sorted(counts.items())) for store, counts in proof_counts.items()
        }, "sku_description_conflict_review_groups": {
            store: [{"proof_status": status, "reasons": list(reasons), "count": count}
                    for (status, reasons), count in sorted(groups.items())]
            for store, groups in pending_groups.items()
        }} if identity_proof_conn is not None else {}),
        **({"sku_description_conflict_review_details": sorted(
            review_details, key=lambda row: (row["retailer"], row["retailer_article_number"])
        )} if include_review_details else {}),
        "status": "read_only_review_evidence",
        "sku_description_conflicts_by_provider_and_link_observation": conflict_counts,
        "repeated_sku_description_groups": sum(
            len(group["days"]) >= 2 for group in grouped.values()
        ),
        "split_sku_description_groups": sum(
            len(group["ids"]) > 1 for group in grouped.values()
        ),
        "retailer_sku_description_conflicts": sum(
            len(labels) > 1 for labels in labels_by_code.values()
        ),
        "confirmed_catalog_product_duplicate_groups": sum(
            len(ids) > 1 for ids in by_catalog.values()
        ),
        "taxonomy_food_with_stored_nonconsumable": food_candidates,
        "unlinked_digital_rows": unmatched,
        "unlinked_digital_rows_by_provider": unlinked_by_provider,
        # Parser status and recorded receipt approval are independent facts;
        # neither is evidence of a completed inventory mutation.
        "unlinked_digital_rows_parser_approved": unlinked_parser_approved,
        "unlinked_digital_rows_receipt_approval_recorded": unlinked_receipt_approval_recorded,
        "unlinked_digital_rows_invalid_household_reference": invalid_household_reference,
        # Reasons may overlap. Passing these conditions never authorizes a
        # household merge and is NOT proof that the background writer ran.
        "unlinked_writer_preflight_observations": unlinked_preflight,
        "physical_inventory_changed": False,
        "household_article_identities_changed": False,
        "requires_canonical_proof_before_merge": True,
    }


def prediction_setting_blockers(conn, household_id: str) -> dict:
    """Report existing settings without silently overriding user preferences."""
    from sqlalchemy import text

    rows = conn.execute(text("""
        SELECT setting_key, setting_value FROM household_settings
        WHERE household_id=:household_id AND setting_key IN (
            'almost_out_prediction_enabled', 'almost_out_prediction_days'
        )
    """), {"household_id": household_id}).mappings().all()
    options = {str(row["setting_key"]): str(row.get("setting_value") or "").strip()
               for row in rows}
    enabled = options.get("almost_out_prediction_enabled")
    normalized = str(enabled or "").strip('"').lower()
    disabled = normalized in {"false", "0", "off", "no", "nee", "uit"}
    try:
        days = int(str(options.get("almost_out_prediction_days") or "").strip('"'))
    except (ValueError, TypeError):
        days = None
    return {
        "prediction_explicitly_stored_disabled": disabled,
        "prediction_days": days,
        "prediction_preference_preserved": True,
    }

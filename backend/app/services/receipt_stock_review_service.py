"""Shared, household-scoped receipt-to-stock identity and quantity guards.

Kassa -> Voorraad and Uitpakken -> Voorraad use the same canonical article
resolution and quantity normalizer. Receipt text is a display hint, never an
article identifier or a reason to silently reuse an existing household item.
"""
from __future__ import annotations

from sqlalchemy import text
from app.services.receipt_weight_party import (
    is_weight_party, stock_units_for_receipt,
)

from app.services.barcode_identity_service import strict_receipt_gtin_key
from app.services.barcode_scope_service import classify_barcode_scope

def checked_stock_quantity(quantity_raw, unit_raw) -> int:
    """Canonieke fysieke aantallen: een bewezen gewichtsaankoop is een partij."""
    return stock_units_for_receipt(quantity_raw, unit_raw) or 0


def normalized_store_memory_key(article_name, brand) -> str:
    return f"{str(article_name or '').strip().lower()}||{str(brand or '').strip().lower()}"


def get_confirmed_store_memory(
    conn, *, household_id, store_provider_code, article_name, brand,
) -> dict | None:
    """Only a previously confirmed store choice is reusable automatically."""
    if not household_id or not store_provider_code or not str(article_name or "").strip():
        return None
    row = conn.execute(text("""
        SELECT m.matched_household_article_id AS article_id,
               m.preferred_location_id AS preferred_location_id,
               m.times_confirmed AS times_confirmed
        FROM store_import_memory m
        JOIN household_articles ha
          ON ha.id = m.matched_household_article_id
         AND ha.household_id = m.household_id
        WHERE m.household_id = :household_id
          AND m.store_provider_code = :store_provider_code
          AND m.normalized_key = :normalized_key
          AND COALESCE(m.times_confirmed, 0) >= 1
          AND COALESCE(ha.status, 'active') = 'active'
        ORDER BY m.last_used_at DESC, m.id DESC
        LIMIT 1
    """), {
        "household_id": str(household_id),
        "store_provider_code": str(store_provider_code),
        "normalized_key": normalized_store_memory_key(article_name, brand),
    }).mappings().first()
    return dict(row) if row and row.get("article_id") else None


def find_confirmed_household_article_id(
    conn, *, household_id, store_provider_code, article_name, brand,
) -> str | None:
    memory = get_confirmed_store_memory(
        conn, household_id=household_id, store_provider_code=store_provider_code,
        article_name=article_name, brand=brand,
    )
    return str(memory["article_id"]) if memory else None


def _checked_gtin_key(value) -> str | None:
    """Compatibility alias for the shared Catalogus receipt-GTIN evidence rule."""
    return strict_receipt_gtin_key(value)


def find_proven_store_sku_household_article_id(
    conn, *, household_id: str, store_provider_code: str, retailer_sku: str,
    article_name: str, barcode: str | None = None,
    evidence: dict | None = None,
) -> str | None:
    """Reuse an already linked exact retailer SKU only with consistent evidence.

    A store article number is never a GTIN. A SKU by itself cannot override
    different product names, conflicting EANs, or competing household IDs.
    """
    owner = str(household_id or "").strip()
    store = str(store_provider_code or "").strip().lower()
    sku = str(retailer_sku or "").strip()
    if not owner or owner == "0" or store not in {"ah", "jumbo", "lidl"} or not sku:
        return None
    # Group identical persisted evidence before applying the bounded review.
    # Otherwise an unchanged SKU purchased >100 times is incorrectly rejected,
    # even though the 101 rows contain only one distinct proof tuple.
    rows = conn.execute(text("""
        SELECT rtl.matched_article_id, rtl.raw_label, rtl.corrected_raw_label,
               rtl.barcode, ha.global_product_id
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
        JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id
                            AND rr.household_id = rt.household_id
        JOIN receipt_sources rs ON rs.id = rr.source_id
                               AND rs.household_id = rt.household_id
        JOIN household_articles ha ON ha.id = rtl.matched_article_id
                                  AND ha.household_id = rt.household_id
        WHERE rt.household_id = :household_id
          AND rs.type = 'retailer_api' AND rs.source_path = :store
          AND rtl.external_article_code = :retailer_sku
          AND LOWER(TRIM(COALESCE(rtl.article_match_status, '')))
              IN ('matched', 'product_matched')
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rtl.is_deleted, FALSE) = FALSE
          AND COALESCE(ha.status, 'active') = 'active'
        GROUP BY rtl.matched_article_id, rtl.raw_label,
                 rtl.corrected_raw_label, rtl.barcode, ha.global_product_id
        ORDER BY MAX(rt.purchase_at) DESC, MIN(rtl.id)
        LIMIT 101
    """), {"household_id": owner, "store": store, "retailer_sku": sku}).mappings().all()
    if evidence is not None:
        # Distinguish an entirely new SKU from a stale/contradictory one.
        # Conflicting proof blocks creation rather than creating ghost IDs.
        evidence["observed"] = bool(rows)
    if not rows or len(rows) > 100:
        return None

    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label

    def label_key(value):
        raw = " ".join(str(value or "").split())
        if store == "lidl":
            raw = clean_lidl_transaction_label(raw)[0]
        return raw.casefold()

    expected = label_key(article_name)
    if not expected:
        return None
    # Only a syntactically valid EAN/GTIN may be compared as a barcode.
    expected_gtin = _checked_gtin_key(barcode)
    targets = set()
    observed_gtins = set()
    for row in rows:
        if label_key(row.get("corrected_raw_label") or row.get("raw_label")) != expected:
            return None
        candidate_gtin = _checked_gtin_key(row.get("barcode"))
        if candidate_gtin:
            observed_gtins.add(candidate_gtin)
            if expected_gtin and candidate_gtin != expected_gtin:
                return None
        targets.add(str(row["matched_article_id"]))
    # A retailer may recycle an article number. Conflicting proven EANs
    # prohibit automatic reuse, even when the incoming line lacks an EAN.
    if len(observed_gtins) > 1:
        return None
    return next(iter(targets)) if len(targets) == 1 else None


def _confirmed_catalog_product_for_receipt(conn, *, store, sku, name, barcode):
    """Compatibility entry: Artikelbeheer's exact proof is resolved in Catalogus."""
    from app.services.catalog_identity_resolution_service import (
        resolve_strict_confirmed_receipt_identity,
    )
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label

    # Retailer-specific payment-tail parsing stays in the receipt adapter.
    label = clean_lidl_transaction_label(name)[0] if store == "lidl" else name
    return resolve_strict_confirmed_receipt_identity(
        conn, retailer_code=store, external_article_code=sku,
        receipt_text=label, gtin=barcode,
    )


def resolve_stock_household_article(
    conn, *,
    main_module, household_id: str, line, store_provider_code: str,
    allow_new_receipt_article: bool = False,
    allow_historical_bootstrap: bool = False,
) -> str | None:
    """Resolve one canonical household ID for either purchase-import path.

    Explicit saved selections, confirmed household memory, and catalog-linked
    global products take precedence. Creating a genuinely NEW household
    article is permitted for an approved Kassa receipt or a server-validated
    historical onboarding source. If a similarly
    named article already exists WITHOUT a confirmed link, refuse to assume
    it is the same physical article.
    """
    household_id = str(household_id or "").strip()
    if not household_id:
        return None
    def selected_article(article_id):
        # The existing canonical resolver has already established ownership.
        # Apply the central classification before live or historical booking.
        if household_id != "0" and getattr(getattr(conn, "dialect", None), "name", None) == "postgresql":
            from app.services.household_consumable_review import apply_confirmed_catalog_consumable
            apply_confirmed_catalog_consumable(conn, household_id=household_id, article_id=str(article_id))
        return str(article_id)

    article_id = str(line.get("matched_household_article_id") or "").strip()
    if article_id:
        selected = main_module.resolve_review_article_option(conn, article_id, household_id)
        if selected:
            return selected_article(article_id)
        return None  # Do not overwrite an invalid/cross-household explicit selection.

    global_id = str(line.get("matched_global_product_id") or "").strip()
    confirmed_sku = line.get("retailer_sku") or (line.get("external_article_code") if not global_id else None)
    if not global_id and confirmed_sku:
        global_id = _confirmed_catalog_product_for_receipt(
            conn, store=str(store_provider_code or "").strip().lower(),
            sku=confirmed_sku, name=line.get("article_name_raw") or "",
            barcode=line.get("barcode"),
        )
    if global_id:
        linked = main_module.find_household_article_for_global_product(
            conn, household_id, global_id,
        )
        if linked:
            return selected_article(linked["id"])
        # A catalog link is not permission to merge a different household
        # article that merely shares its name. Create/reuse by Catalogus ID.
        global_row = conn.execute(text(
            "SELECT name FROM global_products WHERE id = :id LIMIT 1"
        ), {"id": global_id}).mappings().first()
        if not global_row:
            return None
        catalog_name = main_module.normalize_household_article_name(
            global_row.get("name") or line.get("article_name_raw")
        )
        if not catalog_name:
            return None
        # An external retailer SKU is NEVER a GTIN, even if its digits happen
        # to pass a GS1 checksum. Only an independently supplied checked,
        # non-restricted source barcode may reach the product identity writer.
        receipt_gtin = _checked_gtin_key(line.get("barcode"))
        if receipt_gtin and classify_barcode_scope(receipt_gtin)["scope"] != "global_candidate":
            receipt_gtin = None
        return main_module.ensure_household_article_for_global_product(
            conn, household_id, global_id,
            article_name_hint=line.get("article_name_raw"),
            barcode=receipt_gtin,
            brand=line.get("brand_raw"),
        )

    # A proven, household-owned retailer SKU is stronger than an unconfirmed
    # receipt label; the existing canonical household resolver remains the
    # only authority to create or select the final article ID.
    retailer_sku = str(line.get("retailer_sku") or line.get("external_article_code") or "").strip()
    store = str(store_provider_code or "").strip().lower()
    if retailer_sku:
        if (allow_new_receipt_article or allow_historical_bootstrap) and (
            getattr(getattr(conn, "dialect", None), "name", None) == "postgresql"
        ):
            # Same transaction and lock domain as all other canonically
            # created household identities. No new writer or worker.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {
                "key": f"household_store_sku:{household_id}:{store}:{retailer_sku}",
            })
        evidence = {}
        proven = find_proven_store_sku_household_article_id(
            conn, household_id=household_id,
            store_provider_code=store,
            retailer_sku=retailer_sku,
            article_name=line.get("article_name_raw"),
            barcode=line.get("barcode"),
            evidence=evidence,
        )
        if proven:
            return selected_article(proven)
        if evidence.get("observed"):
            # Never create another article if already stored evidence for
            # this SKU conflicts with the name, GTIN, or household identity.
            return None

    # Store memory is keyed only by retailer/name/brand and does NOT prove a
    # retailer article number. A numbered source must resolve its own exact
    # SKU (or a confirmed Catalogus identity) before any household reuse.
    # Otherwise two distinct SKUs with the same label silently merge (2B).
    # Preserve the legacy explicitly confirmed memory route for absent SKU.
    if not retailer_sku:
        remembered = find_confirmed_household_article_id(
            conn, household_id=household_id,
            store_provider_code=store_provider_code,
            article_name=line.get("article_name_raw"),
            brand=line.get("brand_raw"),
        )
        if remembered:
            return selected_article(remembered)
    if not (allow_new_receipt_article or allow_historical_bootstrap):
        return None

    name_hint = str(line.get("article_name_raw") or "")
    if store == "lidl":
        from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label
        name_hint = clean_lidl_transaction_label(name_hint)[0]
    name = main_module.normalize_household_article_name(name_hint)
    if not name:
        return None

    # An existing name alone cannot identify a retail article. For a trusted
    # numbered store source with no conflicting historical proof, create a
    # separate article using the already canonical write route, and preserve
    # the source receipt's retailer SKU and original label.
    existing = conn.execute(text("""
        SELECT 1 FROM household_articles
        WHERE household_id = :household_id
          AND LOWER(TRIM(naam)) = LOWER(TRIM(:name))
        LIMIT 1
    """), {"household_id": household_id, "name": name}).first()
    if existing:
        if retailer_sku and store in {"ah", "jumbo", "lidl"}:
            return main_module.ensure_household_article(
                conn, household_id, name, force_distinct_identity=True,
            )
        # No retailer SKU: previously confirmed name+store memory may be
        # reused above; otherwise an unproved collision remains for review.
        return None
    return main_module.ensure_household_article(conn, household_id, name)

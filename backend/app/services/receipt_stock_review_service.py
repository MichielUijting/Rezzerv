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
from app.integrations.retailer_receipts.normalizer import normalized_receipt_identity_label as _receipt_label_key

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



def _private_numbered_label_key(label: str) -> str:
    """Only an unambiguous placement of the standalone organic qualifier.

    Never strip qualifiers, reorder arbitrary tokens, guess truncations or
    expand abbreviations. Catalogus still requires its exact confirmed proof.
    """
    parts = label.split()
    if len(parts) == 2 and parts[1] == "bio" and parts[0].isalpha() and parts[0] != "bio":
        return "bio " + parts[0]
    return label


def find_proven_store_sku_household_article_id(
    conn, *, household_id: str, store_provider_code: str, retailer_sku: str,
    article_name: str, barcode: str | None = None,
    evidence: dict | None = None,
) -> str | None:
    """Reuse an already linked exact retailer SKU only with consistent evidence.

    A store article number is never a GTIN. Only exact or narrowly equivalent
    private labels may reuse a target; conflicting EANs or competing IDs
    within that identity still block reuse.
    """
    if not str(retailer_sku or "").strip():
        return None
    return _find_proven_store_receipt_article(
        conn, household_id=household_id, store_provider_code=store_provider_code,
        retailer_sku=retailer_sku, article_name=article_name, barcode=barcode,
        evidence=evidence,
    )


def _find_proven_store_receipt_article(
    conn, *, household_id, store_provider_code, retailer_sku, article_name,
    barcode=None, evidence=None,
):
    """Same persisted source proof for numbered and explicitly numberless lines."""
    owner = str(household_id or "").strip()
    store = str(store_provider_code or "").strip().lower()
    sku = str(retailer_sku or "").strip()
    expected = _receipt_label_key(store, article_name)
    if not owner or owner == "0" or store not in {"ah", "jumbo", "lidl"} or not expected:
        return None
    # Numberless proof must NOT reuse a numbered receipt merely on its name.
    # Restrict the SQL candidates before the existing exact Python comparison.
    # Lidl's original transaction tail may still be present on older receipts.
    label_sql = "LOWER(REGEXP_REPLACE(TRIM(COALESCE(NULLIF(rtl.corrected_raw_label, ''), rtl.raw_label)), '[[:space:]]+', ' ', 'g'))"
    identity_sql = ("rtl.external_article_code = :retailer_sku" if sku else
        "COALESCE(TRIM(rtl.external_article_code), '') = '' AND (" +
        label_sql + " = :label_key OR (:store = 'lidl' AND LEFT(" +
        label_sql + ", LENGTH(:label_key)) = :label_key))")
    # For both numbered and numberless candidates, reject legacy mixed
    # ownership. Only the strict Catalogus resolver above may establish a
    # cross-SKU or cross-store product identity.
    mixed_sql = """
        EXISTS (
            SELECT 1 FROM receipt_table_lines other_line
            JOIN receipt_tables other_receipt ON other_receipt.id=other_line.receipt_table_id
            JOIN raw_receipts other_raw ON other_raw.id=other_receipt.raw_receipt_id
                                        AND other_raw.household_id=other_receipt.household_id
            JOIN receipt_sources other_source ON other_source.id=other_raw.source_id
                                             AND other_source.household_id=other_receipt.household_id
            WHERE other_receipt.household_id=:household_id
              AND other_line.matched_article_id=rtl.matched_article_id
              AND other_source.type='retailer_api'
              AND (other_source.source_path<>:store
                   OR COALESCE(TRIM(other_line.external_article_code),'')<>:retailer_sku)
              AND LOWER(TRIM(COALESCE(other_line.article_match_status,''))) IN ('matched','product_matched')
              AND other_receipt.deleted_at IS NULL AND other_raw.deleted_at IS NULL
              AND other_raw.duplicate_of_raw_receipt_id IS NULL
              AND COALESCE(other_line.is_deleted,FALSE)=FALSE
        )
    """
    # Group identical persisted evidence before applying the bounded review.
    # Otherwise an unchanged SKU purchased >100 times is incorrectly rejected,
    # even though the 101 rows contain only one distinct proof tuple.
    rows = conn.execute(text(f"""
        SELECT rtl.matched_article_id, rtl.raw_label, rtl.corrected_raw_label,
               rtl.barcode, ha.global_product_id, {mixed_sql} AS mixed_identity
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
          AND {identity_sql}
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
    """), {"household_id": owner, "store": store, "retailer_sku": sku, "label_key": expected}).mappings().all()
    if len(rows) > 100:
        if evidence is not None:
            evidence["observed"] = True
        return None  # The bounded prefilter is incomplete; never infer uniqueness.
    if not sku:
        # SQL's Lidl prefix is only a bounded prefilter, never identity proof.
        rows = [row for row in rows if _receipt_label_key(store,
                row.get("corrected_raw_label") or row.get("raw_label")) == expected]
    if evidence is not None:
        # Distinguish an entirely new source identity from a stale/contradictory one.
        # Conflicting proof blocks creation rather than creating ghost IDs.
        evidence["observed"] = bool(rows)
    if not rows or len(rows) > 100:
        return None


    def compatible(row):
        label = _receipt_label_key(store, row.get("corrected_raw_label") or row.get("raw_label"))
        if label == expected:
            return True
        # A harmless name variation may reuse a PRIVATE household article
        # only; it is not permission to inherit a Catalogus identity.
        return bool(sku and not row.get("global_product_id") and
                    _private_numbered_label_key(label) == _private_numbered_label_key(expected))

    matching = [row for row in rows if compatible(row)]
    if not matching:
        # A different label under this SKU is not proof of the same product.
        # The approved physical purchase may get its OWN private identity.
        # Incomplete evidence (the query limit above) never permits this.
        if sku and evidence is not None:
            evidence["separate_variant"] = True
        return None

    # Only a syntactically valid EAN/GTIN may be compared as a barcode.
    expected_gtin = _checked_gtin_key(barcode)
    targets = {str(row["matched_article_id"]) for row in matching}
    if len(targets) != 1:
        return None
    # A legacy target with incompatible descriptions is still ambiguous.
    # Other distinct targets for other descriptions are not this identity.
    if any(str(row["matched_article_id"]) in targets and not compatible(row) for row in rows):
        return None
    observed_gtins = set()
    for row in matching:
        candidate_gtin = _checked_gtin_key(row.get("barcode"))
        if candidate_gtin:
            observed_gtins.add(candidate_gtin)
            if expected_gtin and candidate_gtin != expected_gtin:
                return None
    # A retailer may recycle an article number. Conflicting proven EANs
    # prohibit automatic reuse, even when the incoming line lacks an EAN.
    if len(observed_gtins) > 1:
        return None
    target = next(iter(targets))
    if any(row.get("mixed_identity") is not False for row in matching):
        # A mixed or unproven legacy identity cannot establish numberless
        # identity. Keep this fail-closed, including absent evidence.
        return None
    return target


def _catalog_receipt_label(store, name):
    from app.integrations.retailer_receipts.normalizer import clean_lidl_transaction_label

    return clean_lidl_transaction_label(name)[0] if store == "lidl" else name


def _confirmed_catalog_product_for_receipt(conn, *, store, sku, name, barcode):
    """Compatibility entry: Artikelbeheer's exact proof is resolved in Catalogus."""
    from app.services.catalog_identity_resolution_service import (
        resolve_strict_confirmed_receipt_identity,
    )
    # Retailer-specific payment-tail parsing stays in the receipt adapter.
    label = _catalog_receipt_label(store, name)
    return resolve_strict_confirmed_receipt_identity(
        conn, retailer_code=store, external_article_code=sku,
        receipt_text=label, gtin=barcode,
    )


def _transaction_catalog_product(conn, *, store, sku, name, barcode, proofs=None):
    """Reuse the exact same source tuple within one historical writer pass.

    Keys use the existing exact central tuple normalizers, not private
    household identity rules. Cache the resolved product or absence of proof,
    never a household ID. Never carry this cache into a new recognition pass,
    transaction, or request.
    """
    if proofs is None:
        return _confirmed_catalog_product_for_receipt(
            conn, store=store, sku=sku, name=name, barcode=barcode,
        )
    from app.services.external_article_product_link_service import (
        normalize_external_link_article_code, normalize_external_link_receipt_text,
    )
    key = (
        store,
        normalize_external_link_article_code(sku),
        normalize_external_link_receipt_text(_catalog_receipt_label(store, name)),
        str(barcode or ""),
    )
    if key not in proofs:
        proofs[key] = _confirmed_catalog_product_for_receipt(
            conn, store=store, sku=sku, name=name, barcode=barcode,
        )
    return proofs[key]


def resolve_stock_household_article(
    conn, *,
    main_module, household_id: str, line, store_provider_code: str,
    allow_new_receipt_article: bool = False,
    allow_historical_bootstrap: bool = False,
    transaction_receipt_identities: dict | None = None,
    transaction_catalog_proofs: dict | None = None,
    transaction_identity_locks: set[str] | None = None,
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
    if not global_id and (confirmed_sku or (household_id != "0" and str(store_provider_code or "").strip().lower() in {"ah", "jumbo", "lidl"})):
        global_id = _transaction_catalog_product(
            conn, store=str(store_provider_code or "").strip().lower(),
            sku=confirmed_sku, name=line.get("article_name_raw") or "",
            barcode=line.get("barcode"),
            proofs=transaction_catalog_proofs if allow_historical_bootstrap else None,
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
    digital_identity = household_id != "0" and store in {"ah", "jumbo", "lidl"}
    label_key = _receipt_label_key(store, line.get("article_name_raw"))
    private_label_key = _private_numbered_label_key(label_key) if retailer_sku else label_key
    cache_key = (store, retailer_sku, private_label_key)
    if digital_identity and label_key:
        if (allow_new_receipt_article or allow_historical_bootstrap) and (
            getattr(getattr(conn, "dialect", None), "name", None) == "postgresql"
        ):
            # Same transaction and lock domain as all other canonically
            # created household identities. No new writer or worker.
            lock_key = (f"household_store_sku:{household_id}:{store}:{retailer_sku}" if retailer_sku
                        else f"household_store_name:{household_id}:{store}:{label_key}")
            # Only the historical writer supplies this pass-local set. The
            # xact lock is already held until that transaction ends. Never
            # cache evidence, negative matches or locks across transactions.
            held = transaction_identity_locks if allow_historical_bootstrap else None
            if held is None or lock_key not in held:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                             {"key": lock_key})
                if held is not None:
                    held.add(lock_key)
        evidence = {}
        proof_reader = (find_proven_store_sku_household_article_id if retailer_sku
                        else _find_proven_store_receipt_article)
        proven = proof_reader(
            conn, household_id=household_id,
            store_provider_code=store,
            retailer_sku=retailer_sku,
            article_name=line.get("article_name_raw"),
            barcode=line.get("barcode"),
            evidence=evidence,
        )
        if proven:
            return selected_article(proven)
        if evidence.get("observed") and not evidence.get("separate_variant"):
            # Exact or equivalent identity conflicts, conflicting GTINs and
            # incomplete evidence remain fail-closed. A different description
            # without proof of equivalence may be booked separately below.
            return None
        # Multiple identical physical lines within the current approved batch
        # may not have their receipt links persisted yet. Reuse only identities
        # that this exact transaction created, never a caller-provided name match.
        cached = (transaction_receipt_identities or {}).get(cache_key)
        if cached:
            gtin = _checked_gtin_key(line.get("barcode"))
            if cached["label"] != private_label_key or (gtin and cached["gtin"] and gtin != cached["gtin"]):
                return None
            if gtin:
                cached["gtin"] = gtin
            return selected_article(cached["id"])

    # Store memory is keyed only by retailer/name/brand and does NOT prove a
    # retailer article number. A numbered source must resolve its own exact
    # SKU (or a confirmed Catalogus identity) before any household reuse.
    # Otherwise two distinct SKUs with the same label silently merge (2B).
    # For digital receipts the exact persisted blank-code tuple is required.
    # Preserve explicit memory only for legacy non-retailer/manual sources.
    if not retailer_sku and not digital_identity:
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

    if digital_identity:
        # Different stores and numbered/numberless identities stay separate,
        # even when another same-name row appears concurrently. The existing
        # canonical writer assigns the ID; receipt links persist the evidence.
        created = main_module.ensure_household_article(
            conn, household_id, name, force_distinct_identity=True,
        )
        if created and transaction_receipt_identities is not None:
            transaction_receipt_identities[cache_key] = {
                "id": created, "label": private_label_key, "gtin": _checked_gtin_key(line.get("barcode")),
            }
        return created

    # For non-retailer/manual sources preserve the existing explicit review guard.
    existing = conn.execute(text("""
        SELECT 1 FROM household_articles
        WHERE household_id = :household_id
          AND LOWER(TRIM(naam)) = LOWER(TRIM(:name))
        LIMIT 1
    """), {"household_id": household_id, "name": name}).first()
    if existing:
        # Previously confirmed manual memory may be reused above;
        # otherwise an unproved collision remains for review.
        return None
    return main_module.ensure_household_article(conn, household_id, name)


def read_mixed_receipt_article_repair_candidates(conn, *, household_id: str) -> list[dict]:
    """Read-only repair evidence, scoped to the caller's authorized household.

    Mixed identities require an explicit allocation of purchase/consumption
    history. Never split or relink a household article merely from its name.
    """
    if not household_id or str(household_id) == "0":
        raise ValueError("Huishouden ontbreekt")
    rows = conn.execute(text("""
        WITH source_identities AS (
            SELECT DISTINCT rtl.matched_article_id AS article_id,
                   rs.source_path AS retailer,
                   TRIM(COALESCE(rtl.external_article_code, '')) AS sku
            FROM receipt_table_lines rtl
            JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
            JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id
                                AND rr.household_id = rt.household_id
            JOIN receipt_sources rs ON rs.id = rr.source_id
                                    AND rs.household_id = rt.household_id
            JOIN household_articles ha ON ha.id = rtl.matched_article_id
                                      AND ha.household_id = rt.household_id
            WHERE rt.household_id = :household_id
              AND rs.type = 'retailer_api' AND rs.source_path IN ('ah','jumbo','lidl')
              AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
              AND rr.duplicate_of_raw_receipt_id IS NULL
              AND COALESCE(rtl.is_deleted, FALSE) = FALSE
              AND rtl.line_role = 'product' AND CAST(rtl.inventory_eligible AS INTEGER) = 1
              AND COALESCE(ha.status, 'active') = 'active'
        )
        SELECT si.article_id, COUNT(*) AS distinct_store_sku_count,
               (SELECT COUNT(*) FROM inventory_events ie
                WHERE ie.household_id = :household_id
                  AND ie.household_article_id = si.article_id) AS event_count,
               (SELECT COUNT(*) FROM inventory_events ie
                WHERE ie.household_id = :household_id
                  AND ie.household_article_id = si.article_id
                  AND ie.event_type <> 'purchase') AS other_event_count
        FROM source_identities si
        GROUP BY si.article_id
        HAVING COUNT(*) > 1
        ORDER BY si.article_id
    """), {"household_id": str(household_id)}).mappings().all()
    candidates = []
    for row in rows:
        item = dict(row)
        sources = conn.execute(text("""
            SELECT DISTINCT rs.source_path AS retailer,
                   rtl.external_article_code AS sku,
                   COALESCE(NULLIF(rtl.corrected_raw_label, ''), rtl.raw_label) AS label,
                   rtl.barcode, rtl.matched_global_product_id AS persisted_catalog_id,
                   ha.global_product_id AS household_catalog_id
            FROM receipt_table_lines rtl
            JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
            JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id AND rr.household_id = rt.household_id
            JOIN receipt_sources rs ON rs.id = rr.source_id AND rs.household_id = rt.household_id
            JOIN household_articles ha ON ha.id = rtl.matched_article_id AND ha.household_id = rt.household_id
            WHERE rt.household_id = :household_id AND rtl.matched_article_id = :article_id
              AND rs.type = 'retailer_api' AND rs.source_path IN ('ah','jumbo','lidl')
              AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
              AND rr.duplicate_of_raw_receipt_id IS NULL
              AND COALESCE(rtl.is_deleted, FALSE) = FALSE
              AND rtl.line_role = 'product' AND CAST(rtl.inventory_eligible AS INTEGER) = 1
            ORDER BY rs.source_path, rtl.external_article_code, label, rtl.barcode
        """), {"household_id": str(household_id), "article_id": str(row["article_id"])}).mappings().all()
        proof_cache = {}
        evidence = []
        for raw in sources:
            source = dict(raw)
            source["confirmed_catalog_id"] = _transaction_catalog_product(
                conn, store=source["retailer"], sku=source["sku"],
                name=source["label"], barcode=source["barcode"], proofs=proof_cache,
            )
            evidence.append(source)
        item["sources"] = evidence
        proven = {source["confirmed_catalog_id"] for source in evidence}
        common = bool(evidence and None not in proven and len(proven) == 1
                      and all(source["household_catalog_id"] == source["confirmed_catalog_id"]
                              for source in evidence))
        item["repair_status"] = ("common_catalog_proven" if common else "allocation_review_required")
        candidates.append(item)
    return candidates

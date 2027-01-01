"""Read-only platform overviews of receipt articles and their central Catalogus status.

Uses the existing central link projection, never household product references or
the legacy candidate listing (which can promote candidates during a read).
"""
from __future__ import annotations

from contextlib import nullcontext
import logging
import re
import unicodedata
from time import perf_counter

from sqlalchemy import bindparam, inspect, text

from app.db import engine
from app.services.external_article_ui_projection import project_central_link_truth
from app.services.external_article_product_link_service import (
    normalize_external_link_retailer_code,
    normalize_external_link_receipt_text,
    normalize_external_link_article_code,
    get_pending_classification_external_article_link,
)
from app.services.external_product_candidate_store import _m2c2h5_purchase_import_placeholder
from app.services.external_receipt_item_projection import _receipt_table_line_placeholder
from app.services.gtin_validation_service import is_valid_gtin
from app.services.barcode_scope_service import classify_barcode_scope
from app.services.catalog_retailer_identity_keys import canonical_catalog_retailer
from app.receipt_ingestion.spaarzegels_terms import is_spaarzegels_flow_excluded


def _overview_retailer_code(value):
    return canonical_catalog_retailer(value)


def _ed2_manual_barcode_identity(retailer_code, receipt_text, article_code):
    """Use precisely the server's store/receipt/code identity for lookup.

    The ED2 presentation may call Albert Heijn 'ah', whereas a confirmed
    manual barcode is stored using the canonical source's original chain name.
    Do not rely on a browser-generated key or a receipt name alone.
    """
    return (
        _overview_retailer_code(retailer_code),
        normalize_external_link_receipt_text(receipt_text),
        normalize_external_link_article_code(article_code),
    )


def _manual_ed2_barcode_lookup(conn) -> dict[tuple[str, str, str], str]:
    # Old databases without the new migration still support the overview.
    if not inspect(conn).has_table("ed2_manual_barcodes"):
        return {}
    rows = conn.execute(text("""
        SELECT retailer_code, receipt_text_normalized, external_article_code, gtin
        FROM ed2_manual_barcodes
    """)).mappings()
    codes = {}
    for row in rows:
        key = _ed2_manual_barcode_identity(
            row["retailer_code"], row["receipt_text_normalized"],
            row["external_article_code"],
        )
        code = str(row["gtin"] or "")
        if is_valid_gtin(code):
            codes[key] = code
    return codes




def _saved_ed2_catalog_evidence(conn) -> dict[tuple[str, str, str], dict]:
    """Read-only source evidence for each exact retailer+receipt+article code.

    Saved evidence predates Catalogus materialisation. Neither an unchecked
    GTIN nor a product name is enough to claim a central product. Aliased
    retailer duplicates with different facts always require manual review.
    """
    inspector = inspect(conn)
    if not inspector.has_table("ed2_manual_barcodes"):
        return {}
    get_columns = getattr(inspector, "get_columns", None)
    if not callable(get_columns):
        return {}
    required = {"retailer_code", "receipt_text_normalized", "external_article_code",
                "gtin", "barcode_scope", "global_product_id", "confirmed_by",
                "confirmed_at"}
    if not required.issubset({c["name"] for c in get_columns("ed2_manual_barcodes")}):
        return {}
    rows = conn.execute(text("""
        SELECT m.retailer_code, m.receipt_text_normalized,
               m.external_article_code, m.gtin, m.barcode_scope,
               m.global_product_id, m.confirmed_by, m.confirmed_at,
               gp.status AS catalog_status
          FROM ed2_manual_barcodes m
          LEFT JOIN global_products gp ON gp.id = m.global_product_id
    """)).mappings()
    states = {}
    for row in rows:
        key = _ed2_manual_barcode_identity(row["retailer_code"],
                                          row["receipt_text_normalized"],
                                          row["external_article_code"])
        barcode = str(row["gtin"] or "").strip()
        product_id = str(row["global_product_id"] or "").strip()
        scope = str(row["barcode_scope"] or "").strip()
        if not is_valid_gtin(barcode):
            state = "review"
        elif not product_id:
            # Legacy "save" already was the PO's identification proof.
            state = "saved_only"
        elif (str(row["catalog_status"] or "").lower() != "active"
              or not str(row["confirmed_by"] or "").strip()
              or row["confirmed_at"] is None
              or scope != classify_barcode_scope(barcode)["scope"]):
            state = "review"
        else:
            state = "catalog_linked"
        candidate = {
            "state": state, "barcode": barcode,
            "catalog_product_id": product_id if state == "catalog_linked" else "",
        }
        old = states.get(key)
        if old is None:
            states[key] = candidate
        elif old != candidate:
            # Remain fail-closed even if another alias repeats a valid row.
            states[key] = {"state": "review", "barcode": "",
                           "catalog_product_id": ""}
    return states

def _confirmed_barcode_free_family_lookup(conn):
    """One read-only projection of explicitly approved exact receipt tuples."""
    if not inspect(conn).has_table("ed2_receipt_family_links"):
        return {}
    claims = {}
    rows = conn.execute(text("""
        SELECT f.retailer_code, f.receipt_text_normalized, f.external_article_code,
               f.global_product_id, gp.name AS catalog_name
        FROM ed2_receipt_family_links f
        JOIN global_products gp ON gp.id = f.global_product_id AND gp.status='active'
    """)).mappings()
    for row in rows:
        key = _ed2_manual_barcode_identity(
            row["retailer_code"], row["receipt_text_normalized"],
            row["external_article_code"],
        )
        claim = {"product_id": str(row["global_product_id"]),
                 "product_name": str(row["catalog_name"])}
        if key in claims and claims[key] != claim:
            claims[key] = {"conflict": True}
        else:
            claims[key] = claim
    return claims


def _removed_ed2_keys(conn) -> set[tuple[str, str, str]]:
    """Hide confirmed removals from the platform overview, not from their receipts."""
    if not inspect(conn).has_table("ed2_removed_articles"):
        return set()
    rows = conn.execute(text("""
        SELECT retailer_code, receipt_text, external_article_code
        FROM ed2_removed_articles
    """)).mappings()
    return {
        (str(row["retailer_code"]), str(row["receipt_text"]),
         str(row["external_article_code"]))
        for row in rows
    }


def _central_link_keys(conn):
    """One read-only lookup for candidate central identities.

    Only skip per-row resolution when absence can be proven. Unknown schemas
    use the authoritative existing per-row path without optimisation.
    """
    if not inspect(conn).has_table("external_article_product_links"):
        return None
    rows = conn.execute(text("""
        SELECT retailer_code, receipt_text_normalized, external_article_code
        FROM external_article_product_links
        WHERE status IN ('confirmed', 'classification_pending')
    """)).mappings()
    codes, labels = set(), set()
    for row in rows:
        retailer = _overview_retailer_code(row["retailer_code"])
        code = normalize_external_link_article_code(row["external_article_code"])
        label = normalize_external_link_receipt_text(row["receipt_text_normalized"])
        if code:
            codes.add((retailer, code))
        if label:
            labels.add((retailer, label))
    return codes, labels


def _pending_review_claims(conn):
    """Expose staged claims for review, not as operational identity evidence."""
    if not inspect(conn).has_table("external_article_product_links"):
        return {}, set()
    rows = conn.execute(text("""
        SELECT l.id, l.retailer_code, l.receipt_text_normalized,
               l.external_article_code, l.global_product_id, l.confirmed_by,
               gp.name AS global_product_name, gp.primary_gtin
        FROM external_article_product_links l
        LEFT JOIN global_products gp ON gp.id = l.global_product_id
        WHERE l.status = 'classification_pending'
    """)).mappings()
    exact, numbers = {}, set()
    for row in rows:
        key = _ed2_manual_barcode_identity(
            row["retailer_code"], row["receipt_text_normalized"], row["external_article_code"])
        exact.setdefault(key, []).append(dict(row))
        if key[2]:
            numbers.add((key[0], key[2]))
    return exact, numbers


def _requires_central_resolution(source, keys) -> bool:
    """Keep the authoritative resolver for any possible link or GTIN fallback."""
    if keys is None:
        return True
    retailer = _overview_retailer_code(source.get("retailer_code"))
    code = normalize_external_link_article_code(source.get("external_article_code"))
    label = normalize_external_link_receipt_text(source.get("receipt_line_text"))
    codes, labels = keys
    if (retailer, code) in codes or (retailer, label) in labels:
        return True
    # Existing projection can discover a Catalogus product by a validated
    # GTIN even without an explicit external link; never bypass that path.
    possible_gtins = [source.get(field) for field in (
        "gtin", "ean", "barcode", "primary_gtin", "linked_gtin",
    )]
    for candidate in source.get("candidates") or ():
        if isinstance(candidate, dict):
            possible_gtins.extend(candidate.get(field) for field in (
                "gtin", "ean", "barcode",
            ))
    return any(
        is_valid_gtin("".join(character for character in str(value or "")
                              if character.isdigit()))
        for value in possible_gtins
    )


# Shared canonical receipt article source for overview and product statistics.
_RECEIPT_RETAILER = "COALESCE(NULLIF(rt.store_chain, ''), rt.store_name, '')"
_RECEIPT_LABEL = "COALESCE(NULLIF(rtl.corrected_raw_label, ''), NULLIF(rtl.normalized_label, ''), NULLIF(rtl.raw_label, ''), '')"
_RECEIPT_ARTICLE_SOURCE = """
FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
        JOIN raw_receipts rr ON rr.id = rt.raw_receipt_id
        WHERE COALESCE(rtl.is_deleted, FALSE) = FALSE
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND COALESCE(rt.workflow_state, 'active') NOT IN ('removed_reimport_allowed', 'removed')
          AND rtl.line_role = 'product' AND CAST(rtl.inventory_eligible AS INTEGER) = 1
"""
_RECEIPT_ARTICLE_REF_PREFIX = "receipt-table-line:"


def _source_articles(conn):
    # No LIMIT: filtering and UI pagination must cover the complete source set.
    purchases = conn.execute(text("""
        SELECT pil.id AS purchase_import_line_id, pib.raw_payload AS batch_raw_payload,
               pil.external_article_code, pil.article_name_raw, pil.brand_raw,
               pil.quantity_raw, pil.unit_raw
        FROM purchase_import_lines pil
        LEFT JOIN purchase_import_batches pib ON pib.id = pil.batch_id
        WHERE COALESCE(pib.source_type, '') <> 'receipt'
          AND COALESCE(pil.external_line_ref, '') NOT LIKE 'receipt-line:%'
        ORDER BY pil.created_at DESC, pil.id ASC
    """)).mappings()
    for row in purchases:
        item = _m2c2h5_purchase_import_placeholder(dict(row))
        item["external_article_code"] = row["external_article_code"]
        # The source projection does not establish a GTIN from a store code.
        item["gtin"] = ""
        if not is_spaarzegels_flow_excluded(item):
            yield item

    # Receipt-derived Uitpakken/import rows are copies, not another source of
    # product truth. Read their canonical receipt once below, with its current
    # business role and lifecycle. Stale copies must not reintroduce deposits,
    # loyalty, deleted details or deleted receipts into the article overview.
    receipts = conn.execute(text(f"""
        SELECT rtl.id AS receipt_line_id,
               {_RECEIPT_RETAILER} AS retailer_code,
               {_RECEIPT_LABEL} AS receipt_line_text,
               rtl.external_article_code AS retailer_article_number,
               rtl.barcode AS source_gtin,
               TRIM(COALESCE(CAST(rtl.quantity AS TEXT), '') || ' ' || COALESCE(rtl.unit, '')) AS quantity_label
        {_RECEIPT_ARTICLE_SOURCE}
        ORDER BY rt.created_at DESC, rtl.line_index ASC, rtl.id ASC
    """)).mappings()
    for row in receipts:
        item = _receipt_table_line_placeholder(dict(row))
        item["external_article_code"] = row["retailer_article_number"]
        # The legacy placeholder fills gtin from retailer_article_number.
        # Use ONLY the canonical barcode field as GTIN evidence.
        item["gtin"] = str(row["source_gtin"] or "")
        if not is_spaarzegels_flow_excluded(item):
            yield item



def list_article_purchase_context(article_references: list[str], *, conn=None) -> dict:
    """Read selected product research hints, not individual receipt histories.

    Exact retailer, original article number (including missing number) and
    displayed product label select one coherent, deterministic observation.
    The same product has the same result regardless of which source reference
    was selected. No household count, identifier, or consent flag is involved.
    The SQL returns only the existing selection reference and allowed product
    facts; the source observation's receipt/household/time-of-day is absent.
    """
    refs = {
        ref[len(_RECEIPT_ARTICLE_REF_PREFIX):]
        for ref in article_references
        if ref.startswith(_RECEIPT_ARTICLE_REF_PREFIX) and len(ref) > len(_RECEIPT_ARTICLE_REF_PREFIX)
    }
    if not refs:
        return {}
    # The receipt parsers also store counted units with no unit designation.
    # A recorded price for a positive integral count is a sale-unit price;
    # never divide line totals or infer a price for an uncertain weight unit.
    counted_unit = """rtl.quantity > 0 AND FLOOR(rtl.quantity) = rtl.quantity
                   AND LOWER(TRIM(COALESCE(rtl.unit, ''))) IN
                       ('', 'stuk', 'st', 'stuks', 'pcs', 'pc', 'piece', 'pieces')"""
    statement = text(f"""
        WITH eligible AS (
            SELECT rtl.id AS source_id,
                   LOWER(TRIM({_RECEIPT_RETAILER})) AS retailer,
                   TRIM(COALESCE(rtl.external_article_code, '')) AS article_number,
                   TRIM({_RECEIPT_LABEL}) AS product_label,
                   SUBSTR(CAST(rt.purchase_at AS TEXT), 1, 7) AS purchase_month,
                   CASE WHEN rt.currency = 'EUR' AND {counted_unit} AND rtl.unit_price > 0
                        THEN rtl.unit_price ELSE NULL END AS unit_price,
                   CASE WHEN rt.currency = 'EUR' AND {counted_unit} AND rtl.quantity = 1
                        THEN rtl.discount_amount ELSE NULL END AS article_discount,
                   CASE WHEN TRIM(rtl.raw_label) = TRIM({_RECEIPT_LABEL})
                        THEN TRIM(rtl.raw_label) ELSE NULL END AS original_label
            {_RECEIPT_ARTICLE_SOURCE}
              AND rt.household_id = rr.household_id
        ), selected AS (
            SELECT source_id, retailer, article_number, product_label
            FROM eligible
            WHERE source_id IN :source_ids
              AND retailer <> '' AND product_label <> ''
        ), selected_keys AS (
            SELECT DISTINCT retailer, article_number, product_label FROM selected
        ), observations AS (
            SELECT DISTINCT e.retailer, e.article_number, e.product_label,
                   e.purchase_month, e.unit_price, e.article_discount, e.original_label
            FROM eligible e
            JOIN selected_keys k
              ON e.retailer = k.retailer AND e.article_number = k.article_number
             AND e.product_label = k.product_label
            WHERE e.purchase_month IS NOT NULL OR e.unit_price IS NOT NULL
               OR e.article_discount IS NOT NULL OR e.original_label IS NOT NULL
        ), ranked AS (
            SELECT observations.*, ROW_NUMBER() OVER (
                PARTITION BY retailer, article_number, product_label
                ORDER BY CASE WHEN purchase_month IS NOT NULL AND unit_price IS NOT NULL THEN 0
                              WHEN unit_price IS NOT NULL THEN 1 ELSE 2 END,
                         purchase_month DESC NULLS LAST,
                         CASE WHEN article_discount IS NOT NULL THEN 0 ELSE 1 END,
                         CASE WHEN original_label IS NOT NULL THEN 0 ELSE 1 END,
                         unit_price NULLS LAST, article_discount NULLS LAST, original_label NULLS LAST
            ) AS position
            FROM observations
        )
        SELECT s.source_id, s.retailer, s.product_label,
               r.purchase_month, r.unit_price, r.article_discount, r.original_label
        FROM selected s
        JOIN ranked r ON r.retailer = s.retailer AND r.article_number = s.article_number
                     AND r.product_label = s.product_label AND r.position = 1
    """).bindparams(bindparam("source_ids", expanding=True))
    with (engine.connect() if conn is None else nullcontext(conn)) as connection:
        rows = connection.execute(statement, {"source_ids": sorted(refs)}).mappings()
        return {
            _RECEIPT_ARTICLE_REF_PREFIX + str(row["source_id"]): {
                "purchase_month": row["purchase_month"] or "",
                "unit_price": str(row["unit_price"]) if row["unit_price"] is not None else "",
                "article_discount": str(row["article_discount"]) if row["article_discount"] is not None else "",
                "original_receipt_label": row["original_label"] or "",
            }
            for row in rows
            if not is_spaarzegels_flow_excluded({
                "retailer_code": row["retailer"], "receipt_line_text": row["product_label"],
            })
        }


def list_articles_without_catalog_barcode() -> dict:
    items = []
    seen = set()
    with engine.connect() as conn:
        for source in _source_articles(conn):
            if not str(source.get("receipt_line_text") or "").strip():
                continue
            # Presentation-only grouping requested by the PO. Exact displayed
            # spelling, including case/inner spaces/accents; never product identity.
            key = (
                _overview_retailer_code(source.get("retailer_code")),
                source["receipt_line_text"],
            )
            if key in seen:
                continue
            projected = project_central_link_truth(conn, source)
            if projected.get("central_link_active") is True and is_valid_gtin(
                str(projected.get("linked_gtin") or "")
            ):
                continue
            # This article has a verified Catalogus GTIN but is waiting for a
            # real GS1 Brick. It no longer belongs in the barcode-to-find list.
            # Pending is never projected as an operational confirmed link.
            if get_pending_classification_external_article_link(
                conn,
                retailer_code=source.get("retailer_code"),
                receipt_text=source.get("receipt_line_text"),
                external_article_code=source.get("external_article_code"),
            ):
                continue
            seen.add(key)
            items.append({
                "id": source["receipt_item_id"],
                "receipt_line_text": source["receipt_line_text"],
                "retailer_code": key[0],
                "receipt_article_number": str(source.get("external_article_code") or ""),
                "quantity_label": str(source.get("quantity_label") or ""),
            })
    return {"items": items, "total": len(items)}



def _first_page_name_sort_key(row):
    """Stable Dutch-style numeric ordering for the initial displayed names."""
    name = unicodedata.normalize("NFKD", str(row.get("receipt_line_text") or "").strip().casefold())
    name = "".join(character for character in name if not unicodedata.combining(character))
    return tuple(
        (0, int(token)) if token.isdecimal() else (1, token)
        for token in re.split(r"(\d+)", name) if token
    )


def list_external_articles_first_preview(*, limit: int = 10, conn=None) -> dict:
    """Return the first fully resolved ED2 records; defer global filters/counts.

    Source-identity grouping remains global and exact; only the selected rows
    undergo central Catalogus/GTIN projection. Data is never written.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ValueError("Eerste pagina: maximaal tien artikelen.")
    with (engine.connect() if conn is None else nullcontext(conn)) as connection:
        removed = _removed_ed2_keys(connection)
        unique = {}
        for source in _source_articles(connection):
            label = str(source.get("receipt_line_text") or "")
            if not label.strip() or is_spaarzegels_flow_excluded(source):
                continue
            key = (
                _overview_retailer_code(source.get("retailer_code")),
                label,
                str(source.get("external_article_code") or ""),
            )
            if key not in removed and key not in unique:
                unique[key] = source
        first_sources = sorted(unique.values(), key=_first_page_name_sort_key)[:limit]
        projected = list_all_external_articles(conn=connection, source_rows=first_sources)
    return {
        "items": projected["items"],
        "total": len(unique),
        "first_page_ready": True,
        "all_articles_ready": False,
    }


def list_all_external_articles(*, conn=None, source_rows=None, on_progress=None) -> dict:
    """Platformoverzicht van alle unieke bronartikelen, inclusief Cataloguskoppelingen.

    Een bonartikelnummer is geen GTIN. De Art.code-kolom is uitsluitend een
    gevalideerde Catalogus-GTIN; generieke koppelingen blijven zonder barcode.
    """
    items = []
    seen = set()
    counts = {"unlinked": 0, "classification_pending": 0, "linked": 0}
    started = perf_counter()
    skipped = 0
    resolved = 0
    with (engine.connect() if conn is None else nullcontext(conn)) as conn:
        manual_barcodes = _manual_ed2_barcode_lookup(conn)
        saved_evidence = _saved_ed2_catalog_evidence(conn)
        family_evidence = _confirmed_barcode_free_family_lookup(conn)
        central_keys = _central_link_keys(conn)
        pending_claims, pending_numbers = _pending_review_claims(conn)
        setup_done = perf_counter()
        removed_keys = _removed_ed2_keys(conn)
        source_iterator = _source_articles(conn) if source_rows is None else source_rows
        total_to_check = None
        if on_progress is not None:
            # Only count distinct, eligible receipt identities, exactly as the
            # projection below does. No progress estimate or inferred total.
            unique_sources = []
            source_keys = set()
            for source in source_iterator:
                label = str(source.get("receipt_line_text") or "")
                if not label.strip() or is_spaarzegels_flow_excluded(source):
                    continue
                key = (_overview_retailer_code(source.get("retailer_code")),
                       label, str(source.get("external_article_code") or ""))
                if key in source_keys or key in removed_keys:
                    continue
                source_keys.add(key)
                unique_sources.append(source)
            total_to_check = len(unique_sources)
            source_iterator = unique_sources
            on_progress(0, total_to_check)
        for source in source_iterator:
            receipt_text = str(source.get("receipt_line_text") or "")
            if not receipt_text.strip() or is_spaarzegels_flow_excluded(source):
                continue
            retailer = _overview_retailer_code(source.get("retailer_code"))
            article_number = str(source.get("external_article_code") or "")
            # Presentatiegroepering; afzonderlijke boncodes kunnen verschillende
            # centrale koppelingen hebben en mogen niet worden samengevoegd.
            key = (retailer, receipt_text, article_number)
            if key in seen or key in removed_keys:
                continue
            exact_key = _ed2_manual_barcode_identity(
                source.get("retailer_code"), receipt_text, article_number)
            evidence = saved_evidence.get(exact_key, {})
            family = family_evidence.get(exact_key, {})
            # The legacy link/GTIN prefilter cannot exclude an exact, confirmed
            # tuple from either existing ED2 authority. Reuse the prefetched
            # evidence to reach the central resolver, not to fabricate a link.
            needs_resolution = (
                evidence.get("state") == "catalog_linked"
                or bool(not evidence and family.get("product_id") and not family.get("conflict"))
                or _requires_central_resolution(source, central_keys)
            )
            if needs_resolution:
                resolved += 1
                projected = project_central_link_truth(conn, source)
            else:
                skipped += 1
                projected = {}
            projected_link = projected.get("central_external_article_product_link") or {}
            # The operational lookup may return a confirmed store-number
            # link belonging to another original receipt label. That is not
            # exact source confirmation for this digital receipt in ED2.
            # Do not change the shared operational resolver or suppress an
            # existing exact saved-barcode/family claim or staged review.
            unconfirmed_tuple = bool(
                source.get("receipt_item_type") == "receipt_table_line"
                and retailer in {"ah", "jumbo", "lidl"} and exact_key[2]
                and projected.get("central_link_active") is True
                and projected_link.get("status") == "confirmed"
                and projected_link.get("external_article_code") == exact_key[2]
                and "receipt_text_normalized" in projected_link
                and projected_link["receipt_text_normalized"] != exact_key[1]
                and not evidence and not family
            )
            if unconfirmed_tuple:
                # The other label's product, barcode and unlink ID belong
                # only to that other source. Keep this source visible.
                projected = {}
            if projected.get("central_link_active") is True:
                central_link = projected.get("central_external_article_product_link") or {}
                # Identity can be proven while the independent GS1/CBS
                # classification is still pending. Do not report this as
                # classified merely because its retailer code now resolves.
                status = ("classification_pending"
                          if central_link.get("status") == "classification_pending"
                          else "linked")
                linked_gtin = str(projected.get("linked_gtin") or "")
                article_code = linked_gtin if is_valid_gtin(linked_gtin) else ""
            else:
                pending = get_pending_classification_external_article_link(
                    conn,
                    retailer_code=source.get("retailer_code"),
                    receipt_text=receipt_text,
                    external_article_code=article_number,
                ) if needs_resolution else None
                status = "classification_pending" if pending else "unlinked"
                pending_gtin = str((pending or {}).get("primary_gtin") or "")
                article_code = pending_gtin if is_valid_gtin(pending_gtin) else ""
                central_link = pending or {}
            raw_pending = pending_claims.get(exact_key, [])
            # The operational resolver can omit incomplete or contradictory
            # staged products. The explicit OFF review/unlink route must still
            # see a uniquely stored pending relation for this exact source.
            hidden_pending = status == "unlinked" and len(raw_pending) == 1
            if hidden_pending:
                central_link = {**raw_pending[0], "status": "classification_pending"}
                status = "classification_pending"
                # Raw staging data is not a validated barcode or match witness.
            identity_status = evidence.get("state") or (
                "catalog_linked" if status == "linked"
                and central_link.get("global_product_id") else "not_identified"
            )
            if family:
                if family.get("conflict") or (identity_status == "catalog_linked"
                    and family.get("product_id") != str(central_link.get("global_product_id") or evidence.get("catalog_product_id") or "")):
                    identity_status = "review"
                elif identity_status == "not_identified":
                    identity_status = "catalog_linked"
            if identity_status == "saved_only" and status == "linked":
                identity_status = "catalog_linked"
            # A staged central link can be projected to other receipt labels
            # sharing a store number. It is not exact receipt confirmation.
            # Preserve the product, GTIN and classification action, but never
            # offer the pending link as a confirmed receipt matching witness.
            pending_review = status == "classification_pending"
            hidden_number_claim = (identity_status == "not_identified"
                                   and (exact_key[0], exact_key[2]) in pending_numbers)
            pending_conflict_review = bool(raw_pending and not pending_review) or hidden_number_claim
            source_barcode_requires_review = bool(unconfirmed_tuple and source.get("gtin"))
            if pending_review or pending_conflict_review or source_barcode_requires_review:
                identity_status = "review"
            identity_labels = {
                "not_identified": "Nog identificeren",
                "saved_only": "Barcode bewaard - Catalogus herstellen",
                "catalog_linked": "Catalogus gekoppeld",
                "review": "Identificatie controleren",
            }
            seen.add(key)
            counts[status] += 1
            items.append({
                "id": source["receipt_item_id"],
                "receipt_line_text": receipt_text,
                "retailer_code": retailer,
                "receipt_article_number": article_number,
                "quantity_label": str(source.get("quantity_label") or ""),
                # Only the server-resolved confirmed/staged/fallback identity is
                # eligible for coordinated Catalogus soft-deletion.
                "catalog_product_id": "" if hidden_pending else str(
                    central_link.get("global_product_id")
                    or projected.get("central_global_product_id") or ""
                ),
                "article_code": article_code,
                # An explicit user-entered barcode is evidence, not a
                # confirmed Catalogus product identity or a GS1 status.
                # Preserve and expose historical manual evidence even when a
                # verified Catalogus link is pending. A different manual GTIN
                # must be visible for review, never silently hidden or applied.
                "manual_barcode": manual_barcodes.get(
                    _ed2_manual_barcode_identity(
                        source.get("retailer_code"), receipt_text, article_number,
                    ), ""
                ),
                "catalog_product_name": str(
                    central_link.get("global_product_name") or family.get("product_name") or ""
                ),
                "barcode_free_catalog_link": bool(family.get("product_id")
                                                   and identity_status == "catalog_linked"),
                "link_status": status,
                "identity_status": identity_status,
                "identity_status_label": identity_labels[identity_status],
                **({"same_sku_unconfirmed_tuple": True} if unconfirmed_tuple else {}),
                "workqueue_review_reason": (
                    "De bronbarcode moet afzonderlijk worden gecontroleerd; het winkelartikelnummer "
                    "is alleen voor een andere bonnaam bevestigd."
                    if source_barcode_requires_review else
                    "Er bestaat een wachtende koppeling voor dit bonartikel of winkelartikelnummer. "
                    "Controleer de bestaande registratie voordat je matcht."
                    if hidden_pending or pending_conflict_review else (
                        "De Cataloguskoppeling wacht op classificatie; deze bonartikelidentiteit "
                        "is nog niet definitief bevestigd voor Matchen."
                        if pending_review else ""
                    )
                ),
                "identity_repairable": identity_status == "saved_only",
                "identity_catalog_product_id": evidence.get("catalog_product_id")
                    or (family.get("product_id") if identity_status == "catalog_linked" else "") or "",
                "is_generic_catalog_link": bool(projected.get("is_generic_catalog_link")),
                "pending_global_product_id": str(central_link.get("global_product_id") or "")
                if status == "classification_pending" and not hidden_pending and str(central_link.get("confirmed_by") or "")
                in {"external_databases_off_pending_gpc", "external_databases_off_pending_gpc_brand_override"} else "",
                # Alleen expliciete OFF-koppelingen mogen vanuit ED2 worden
                # ontkoppeld. Een GTIN-fallback of generieke Cataloguskoppeling
                # geeft geen verwijderbevoegdheid.
                "off_link_id": str(central_link.get("id") or "") if str(
                    central_link.get("confirmed_by") or "") in {
                    "external_databases_off_link", "external_databases_off_manual_link",
                    "external_databases_off_pending_gpc",
                    "external_databases_off_pending_gpc_brand_override",
                    "external_databases_off_manual_brand_override",
                    "external_databases_off_brand_override",
                } and status != "unlinked" else "",
            })
            if on_progress is not None:
                on_progress(len(items), total_to_check)
    # A stable read-only explanation on each affected article. Keep the
    # normal overview path authoritative and avoid a second database scan.
    from app.services.proven_exact_receipt_name_service import (
        confirmed_product_variant_review_reasons, same_sku_variant_review_reasons,
    )
    review_reasons = confirmed_product_variant_review_reasons(items)
    variant_matches, variant_identification = same_sku_variant_review_reasons(items)
    for item in items:
        item_id = str(item["id"])
        if item.get("same_sku_unconfirmed_tuple"):
            # A broader name-based suggestion must not bypass the exact
            # same-number variant review and its selected-target guard.
            item["automatic_match_review_reason"] = variant_matches.get(item_id, "")
            item["same_sku_variant_review_reason"] = variant_identification.get(item_id, "") or (
                "Winkelartikelnummer is voor een andere bonnaam bevestigd; controleer de exacte bronidentiteit."
                if not item["automatic_match_review_reason"] else ""
            )
        else:
            item["automatic_match_review_reason"] = review_reasons.get(item_id) or variant_matches.get(item_id, "")
            item["same_sku_variant_review_reason"] = variant_identification.get(item_id, "")

    elapsed_ms = (perf_counter() - started) * 1000
    if elapsed_ms >= 250:
        logging.getLogger("uvicorn.error").info(
            "ed2_overview_timing total_ms=%.1f setup_ms=%.1f "
            "total=%d resolved=%d skipped=%d",
            elapsed_ms, (setup_done - started) * 1000,
            len(items), resolved, skipped,
        )
    return {"items": items, "total": len(items), "counts": counts}

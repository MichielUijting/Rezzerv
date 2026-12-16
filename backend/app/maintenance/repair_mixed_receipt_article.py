"""Operator-only split for fully attributable, locationless purchase histories.

The narrow two-SKU case intentionally refuses historical baselines, consumption,
manual choices, ambiguous references and any confirmed Catalogus relationship.
Default is a read-only preview; applying requires its exact digest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from decimal import Decimal

from sqlalchemy import text

from app.services.canonical_inventory_identity_service import (
    apply_inventory_purchase_by_identity, bind_receipt_purchase_event,
    get_inventory_total_by_household_article,
)
from app.services.historical_household_duplicate_repair import (
    _contains_unknown_refs, _unknown_reference_columns, _no_manual_markers, _no_override,
)
from app.services.receipt_stock_review_service import (
    checked_stock_quantity, _confirmed_catalog_product_for_receipt,
)
from app.services.temporal_inventory_service import reconcile_inventory_total


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate_allocation(lines, events, stock):
    """No estimated allocation: every unit and purchase must have one source."""
    require(len(lines) == len(events) == 2, "Precies twee bewezen aankopen vereist")
    require(len({row["retailer"] for row in lines}) == 1, "Verschillende winkels")
    require(len({row["sku"] for row in lines}) == 2 and all(row["sku"] for row in lines),
            "Twee verschillende bekende winkelcodes vereist")
    require(all(not row.get("barcode") and not row.get("confirmed_catalog_id") for row in lines),
            "Bewezen Catalogus- of barcode-identiteit vereist afzonderlijke beoordeling")
    by_id = {row["id"]: row for row in events}
    require(len(by_id) == 2 and {row["event_id"] for row in lines} == set(by_id),
            "Aankoopbron niet uniek")
    for row in lines:
        event = by_id[row["event_id"]]
        qty = checked_stock_quantity(row["quantity_raw"], row["unit_raw"])
        require(qty == 1 and checked_stock_quantity(row["receipt_quantity"], row["receipt_unit"]) == qty,
                "Hoeveelheid niet exact een fysieke eenheid")
        require(event["event_type"] == "purchase" and event["source"] == "store_import"
                and event["article_number"] == row["sku"] and Decimal(str(event["quantity"])) == qty
                and event["location_id"] is None
                and event["source_reference"] == row["source_reference"]
                and event["source_line_id"] == row["line_id"],
                "Aankoopbeweging niet exact aan bron gekoppeld; voer metadataherstel eerst uit")
        require(event["price"] is not None and row["line_price_raw"] is not None
                and Decimal(str(event["price"])) == Decimal(str(row["line_price_raw"])),
                "Aankoopprijs niet eenduidig")
    require(len(stock) == 1 and stock[0]["status"] == "active"
            and stock[0]["space_id"] is None and stock[0]["sublocation_id"] is None
            and Decimal(str(stock[0]["aantal"])) == 2, "Voorraad niet volledig toerekenbaar")


def _rows(conn, sql, params):
    return [dict(row) for row in conn.execute(text(sql), params).mappings().all()]


def plan(conn, *, household_id, article_id, keep_sku):
    owner = str(household_id).strip()
    require(owner and owner != "0", "Gewoon huishouden verplicht")
    p = {"owner": owner, "article": article_id}
    articles = _rows(conn, """
        SELECT ha.*, gp.primary_gtin AS catalog_gtin FROM household_articles ha
        LEFT JOIN global_products gp ON gp.id=ha.global_product_id
        WHERE ha.household_id=:owner AND ha.id=:article AND ha.status='active'
    """, p)
    require(len(articles) == 1, "Actief huishoudartikel ontbreekt")
    article = articles[0]
    require(not any(article.get(k) is not None and article.get(k) != "" for k in (
        "custom_name", "article_group_id", "min_stock", "ideal_stock", "favorite_store",
    )) and article.get("default_inventory_handling") == "STOCK", "Handmatige artikelkeuze of instelling")
    require(not article.get("barcode") or (
        article.get("global_product_id") and article["barcode"] == article.get("catalog_gtin")
    ), "Barcode niet herleidbaar tot bestaande Cataloguskoppeling")
    require(_no_manual_markers(conn, article_id) and _no_override(conn, owner, article_id),
            "Handmatige instelling, classificatie of notitie")
    require(not _contains_unknown_refs(conn, article_id, _unknown_reference_columns(conn)),
            "Onbekende artikelverwijzing")
    for table in ("household_historical_auto_stock_baselines", "household_historical_purchase_cadences"):
        require(not _rows(conn, f"SELECT * FROM {table} WHERE household_id=:owner AND household_article_id=:article", p),
                "Historische voorraad of koopritme vereist afzonderlijk herstel")
    # Name-only store memory cannot be assigned to either SKU without guessing.
    memory = _rows(conn, """
        SELECT id, store_provider_code, preferred_location_id, raw_article_name
        FROM store_import_memory WHERE household_id=:owner AND matched_household_article_id=:article
        ORDER BY id
    """, p)
    require(all(row["store_provider_code"] == "receipt" and row["preferred_location_id"] is None
                for row in memory), "Bevestigd winkelgeheugen vereist afzonderlijke beoordeling")
    lines = _rows(conn, """
        SELECT rtl.id AS receipt_line_id, rtl.external_article_code AS sku,
               rs.source_path AS retailer, COALESCE(NULLIF(rtl.corrected_raw_label,''),rtl.raw_label) AS label,
               rtl.barcode, rtl.matched_global_product_id AS receipt_catalog,
               COALESCE(rtl.corrected_quantity,rtl.quantity) AS receipt_quantity,
               COALESCE(rtl.corrected_unit,rtl.unit) AS receipt_unit,
               pil.id AS line_id, pil.batch_id, pil.processed_event_id AS event_id,
               pil.quantity_raw, pil.unit_raw, pil.line_price_raw, pil.processing_diagnostics,
               pil.matched_global_product_id AS import_catalog, pil.suggested_household_article_id,
               b.source_reference
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
        JOIN purchase_import_batches b ON b.household_id=rt.household_id
             AND b.source_type='receipt' AND b.source_reference='receipt:' || rt.id
        JOIN purchase_import_lines pil ON pil.batch_id=b.id
             AND pil.external_line_ref='receipt-line:' || rtl.id
        WHERE rt.household_id=:owner AND rtl.matched_article_id=:article
          AND rs.type='retailer_api' AND rs.source_path IN ('ah','jumbo','lidl')
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rtl.is_deleted,FALSE)=FALSE AND rtl.line_role='product'
          AND CAST(rtl.inventory_eligible AS INTEGER)=1
          AND pil.matched_household_article_id=:article AND pil.processing_status='processed'
          AND pil.external_article_code=rtl.external_article_code
          AND COALESCE(pil.article_override_mode,'auto')='auto'
          AND pil.target_location_id IS NULL
        ORDER BY rtl.external_article_code, rtl.id
    """, p)
    # Include inactive, deleted or non-digital references in the completeness check.
    all_receipts = _rows(conn, """
        SELECT rtl.id FROM receipt_table_lines rtl JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        WHERE rt.household_id=:owner AND rtl.matched_article_id=:article ORDER BY rtl.id
    """, p)
    all_imports = _rows(conn, """
        SELECT pil.id FROM purchase_import_lines pil JOIN purchase_import_batches b ON b.id=pil.batch_id
        WHERE b.household_id=:owner AND (pil.matched_household_article_id=:article
          OR pil.suggested_household_article_id=:article) ORDER BY pil.id
    """, p)
    require({x["id"] for x in all_receipts} == {x["receipt_line_id"] for x in lines}
            and {x["id"] for x in all_imports} == {x["line_id"] for x in lines},
            "Niet alle bestaande bronverwijzingen zijn toerekenbaar")
    for row in lines:
        row["confirmed_catalog_id"] = _confirmed_catalog_product_for_receipt(
            conn, store=row["retailer"], sku=row["sku"], name=row["label"], barcode=row["barcode"])
        require(row["receipt_catalog"] in (None, article["global_product_id"])
                and row["import_catalog"] in (None, article["global_product_id"])
                and row["suggested_household_article_id"] in (None, "", article_id),
                "Tegenstrijdige bestaande koppeling")
    events = _rows(conn, """
        SELECT * FROM inventory_events WHERE household_id=:owner
          AND (household_article_id=:article OR article_id=:article) ORDER BY id
    """, p)
    require(all(row["household_article_id"] == article_id and row["article_id"] == article_id
                and row.get("barcode") in (None, "", article.get("barcode")) for row in events),
            "Onvolledige eventidentiteit")
    stock = _rows(conn, """
        SELECT id,aantal,space_id,sublocation_id,status FROM inventory
        WHERE household_id=:owner AND household_article_id=:article ORDER BY id
    """, p)
    validate_allocation(lines, events, stock)
    require(keep_sku in {row["sku"] for row in lines}, "Te behouden winkelcode ontbreekt")
    body = {"household_id": owner, "article_id": article_id, "keep_sku": keep_sku,
            "article": article, "lines": lines, "events": events, "stock": stock, "memory": memory}
    return {**body, "preview_sha256": hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()}


def _one(conn, sql, params):
    require(conn.execute(text(sql), params).rowcount == 1, "Verwijzing intussen gewijzigd")


def apply_plan(conn, *, main_module, household_id, article_id, keep_sku, expected_sha):
    # The existing purchase lock and serializable transaction prevent a
    # concurrent approval from changing the allocation under this repair.
    from app.services.unpacking_household_object_guard import acquire_purchase_import_processing_lock
    proof = plan(conn, household_id=household_id, article_id=article_id, keep_sku=keep_sku)
    require(proof["preview_sha256"] == expected_sha, "Herstelbewijs gewijzigd")
    for batch_id in sorted({row["batch_id"] for row in proof["lines"]}):
        require(acquire_purchase_import_processing_lock(
            conn, "POST", f"/api/purchase-import-batches/{batch_id}/process"),
            "Aankoopbatch kon niet worden vergrendeld")
    proof = plan(conn, household_id=household_id, article_id=article_id, keep_sku=keep_sku)
    require(proof["preview_sha256"] == expected_sha, "Herstelbewijs gewijzigd")
    owner = proof["household_id"]
    article = proof["article"]
    move = next(row for row in proof["lines"] if row["sku"] != keep_sku)
    new_id = main_module.ensure_household_article(
        conn, owner, move["label"], force_distinct_identity=True)
    require(new_id != article_id, "Nieuwe artikelidentiteit ontbreekt")
    base = {"owner": owner, "article": article_id}
    # The old Catalogus claim and its copied barcode are not independently
    # supported by either source. Do not change global products or raw barcodes.
    _one(conn, """
        UPDATE household_articles SET global_product_id=NULL, barcode=NULL,
            representative_image_url=NULL, representative_image_global_product_id=NULL,
            representative_image_gpc_brick_code=NULL,
            updated_at=CURRENT_TIMESTAMP WHERE id=:article AND household_id=:owner
    """, base)
    for row in proof["lines"]:
        target = article_id if row["sku"] == keep_sku else new_id
        p = {**base, "target": target, "receipt_line": row["receipt_line_id"],
             "line": row["line_id"], "batch": row["batch_id"], "event": row["event_id"]}
        # Reuse the canonical exact source binder before changing identities.
        require(bind_receipt_purchase_event(conn, household_id=owner, batch_id=row["batch_id"],
                    line_id=row["line_id"], event_id=row["event_id"], repair_existing=True),
                "Aankoopbron niet herstelbaar")
        _one(conn, """
            UPDATE receipt_table_lines rtl SET matched_article_id=:target,
                matched_global_product_id=NULL, article_match_status='matched'
            FROM receipt_tables rt WHERE rtl.id=:receipt_line AND rtl.receipt_table_id=rt.id
                AND rt.household_id=:owner AND rtl.matched_article_id=:article
        """, p)
        _one(conn, """
            UPDATE purchase_import_lines pil SET matched_household_article_id=:target,
                suggested_household_article_id=CASE WHEN suggested_household_article_id=:article
                    THEN :target ELSE suggested_household_article_id END,
                matched_global_product_id=NULL, match_status='matched'
            FROM purchase_import_batches b WHERE pil.id=:line AND pil.batch_id=b.id
                AND b.household_id=:owner AND pil.matched_household_article_id=:article
                AND pil.processed_event_id=:event
        """, p)
        _one(conn, """
            UPDATE inventory_events SET household_article_id=:target, article_id=:target,
                old_quantity=0, new_quantity=quantity, barcode=NULL
            WHERE id=:event AND household_id=:owner AND household_article_id=:article
        """, p)
        # Keep original process diagnostics as historical evidence of the original
        # booking; only the canonical receipt/event/stock projections are repaired.
    # A technical receipt/name-only preference is now ambiguous. Retain its
    # recorded history in the returned proof; never redirect it to the new SKU.
    # Remove only this derived preference, not user settings or real store memory.
    for row in proof["memory"]:
        _one(conn, """
            DELETE FROM store_import_memory WHERE id=:id AND household_id=:owner
                AND matched_household_article_id=:article AND store_provider_code='receipt'
                AND preferred_location_id IS NULL
        """, {**base, "id": row["id"]})
    old_stock = proof["stock"][0]["id"]
    replay = reconcile_inventory_total(conn, household_id=owner, household_article_id=article_id,
                                       preferred_inventory_id=old_stock)
    require(not replay.get("replay_skipped") and replay["projected_after"] == 1, "Oude voorraad wijkt af")
    apply_inventory_purchase_by_identity(conn, household_id=owner, household_article_id=new_id,
                                        quantity=1, space_id=None, sublocation_id=None)
    totals = {}
    for target in (article_id, new_id):
        require(get_inventory_total_by_household_article(conn, owner, target) == 1,
                "Voorraadtotaal na splitsing wijkt af")
        summary = main_module.sync_household_article_price_metrics(conn, owner, target)
        require(summary["history_count"] == 1, "Aankoopgeschiedenis niet gescheiden")
        totals[target] = summary["average_price"]
    return {"old_article_id": article_id, "new_article_id": new_id,
            "average_prices": totals, "stock_total": 2, "original_proof": proof}



def classify_partial_catalog_sources(sources):
    """Keep the proven household anchor; absence of proof is not equivalence."""
    anchors = {row["household_catalog_id"] for row in sources}
    if len(anchors) != 1 or None in anchors or "" in anchors:
        return None
    anchor = next(iter(anchors))
    proven = [row for row in sources if row["confirmed_catalog_id"] == anchor]
    if not proven or any(row["confirmed_catalog_id"] not in (None, anchor) for row in sources):
        return None
    unproven = [row for row in sources if row["confirmed_catalog_id"] is None]
    if not unproven:
        return None
    proven_keys = {(row["retailer"], row["sku"]) for row in proven}
    unproven_keys = {(row["retailer"], row["sku"]) for row in unproven}
    if (proven_keys & unproven_keys or any(not sku for _, sku in unproven_keys)
            or any(row.get("barcode") for row in unproven)):
        return None
    if any(row["persisted_catalog_id"] not in (None, "", anchor) for row in sources):
        return None
    return {"anchor": anchor, "proven": proven, "unproven": unproven}


def plan_partial_catalog_repair(conn, *, household_id, article_id):
    """Correct unsupported receipt claims, never allocate mixed ledger history.

    The canonical household anchor stays put. Even if the source claim is
    removed, the existing household association is retained as historical
    booking evidence, NOT as confirmation that both products are identical.
    """
    from app.services.receipt_stock_review_service import read_mixed_receipt_article_repair_candidates
    owner = str(household_id or "").strip()
    require(owner and owner != "0", "Gewoon huishouden verplicht")
    mixed = [item for item in read_mixed_receipt_article_repair_candidates(
        conn, household_id=owner) if str(item["article_id"]) == str(article_id)]
    require(len(mixed) == 1, "Gemengd huishoudartikel ontbreekt")
    item = mixed[0]
    decision = classify_partial_catalog_sources(item["sources"])
    require(decision is not None, "Geen afzonderlijk bewezen Catalogusanker met onbewezen bron")
    p = {"owner": owner, "article": article_id, "anchor": decision["anchor"]}
    rows = _rows(conn, """
        SELECT rtl.id AS receipt_line_id, rt.id AS receipt_id, rs.source_path AS retailer,
               rtl.external_article_code AS sku,
               COALESCE(NULLIF(rtl.corrected_raw_label,''),rtl.raw_label) AS label,
               rtl.barcode, rtl.matched_global_product_id AS persisted_catalog_id,
               rtl.article_match_status, rt.purchase_at, rr.sha256_hash,
               pil.id AS line_id, pil.batch_id, pil.matched_global_product_id AS import_catalog,
               pil.matched_household_article_id AS import_article,
               pil.article_override_mode, pil.processing_status, pil.processed_event_id,
               b.source_reference
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
        JOIN household_articles ha ON ha.id=rtl.matched_article_id
            AND ha.household_id=rt.household_id AND ha.global_product_id=:anchor
        LEFT JOIN purchase_import_batches b ON b.household_id=rt.household_id
             AND b.source_type='receipt' AND b.source_reference='receipt:' || rt.id
        LEFT JOIN purchase_import_lines pil ON pil.batch_id=b.id
             AND pil.external_line_ref='receipt-line:' || rtl.id
        WHERE rt.household_id=:owner AND rtl.matched_article_id=:article
          AND rs.type='retailer_api' AND rs.source_path IN ('ah','jumbo','lidl')
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rtl.is_deleted,FALSE)=FALSE AND rtl.line_role='product'
          AND CAST(rtl.inventory_eligible AS INTEGER)=1
        ORDER BY rtl.id, pil.id
    """, p)
    by_receipt = {}
    repair, blocked = [], []
    expected = {(row["retailer"], row["sku"], row["label"]): row for row in decision["unproven"]}
    for row in rows:
        key = (row["retailer"], row["sku"], row["label"])
        if key not in expected:
            continue
        by_receipt.setdefault(row["receipt_line_id"], []).append(row)
    for group in by_receipt.values():
        row = group[0]
        if (len(group) != 1 or not row["sha256_hash"] or not row["purchase_at"]
                or row["barcode"] or row["article_match_status"] not in ("matched", "product_matched")
                or row["persisted_catalog_id"] not in (None, "", p["anchor"])
                or row["import_catalog"] not in (None, "", p["anchor"])
                or (row["line_id"] and (row["import_article"] != article_id
                    or row["article_override_mode"] not in (None, "", "auto")))):
            blocked.append({**row, "reason": "Bron of expliciete artikelkeuze niet eenduidig"})
            continue
        if _confirmed_catalog_product_for_receipt(
                conn, store=row["retailer"], sku=row["sku"], name=row["label"], barcode=row["barcode"]):
            blocked.append({**row, "reason": "Catalogusbewijs gewijzigd"})
            continue
        if row["persisted_catalog_id"] or row["import_catalog"]:
            repair.append(row)
    # The ledger, historical baseline, cadence, settings and household link
    # are not writable by this partial repair. Capture them for the evidence
    # digest and report the remaining allocation problem explicitly.
    events = _rows(conn, """
        SELECT id, event_type, quantity, article_number, source_reference, source_line_id
        FROM inventory_events WHERE household_id=:owner
          AND (household_article_id=:article OR article_id=:article) ORDER BY id
    """, p)
    stock = _rows(conn, """
        SELECT id,aantal,space_id,sublocation_id,status FROM inventory
        WHERE household_id=:owner AND household_article_id=:article ORDER BY id
    """, p)
    body = {"household_id": owner, "article_id": article_id, "decision": decision,
            "repair": repair, "blocked": blocked, "events": events, "stock": stock,
            "allocation_status": "allocation_review_required",
            "household_identity_split": False}
    return {**body, "preview_sha256": hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()}


def apply_partial_catalog_repair(conn, *, household_id, article_id, expected_sha):
    from app.services.unpacking_household_object_guard import acquire_purchase_import_processing_lock
    keys = {"household_id": household_id, "article_id": article_id}
    proof = plan_partial_catalog_repair(conn, **keys)
    require(proof["preview_sha256"] == expected_sha, "Herstelbewijs gewijzigd")
    for batch_id in sorted({row["batch_id"] for row in proof["repair"] if row["batch_id"]}):
        require(acquire_purchase_import_processing_lock(
            conn, "POST", f"/api/purchase-import-batches/{batch_id}/process"),
            "Aankoopbatch kon niet worden vergrendeld")
    proof = plan_partial_catalog_repair(conn, **keys)
    require(proof["preview_sha256"] == expected_sha, "Herstelbewijs gewijzigd")
    for row in proof["repair"]:
        p = {"owner": proof["household_id"], "article": article_id,
             "anchor": proof["decision"]["anchor"], "receipt_line": row["receipt_line_id"],
             "receipt": row["receipt_id"], "line": row["line_id"], "batch": row["batch_id"]}
        if row["persisted_catalog_id"]:
            _one(conn, """
                UPDATE receipt_table_lines rtl SET matched_global_product_id=NULL,
                    article_match_status='matched'
                FROM receipt_tables rt
                WHERE rtl.id=:receipt_line AND rtl.receipt_table_id=rt.id AND rt.id=:receipt
                  AND rt.household_id=:owner AND rtl.matched_article_id=:article
                  AND rtl.matched_global_product_id=:anchor
            """, p)
        if row["line_id"] and row["import_catalog"]:
            _one(conn, """
                UPDATE purchase_import_lines pil SET matched_global_product_id=NULL,
                    match_status='unmatched'
                FROM purchase_import_batches b
                WHERE pil.id=:line AND pil.batch_id=b.id AND b.id=:batch
                  AND b.household_id=:owner AND pil.matched_household_article_id=:article
                  AND pil.matched_global_product_id=:anchor
                  AND COALESCE(NULLIF(pil.article_override_mode,''),'auto')='auto'
            """, p)
    remaining = plan_partial_catalog_repair(conn, **keys)
    require(not remaining["repair"] and remaining["events"] == proof["events"]
            and remaining["stock"] == proof["stock"], "Herstel niet idempotent of voorraad gewijzigd")
    return {"repaired_source_lines": len(proof["repair"]),
            "blocked": remaining["blocked"], "allocation_status": "allocation_review_required",
            "household_identity_split": False, "original_proof": proof}



def read_mixed_allocation_detail(conn, *, household_id, article_id):
    """Complete read-only evidence, including historical ownership and live events."""
    p = {"owner": household_id, "article": article_id}
    require(str(household_id or "") not in ("", "0"), "Regulier huishouden verplicht")
    article = _rows(conn, """
        SELECT ha.* FROM household_articles ha
        WHERE ha.household_id=:owner AND ha.id=:article
    """, p)
    require(len(article) == 1, "Huishoudartikel ontbreekt")
    evidence = {"article": article[0]}
    queries = {
        "receipts": """
            SELECT rt.id AS receipt_id, rt.purchase_at, rt.purchase_at_source,
                   rt.parse_status, rt.approved_at, rt.deleted_at AS receipt_deleted,
                   rt.workflow_state, rr.sha256_hash, rr.deleted_at AS raw_deleted,
                   rr.duplicate_of_raw_receipt_id, rs.type AS source_type,
                   rs.source_path AS retailer, rtl.id AS receipt_line_id,
                   rtl.external_article_code AS sku, rtl.raw_label, rtl.corrected_raw_label,
                   rtl.barcode, rtl.matched_global_product_id, rtl.article_match_status,
                   rtl.line_role, rtl.inventory_eligible, rtl.is_deleted,
                   COALESCE(rtl.corrected_quantity,rtl.quantity) AS quantity,
                   COALESCE(rtl.corrected_unit,rtl.unit) AS unit,
                   COALESCE(rtl.corrected_line_total,rtl.line_total) AS line_total,
                   rtl.discount_amount
            FROM receipt_table_lines rtl
            JOIN receipt_tables rt ON rt.id=rtl.receipt_table_id
            LEFT JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
            LEFT JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
            WHERE rt.household_id=:owner AND rtl.matched_article_id=:article
            ORDER BY rt.purchase_at,rt.id,rtl.id
        """,
        "imports": """
            SELECT pil.*, b.source_reference, b.source_type
            FROM purchase_import_lines pil JOIN purchase_import_batches b ON b.id=pil.batch_id
            WHERE b.household_id=:owner AND (pil.matched_household_article_id=:article
                OR pil.suggested_household_article_id=:article)
            ORDER BY pil.id
        """,
        "events": """
            SELECT * FROM inventory_events WHERE household_id=:owner
              AND (household_article_id=:article OR article_id=:article)
            ORDER BY effective_at,event_priority,COALESCE(source_reference,''),
                     COALESCE(source_line_id,''),id
        """,
        "stock": """
            SELECT * FROM inventory WHERE household_id=:owner
              AND household_article_id=:article ORDER BY id
        """,
        "baselines": """
            SELECT * FROM household_historical_auto_stock_baselines
            WHERE household_id=:owner AND household_article_id=:article
        """,
        "cadences": """
            SELECT * FROM household_historical_purchase_cadences
            WHERE household_id=:owner AND household_article_id=:article
        """,
        "memory": """
            SELECT id,store_provider_code,preferred_location_id,raw_article_name
            FROM store_import_memory WHERE household_id=:owner
              AND matched_household_article_id=:article ORDER BY id
        """,
    }
    for key, sql in queries.items():
        evidence[key] = _rows(conn, sql, p)
    for row in evidence["receipts"]:
        row["confirmed_catalog_id"] = _confirmed_catalog_product_for_receipt(
            conn, store=row["retailer"], sku=row["sku"],
            name=row["corrected_raw_label"] or row["raw_label"], barcode=row["barcode"])
    evidence["manual_markers_absent"] = _no_manual_markers(conn, article_id)
    evidence["manual_override_absent"] = _no_override(conn, household_id, article_id)
    evidence["unknown_references_absent"] = not _contains_unknown_refs(
        conn, article_id, _unknown_reference_columns(conn))
    return evidence


def allocate_exact_live_events(purchases, events, current_stock):
    """Allocate only exact purchase and explicitly source-bound auto deductions.

    Never infer a user's consumption from the retailer of a later purchase.
    The original chronological ledger and total physical stock must agree.
    """
    from app.services.temporal_inventory_service import event_delta
    require(len({row["event_id"] for row in purchases}) == len(purchases),
            "Dubbele aankoopverwijzing")
    by_event = {row["event_id"]: row for row in purchases}
    by_source = {(row["source_reference"], row["line_id"]): row for row in purchases}
    require(len(by_source) == len(purchases), "Dubbele aankoopbron")
    assignment = {}
    balances = {"keep": Decimal(0), "move": Decimal(0)}
    old = Decimal(0)
    for event in events:
        event_id = event["id"]
        kind = event["event_type"]
        qty = Decimal(str(event["quantity"]))
        require(event_id not in assignment and event.get("effective_at") is not None
                and event.get("location_id") is None, "Onvolledige chronologie of locatie")
        require(event.get("old_quantity") is not None and event.get("new_quantity") is not None
                and Decimal(str(event["old_quantity"])) == old,
                "Oorspronkelijk gebeurtenissaldo niet sluitend")
        source = (event.get("source_reference"), event.get("source_line_id"))
        if kind == "purchase" and event.get("source") == "store_import":
            purchase = by_event.get(event_id)
            require(purchase is not None and by_source.get(source) is purchase and qty > 0
                    and qty == purchase["quantity"], "Aankoopbron niet exact bewezen")
        elif kind == "auto_repurchase" and event.get("source") == "auto_repurchase":
            purchase = by_source.get(source)
            require(purchase is not None and qty < 0,
                    "Automatische afboeking heeft geen exacte aankoopbron")
        else:
            raise ValueError("Historische baseline, handmatige of onbekende beweging vereist afzonderlijk bewijs")
        bucket = purchase["bucket"]
        change = event_delta(kind, qty)
        balances[bucket] += change
        old += change
        require(balances[bucket] >= 0 and old >= 0
                and Decimal(str(event["new_quantity"])) == old,
                "Gesplitste of oorspronkelijke gebeurtenisbalans niet sluitend")
        assignment[event_id] = bucket
    require(set(by_event) <= set(assignment) and len(assignment) == len(events)
            and sum(balances.values()) == old == Decimal(str(current_stock)),
            "Aankopen of totale actuele voorraad sluiten niet aan")
    require(all(v == v.to_integral_value() for v in balances.values()), "Geen gehele voorraadeenheden")
    return {"event_assignment": assignment, "balances": balances}



def _baseline_and_stock(detail, *, household_id, article_id, cutoff, exhausted_deduction=None):
    """Only the existing historical writer's exact owned opening balance."""
    require(len(detail["baselines"]) == 1, "Beginvoorraad niet uniek")
    baseline = detail["baselines"][0]
    by_id = {row["id"]: row for row in detail["events"]}
    event = by_id.get(baseline["inventory_event_id"])
    quantity = Decimal(str(baseline["quantity"]))
    require(event is not None and event["event_type"] == "baseline"
            and event["source"] == "historical_auto_stock"
            and event["source_reference"] == "historical-auto:" + household_id + ":" + article_id
            and str(event["effective_at"])[:10] == str(cutoff)[:10]
            and str(baseline["first_current_purchase_date"])[:10] == str(cutoff)[:10]
            and Decimal(str(event["quantity"])) == quantity
            and Decimal(str(event["old_quantity"])) == 0
            and Decimal(str(event["new_quantity"])) == quantity
            and quantity >= 0 and quantity == quantity.to_integral_value(),
            "Beginvoorraad niet aantoonbaar eigendom van historische voorraadwriter")
    require(len(detail["stock"]) <= 1 and all(
        row["space_id"] is None and row["sublocation_id"] is None
        and row["status"] == "active" for row in detail["stock"]), "Niet-eenduidige voorraadlocatie")
    if baseline["inventory_id"]:
        same_position = len(detail["stock"]) == 1 and detail["stock"][0]["id"] == baseline["inventory_id"]
        # The canonical consumption writer deletes a position at zero.
        # Admit a missing position only for an exactly identified complete
        # automatic depletion, with no later or manual event whatsoever.
        exhausted = (
            exhausted_deduction is not None and not detail["stock"] and quantity > 0
            and {e["id"] for e in detail["events"]} == {event["id"], exhausted_deduction["id"]}
            and exhausted_deduction["household_id"] == household_id
            and exhausted_deduction["household_article_id"] == article_id
            and exhausted_deduction["article_id"] == article_id
            and exhausted_deduction["event_type"] == "auto_repurchase"
            and exhausted_deduction["source"] == "auto_repurchase"
            and Decimal(str(exhausted_deduction["quantity"])) == -quantity
            and Decimal(str(exhausted_deduction["old_quantity"])) == quantity
            and Decimal(str(exhausted_deduction["new_quantity"])) == 0
            and detail["manual_override_absent"] and detail["unknown_references_absent"]
        )
        require(same_position or exhausted, "Oorspronkelijke voorraadpositie niet aanwezig")
    require(all(row["household_article_id"] == article_id and row["article_id"] == article_id
                and row["location_id"] is None for row in detail["events"]),
            "Niet-eenduidige gebeurtenisidentiteit")
    total = sum((Decimal(str(row["aantal"])) for row in detail["stock"]), Decimal(0))
    return event, quantity, total


def prove_mistaken_automatic_deduction(purchase, diagnostic, deduction):
    """Exact persisted booking diagnostic, not a date/name inference."""
    require(isinstance(diagnostic, dict) and diagnostic.get("purchase_event_id") == purchase["id"]
            and diagnostic.get("purchase_event_created") is True
            and diagnostic.get("auto_consume_event_created") is True
            and diagnostic.get("auto_consume_should_apply") is True
            and diagnostic.get("auto_consume_event_id") == deduction["id"]
            and diagnostic.get("resolved_article_id") == purchase["household_article_id"]
            and diagnostic.get("auto_consume_effective_mode") == "consume_all_existing_before_purchase"
            and deduction["event_type"] == "auto_repurchase" and deduction["source"] == "auto_repurchase"
            and deduction["created_at"] == purchase["created_at"]
            and str(deduction["purchase_date"])[:10] == str(purchase["purchase_date"])[:10]
            and deduction.get("source_reference") in (None, "", purchase["source_reference"])
            and deduction.get("source_line_id") in (None, "", purchase["source_line_id"]),
            "Automatische afboeking niet exact aan de aankoop bewezen")
    amount = -Decimal(str(deduction["quantity"]))
    require(amount > 0 and amount == Decimal(str(diagnostic["auto_consume_applied_deduction_quantity"]))
            and Decimal(str(deduction["old_quantity"])) - amount == Decimal(str(deduction["new_quantity"])),
            "Afboeking en opgeslagen verwerkingsbewijs sluiten niet aan")
    return amount


def _plan_historical_anchor_split(conn, *, household_id, article_id, detail):
    """One current unsupported purchase; historic receipts remain on proven anchor.

    No correction of user consumption. An erroneous derived deduction may be
    cancelled only with its exact saved booking ID, unchanged owned baseline,
    and complete ledger/stock evidence for the affected identity.
    """
    from app.services.historical_household_stock_source import load_automatic_historical_stock
    from app.services.receipt_historical_import_policy import read_household_cutover
    from app.services.synonym_auto_consume_identity import confirmed_household_synonym_group
    cutoff = read_household_cutover(conn, household_id)
    require(cutoff is not None, "Historische datumgrens ontbreekt")
    article = detail["article"]
    anchor = article["global_product_id"]
    # Preserve the anchor's existing classification (including caller_supplied);
    # never copy it to the new independent article. User overrides and unknown
    # references still block an automatic historical correction.
    require(detail["manual_override_absent"] and detail["unknown_references_absent"],
            "Handmatige verbruikskeuze of onbekende verwijzing")
    require(not any(article.get(k) not in (None, "") for k in (
        "custom_name", "article_group_id", "min_stock", "ideal_stock", "favorite_store",
        "inventory_handling_updated_by_user_id", "notes", "short_description")),
        "Handmatige artikelinstelling vereist beoordeling")
    require(all(row["store_provider_code"] == "receipt" and row["preferred_location_id"] is None
                for row in detail["memory"]), "Winkelgeheugen niet uitsluitend afgeleid")
    sources = [{"household_catalog_id": anchor, "retailer": row["retailer"], "sku": row["sku"],
                "label": row["corrected_raw_label"] or row["raw_label"], "barcode": row["barcode"],
                "persisted_catalog_id": row["matched_global_product_id"],
                "confirmed_catalog_id": row["confirmed_catalog_id"]} for row in detail["receipts"]]
    decision = classify_partial_catalog_sources(sources)
    require(decision is not None and len(decision["unproven"]) == 1, "Eén onbewezen actuele bron vereist")
    current = []
    for row in detail["receipts"]:
        require(row["source_type"] == "retailer_api" and row["retailer"] in ("ah","jumbo","lidl")
                and row["sku"] and row["sha256_hash"] and row["purchase_at"]
                and row["purchase_at_source"] not in (None,"","import_default")
                and row["workflow_state"] == "active" and row["receipt_deleted"] is None
                and row["raw_deleted"] is None and row["duplicate_of_raw_receipt_id"] is None
                and not row["is_deleted"] and row["line_role"] == "product"
                and row["inventory_eligible"] and row["article_match_status"] in ("matched","product_matched"),
                "Onbetrouwbare bonregel")
        if str(row["purchase_at"])[:10] < str(cutoff)[:10]:
            require(row["confirmed_catalog_id"] == anchor and row["approved_at"] is None,
                    "Historische bron niet uitsluitend aan bevestigd anker gekoppeld")
        else:
            current.append(row)
    require(len(current) == 1 and current[0]["confirmed_catalog_id"] is None
            and current[0]["approved_at"] is not None, "Eén goedgekeurde onafhankelijke actuele aankoop vereist")
    row = current[0]
    require(len(detail["imports"]) == 1, "Niet alle importregels toerekenbaar")
    imp = detail["imports"][0]
    qty = Decimal(checked_stock_quantity(row["quantity"], row["unit"]))
    require(qty > 0 and qty == checked_stock_quantity(imp["quantity_raw"], imp["unit_raw"])
            and imp["external_line_ref"] == "receipt-line:" + row["receipt_line_id"]
            and imp["source_reference"] == "receipt:" + row["receipt_id"]
            and imp["source_type"] == "receipt" and imp["external_article_code"] == row["sku"]
            and imp["matched_household_article_id"] == article_id
            and imp["suggested_household_article_id"] in (None,"",article_id)
            and imp["matched_global_product_id"] in (None,"",anchor)
            and imp["article_override_mode"] in (None,"","auto")
            and imp["processing_status"] == "processed" and imp["processed_event_id"],
            "Actuele aankoop niet exact gekoppeld")
    base_event, opening, current_total = _baseline_and_stock(
        detail,household_id=household_id,article_id=article_id,cutoff=cutoff)
    purchase = next((e for e in detail["events"] if e["id"] == imp["processed_event_id"]), None)
    require(purchase is not None and purchase["event_type"] == "purchase"
            and purchase["source"] == "store_import" and purchase["source_reference"] == imp["source_reference"]
            and purchase["source_line_id"] == imp["id"] and purchase["article_number"] == row["sku"]
            and Decimal(str(purchase["quantity"])) == qty and purchase["price"] is not None
            and purchase["price"] == imp["line_price_raw"]
            and Decimal(str(purchase["old_quantity"])) == opening
            and Decimal(str(purchase["new_quantity"])) == opening + qty, "Actuele aankoopbeweging niet bewezen")
    diagnostic = json.loads(imp["processing_diagnostics"] or "{}")
    require(isinstance(diagnostic,dict) and diagnostic.get("line_id") == imp["id"]
            and diagnostic.get("purchase_event_id") == purchase["id"]
            and diagnostic.get("processing_status") == "processed", "Opgeslagen aankoopbewijs ontbreekt")
    event_ids = {base_event["id"], purchase["id"]}
    cancelled = None
    other = None
    other_balance = None
    same_amount = Decimal(0)
    if diagnostic.get("auto_consume_event_created"):
        event_id = diagnostic.get("auto_consume_event_id")
        require(event_id, "Automatische afboeking zonder opgeslagen ID")
        found = _rows(conn, "SELECT * FROM inventory_events WHERE household_id=:owner AND id=:id",
                      {"owner":household_id,"id":event_id})
        require(len(found) == 1, "Automatische afboeking ontbreekt of is niet uniek")
        cancelled = found[0]
        amount = prove_mistaken_automatic_deduction(purchase,diagnostic,cancelled)
        # Reject any second import claiming ownership of the same deduction.
        refs = _rows(conn, """
            SELECT pil.id,pil.processing_diagnostics FROM purchase_import_lines pil
            JOIN purchase_import_batches b ON b.id=pil.batch_id
            WHERE b.household_id=:owner AND pil.processing_diagnostics LIKE :pattern
        """, {"owner":household_id,"pattern":"%" + event_id + "%"})
        owners = [x["id"] for x in refs if json.loads(x["processing_diagnostics"] or "{}").get(
            "auto_consume_event_id") == event_id]
        require(owners == [imp["id"]], "Automatische afboeking heeft meerdere bronclaims")
        target = cancelled["household_article_id"]
        if target == article_id:
            require(amount == opening and Decimal(str(cancelled["old_quantity"])) == opening + qty,
                    "Afboeking niet uitsluitend van oude beginvoorraad")
            same_amount = amount
            event_ids.add(event_id)
        else:
            require(target in confirmed_household_synonym_group(conn,household_id,article_id),
                    "Afboeking op ander artikel heeft geen bewezen oorspronkelijke synoniemrelatie")
            other = read_mixed_allocation_detail(conn,household_id=household_id,article_id=target)
            other_event, other_balance, other_total = _baseline_and_stock(
                other,household_id=household_id,article_id=target,cutoff=cutoff,
                exhausted_deduction=cancelled)
            if not other["stock"] and other["baselines"][0]["inventory_id"]:
                require(not _rows(conn, "SELECT id FROM inventory WHERE id=:id",
                    {"id": other["baselines"][0]["inventory_id"]}),
                    "Oorspronkelijke voorraadpositie bestaat elders")
            require({e["id"] for e in other["events"]} == {other_event["id"],event_id}
                    and amount == other_balance and other_total == other_balance-amount
                    and Decimal(str(cancelled["old_quantity"])) == other_balance,
                    "Ander artikel heeft aanvullende bewegingen of niet-sluitende voorraad")
    else:
        require(not diagnostic.get("auto_consume_event_id")
                and not diagnostic.get("auto_consume_applied_deduction_quantity"),
                "Tegenstrijdig afboekingsbewijs")
    require({e["id"] for e in detail["events"]} == event_ids
            and current_total == opening + qty - same_amount,
            "Handmatige, latere of niet-sluitende voorraadbeweging")
    calculated = load_automatic_historical_stock(conn,household_id=household_id)
    require(calculated["status"] == "calculated"
            and Decimal(str(calculated["quantities"].get(article_id,0))) == opening,
            "Onafhankelijke historische replay bevestigt beginvoorraad niet")
    if other is not None:
        require(Decimal(str(calculated["quantities"].get(target,0))) == other_balance,
                "Onafhankelijke historische replay bevestigt andere beginvoorraad niet")
    body = {"household_id": household_id,"article_id": article_id,"detail":detail,
            "decision":decision, "purchases":[{"receipt_line_id":row["receipt_line_id"],"line_id":imp["id"],
                "batch_id":imp["batch_id"],"event_id":purchase["id"],"bucket":"move"}],
            "event_assignment":{purchase["id"]:"move"},
            "balances":{"keep":opening,"move":qty},
            "cancelled_automatic_deduction":cancelled,"other_detail":other,"other_balance":other_balance,
            "historical_quantities":calculated["quantities"],
            "historical_input_revision":calculated["processing_input_revision"],
            "historical_split":True}
    return {**body,"preview_sha256":hashlib.sha256(
        json.dumps(body,sort_keys=True,default=str).encode()).hexdigest()}


def plan_proven_anchor_split(conn, *, household_id, article_id):
    """Plan a split of one unsupported retailer/SKU from a confirmed anchor."""
    detail = read_mixed_allocation_detail(conn, household_id=household_id, article_id=article_id)
    article = detail["article"]
    anchor = article.get("global_product_id")
    require(anchor and article.get("status") == "active"
            and article.get("default_inventory_handling") == "STOCK", "Actief bevestigd voorraadartikel vereist")
    if detail["baselines"]:
        return _plan_historical_anchor_split(conn,household_id=household_id,
                                            article_id=article_id,detail=detail)
    require(detail["manual_markers_absent"] and detail["manual_override_absent"]
            and detail["unknown_references_absent"], "Handmatige of onbekende artikelverwijzing")
    require(not detail["memory"], "Bestaand winkelgeheugen vereist afzonderlijke beoordeling")
    sources = []
    for row in detail["receipts"]:
        sources.append({"household_catalog_id": anchor, "retailer": row["retailer"],
                        "sku": row["sku"], "label": row["corrected_raw_label"] or row["raw_label"],
                        "barcode": row["barcode"], "persisted_catalog_id": row["matched_global_product_id"],
                        "confirmed_catalog_id": row["confirmed_catalog_id"]})
    decision = classify_partial_catalog_sources(sources)
    require(decision is not None and len({(row["retailer"],row["sku"],row["label"])
                                        for row in decision["unproven"]}) == 1,
            "Precies één onbewezen bronidentiteit naast bewezen anker vereist")
    require(len({row["receipt_line_id"] for row in detail["receipts"]}) == len(detail["receipts"]),
            "Dubbele bronregel")
    imports = {}
    for row in detail["imports"]:
        key = row["external_line_ref"]
        require(key not in imports, "Dubbele importbron")
        imports[key] = row
    purchases = []
    for row in detail["receipts"]:
        require(row["source_type"] == "retailer_api" and row["sha256_hash"] and row["purchase_at"]
                and row["purchase_at_source"] not in (None, "", "import_default")
                and row["receipt_deleted"] is None and row["raw_deleted"] is None
                and row["duplicate_of_raw_receipt_id"] is None and not row["is_deleted"]
                and row["line_role"] == "product" and row["inventory_eligible"]
                and row["article_match_status"] in ("matched","product_matched"),
                "Onbetrouwbare oorspronkelijke bonregel")
        imp = imports.pop("receipt-line:" + row["receipt_line_id"], None)
        require(imp is not None and imp["source_type"] == "receipt"
                and imp["source_reference"] == "receipt:" + row["receipt_id"]
                and imp["matched_household_article_id"] == article_id
                and imp["suggested_household_article_id"] in (None, "", article_id)
                and imp["matched_global_product_id"] in (None, "", anchor)
                and imp["article_override_mode"] in (None, "", "auto")
                and imp["processing_status"] == "processed" and imp["processed_event_id"]
                and imp["external_article_code"] == row["sku"],
                "Historische of handmatig gekoppelde bron vereist afzonderlijk bewijs")
        qty = checked_stock_quantity(row["quantity"], row["unit"])
        require(qty > 0 and qty == checked_stock_quantity(imp["quantity_raw"], imp["unit_raw"]),
                "Bronhoeveelheid niet betrouwbaar")
        purchases.append({"receipt_line_id": row["receipt_line_id"], "line_id": imp["id"],
                          "batch_id": imp["batch_id"], "event_id": imp["processed_event_id"],
                          "source_reference": imp["source_reference"], "quantity": qty,
                          "bucket": "keep" if row["confirmed_catalog_id"] == anchor else "move",
                          "sku": row["sku"], "price": imp["line_price_raw"]})
    require(not imports, "Niet alle importregels toerekenbaar")
    require(len(detail["stock"]) <= 1 and all(row["space_id"] is None and row["sublocation_id"] is None
            and row["status"] == "active" for row in detail["stock"]), "Locatievoorraad niet toerekenbaar")
    require(all(row["household_article_id"] == article_id and row["article_id"] == article_id
                for row in detail["events"]), "Niet-canonieke eventidentiteit")
    purchase_by_id = {row["event_id"]: row for row in purchases}
    for event in detail["events"]:
        if event["event_type"] == "purchase":
            purchase = purchase_by_id.get(event["id"])
            require(purchase is not None and event["article_number"] == purchase["sku"]
                    and event["price"] is not None and event["price"] == purchase["price"],
                    "Aankoopprijs of winkelcode niet bewezen")
    allocation = allocate_exact_live_events(purchases, detail["events"],
                   sum(Decimal(str(row["aantal"])) for row in detail["stock"]))
    body = {"household_id": household_id, "article_id": article_id, "detail": detail,
            "decision": decision, "purchases": purchases, **allocation}
    return {**body, "preview_sha256": hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()}


def apply_proven_anchor_split(conn, *, main_module, household_id, article_id, expected_sha):
    from app.services.unpacking_household_object_guard import acquire_purchase_import_processing_lock
    from app.services.historical_household_stock_writer import _locked_cutover, _sync_historical_purchase_cadences
    from app.services.historical_household_stock_source import load_automatic_historical_stock
    keys = {"household_id": household_id, "article_id": article_id}
    proof = plan_proven_anchor_split(conn, **keys)
    require(proof["preview_sha256"] == expected_sha, "Herstelbewijs gewijzigd")
    cutoff = _locked_cutover(conn, household_id)
    for batch_id in sorted({row["batch_id"] for row in proof["purchases"]}):
        require(acquire_purchase_import_processing_lock(conn, "POST",
            f"/api/purchase-import-batches/{batch_id}/process"), "Batchvergrendeling mislukt")
    locked_ids = {article_id}
    if proof.get("other_detail"):
        locked_ids.add(proof["other_detail"]["article"]["id"])
    for locked_id in sorted(locked_ids):
        conn.execute(text("SELECT id FROM household_articles WHERE household_id=:owner AND id=:article FOR UPDATE"),
                     {"owner": household_id, "article": locked_id}).one()
    proof = plan_proven_anchor_split(conn, **keys)
    require(proof["preview_sha256"] == expected_sha, "Herstelbewijs gewijzigd")
    new_id = main_module.ensure_household_article(conn, household_id,
        proof["decision"]["unproven"][0]["label"], force_distinct_identity=True)
    require(new_id and new_id != article_id, "Nieuwe private artikelidentiteit ontbreekt")
    new_article = _rows(conn, "SELECT global_product_id,barcode FROM household_articles WHERE household_id=:owner AND id=:new",
                        {"owner": household_id, "new": new_id})
    require(len(new_article) == 1 and not new_article[0]["global_product_id"]
            and not new_article[0]["barcode"], "Nieuwe identiteit is niet onafhankelijk")
    p = {"owner": household_id, "article": article_id, "new": new_id}
    for row in proof["purchases"]:
        require(bind_receipt_purchase_event(conn, household_id=household_id,
            batch_id=row["batch_id"], line_id=row["line_id"], event_id=row["event_id"],
            repair_existing=True), "Aankoopbron niet herstelbaar")
        if row["bucket"] == "keep":
            continue
        args = {**p, "receipt_line": row["receipt_line_id"], "line": row["line_id"],
                "batch": row["batch_id"], "event": row["event_id"]}
        _one(conn, """
            UPDATE receipt_table_lines rtl SET matched_article_id=:new,
                matched_global_product_id=NULL, article_match_status='matched'
            FROM receipt_tables rt WHERE rtl.id=:receipt_line AND rtl.receipt_table_id=rt.id
                AND rt.household_id=:owner AND rtl.matched_article_id=:article
        """, args)
        _one(conn, """
            UPDATE purchase_import_lines pil SET matched_household_article_id=:new,
                suggested_household_article_id=CASE WHEN suggested_household_article_id=:article
                    THEN :new ELSE suggested_household_article_id END,
                matched_global_product_id=NULL,match_status='matched'
            FROM purchase_import_batches b WHERE pil.id=:line AND pil.batch_id=b.id
                AND b.household_id=:owner AND b.id=:batch AND pil.matched_household_article_id=:article
                AND pil.processed_event_id=:event
        """, args)
    for event_id, bucket in proof["event_assignment"].items():
        if bucket == "move":
            _one(conn, """
                UPDATE inventory_events SET household_article_id=:new,article_id=:new,barcode=NULL
                WHERE id=:event AND household_id=:owner AND household_article_id=:article
                  AND article_id=:article
            """, {**p, "event": event_id})
    affected = [(article_id,proof["balances"]["keep"]), (new_id,proof["balances"]["move"])]
    if proof.get("historical_split"):
        # The original event is preserved in original_proof. Remove only the
        # exact erroneous machine-derived movement; never a user action.
        cancelled = proof["cancelled_automatic_deduction"]
        if cancelled is not None:
            _one(conn, """
                DELETE FROM inventory_events WHERE household_id=:owner AND id=:id
                  AND household_article_id=:target AND source='auto_repurchase'
                  AND event_type='auto_repurchase' AND quantity=:quantity
            """, {"owner":household_id,"id":cancelled["id"],
                  "target":cancelled["household_article_id"],"quantity":cancelled["quantity"]})
        if proof["other_detail"] is not None:
            affected.append((proof["other_detail"]["article"]["id"],proof["other_balance"]))
        for memory in proof["detail"]["memory"]:
            _one(conn, """
                DELETE FROM store_import_memory WHERE id=:id AND household_id=:owner
                  AND matched_household_article_id=:article AND store_provider_code='receipt'
                  AND preferred_location_id IS NULL
            """, {**p,"id":memory["id"]})
    for target, qty in affected:
        if qty > 0 and not get_inventory_total_by_household_article(conn, household_id,target):
            existing = _rows(conn, "SELECT id FROM inventory WHERE household_id=:owner AND household_article_id=:target",
                             {"owner": household_id,"target":target})
            if not existing:
                restored_id = apply_inventory_purchase_by_identity(conn, household_id=household_id,
                    household_article_id=target,quantity=int(qty),space_id=None,sublocation_id=None)
                other = proof.get("other_detail")
                if other and target == other["article"]["id"] and not other["stock"]:
                    baseline = other["baselines"][0]
                    # Rebind the historical writer's own position to the newly
                    # projected row. The original baseline event remains intact.
                    _one(conn, """
                        UPDATE household_historical_auto_stock_baselines
                        SET inventory_id=:restored,updated_at=CURRENT_TIMESTAMP
                        WHERE household_id=:owner AND household_article_id=:target
                          AND inventory_event_id=:event AND inventory_id=:previous
                    """, {"owner":household_id,"target":target,"event":baseline["inventory_event_id"],
                          "previous":baseline["inventory_id"],"restored":restored_id})
        replay = reconcile_inventory_total(conn,household_id=household_id,household_article_id=target)
        require(not replay.get("replay_skipped") and replay["projected_after"] == qty
                and get_inventory_total_by_household_article(conn,household_id,target) == qty,
                "Voorraadprojectie na splitsing wijkt af")
        main_module.sync_household_article_price_metrics(conn,household_id,target)
    if cutoff is not None:
        calculated = load_automatic_historical_stock(conn,household_id=household_id)
        require(calculated.get("status") == "calculated", "Koopritmebron niet volledig")
        if proof.get("historical_split"):
            require(calculated["processing_input_revision"] == proof["historical_input_revision"]
                    and calculated["quantities"] == proof["historical_quantities"]
                    and not calculated["quantities"].get(new_id,0),
                    "Historische beginvoorraad of bronbewijs gewijzigd; transactie terugdraaien")
        else:
            require(not any(calculated.get("quantities",{}).get(target,0) for target in (article_id,new_id)),
                    "Historische beginvoorraad vereist afzonderlijk herstel")
        _sync_historical_purchase_cadences(conn,owner=household_id,calculated=calculated)
    return {"old_article_id": article_id, "new_article_id": new_id,
            "balances": proof["balances"], "original_proof": proof}


def main():
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--household-id", required=True)
    parser.add_argument("--article-id", required=True)
    parser.add_argument("--keep-sku")
    parser.add_argument("--partial-catalog", action="store_true",
                        help="Alleen onbewezen bronkoppelingen corrigeren; geen splitsing")
    parser.add_argument("--split-proven-anchor", action="store_true")
    parser.add_argument("--apply-preview-sha256")
    args = parser.parse_args()
    require(DATASTORE_KIND == "postgresql" and get_runtime_datastore_info().get("policy") == "postgresql-only",
            "PostgreSQL vereist")
    require(sum(map(bool, (args.keep_sku, args.partial_catalog, args.split_proven_anchor))) == 1,
            "Kies precies een te behouden winkelcode of gedeeltelijk Catalogusherstel")
    keys = {"household_id": args.household_id, "article_id": args.article_id}
    if args.keep_sku:
        keys["keep_sku"] = args.keep_sku
    # Import the canonical article writer before opening the transaction.
    if args.apply_preview_sha256 and not args.partial_catalog:
        from app import main as main_module
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE" +
                             ("" if args.apply_preview_sha256 else " READ ONLY"))
        if args.split_proven_anchor:
            result = (apply_proven_anchor_split(conn, main_module=main_module, expected_sha=args.apply_preview_sha256, **keys)
                      if args.apply_preview_sha256 else plan_proven_anchor_split(conn, **keys))
        elif args.partial_catalog:
            result = (apply_partial_catalog_repair(conn, expected_sha=args.apply_preview_sha256, **keys)
                      if args.apply_preview_sha256 else plan_partial_catalog_repair(conn, **keys))
        else:
            result = (apply_plan(conn, main_module=main_module, expected_sha=args.apply_preview_sha256, **keys)
                      if args.apply_preview_sha256 else plan(conn, **keys))
    print(json.dumps({**result, "writes_database": bool(args.apply_preview_sha256)},
                     default=str, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

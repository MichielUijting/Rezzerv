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
                matched_global_product_id=NULL, match_status='unmatched'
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


def main():
    from app.db import DATASTORE_KIND, engine, get_runtime_datastore_info
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--household-id", required=True)
    parser.add_argument("--article-id", required=True)
    parser.add_argument("--keep-sku", required=True)
    parser.add_argument("--apply-preview-sha256")
    args = parser.parse_args()
    require(DATASTORE_KIND == "postgresql" and get_runtime_datastore_info().get("policy") == "postgresql-only",
            "PostgreSQL vereist")
    keys = {"household_id": args.household_id, "article_id": args.article_id, "keep_sku": args.keep_sku}
    # Import the canonical article writer before opening the transaction.
    if args.apply_preview_sha256:
        from app import main as main_module
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE" +
                             ("" if args.apply_preview_sha256 else " READ ONLY"))
        result = (apply_plan(conn, main_module=main_module, expected_sha=args.apply_preview_sha256, **keys)
                  if args.apply_preview_sha256 else plan(conn, **keys))
    print(json.dumps({**result, "writes_database": bool(args.apply_preview_sha256)},
                     default=str, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

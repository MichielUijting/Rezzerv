"""Read-only, identity-safe work queue for central article classification.

One row is one canonical global_product ID, never a receipt, a household
article, an unconfirmed synonym suggestion or a name match. GPC and CBS
tasks are separate (global_product_id, system) keys.
"""
from __future__ import annotations

import json

from sqlalchemy import text



# Page canonical products before joining classifications or aggregating
# retailer/synonym relationships. Preserve identity and total semantics.
CLASSIFICATION_SQL = """
    WITH requested_page AS MATERIALIZED (
        SELECT gp.id, gp.name, gp.brand, gp.primary_gtin
          FROM global_products gp
         WHERE LOWER(COALESCE(gp.status, '')) <> 'deleted'
         ORDER BY LOWER(gp.name), gp.id
         LIMIT :limit OFFSET :offset
    ),
    page_links AS (
        SELECT e.global_product_id, COUNT(*) AS confirmed_links
          FROM external_article_product_links e
          JOIN requested_page page ON page.id = e.global_product_id
         WHERE e.status = 'confirmed'
         GROUP BY e.global_product_id
    ),
    page_synonym_ids AS (
        SELECT s.left_product_id AS id
          FROM article_synonym_links s
          JOIN requested_page page ON page.id = s.left_product_id
        UNION ALL
        SELECT s.right_product_id AS id
          FROM article_synonym_links s
          JOIN requested_page page ON page.id = s.right_product_id
    ),
    page_synonyms AS (
        SELECT id, COUNT(*) AS confirmed_synonyms
          FROM page_synonym_ids
         GROUP BY id
    )
    SELECT page.id, page.name, page.brand, page.primary_gtin,
           gpc.brick_code AS gpc_code,
           cbs.cbs_code, cbs.reference_version AS cbs_reference_version,
           cbs.version AS cbs_version, cbs.is_active AS cbs_active,
           ref.name_nl AS cbs_name,
           COALESCE(links.confirmed_links, 0) AS confirmed_source_links,
           COALESCE(synonyms.confirmed_synonyms, 0) AS confirmed_synonyms
      FROM requested_page page
      LEFT JOIN global_product_gpc_bricks gpc ON gpc.global_product_id = page.id
      LEFT JOIN global_product_cbs_classifications cbs ON cbs.global_product_id = page.id
      LEFT JOIN cbs_ecoicop_categories ref
             ON ref.cbs_code = cbs.cbs_code
            AND ref.reference_version = cbs.reference_version
      LEFT JOIN page_links links ON links.global_product_id = page.id
      LEFT JOIN page_synonyms synonyms ON synonyms.id = page.id
     ORDER BY LOWER(page.name), page.id
"""

def project_classification_tasks(rows):
    """Fail closed on duplicate central identities instead of hiding a join error."""
    items = []
    tasks = []
    seen = set()
    for row in rows:
        product_id = str(row["id"])
        if not product_id or product_id in seen:
            raise ValueError("Cataloguswerkvoorraad bevat dubbele of ontbrekende centrale productidentiteit.")
        seen.add(product_id)
        gpc_code = str(row["gpc_code"] or "")
        cbs_code = str(row["cbs_code"] or "") if row["cbs_active"] else ""
        item = {
            "id": product_id,
            "name": str(row["name"] or ""),
            "brand": str(row["brand"] or ""),
            "gtin": str(row["primary_gtin"] or ""),
            "gpc_code": gpc_code,
            "gpc_status": "classified" if gpc_code else "unclassified",
            "cbs_code": cbs_code,
            "cbs_status": "classified" if cbs_code else "unclassified",
            "cbs_name": str(row["cbs_name"] or "") if cbs_code else "",
            "cbs_reference_version": str(row["cbs_reference_version"] or "") if cbs_code else "",
            "cbs_version": int(row["cbs_version"] or 0),
            "confirmed_source_links": int(row["confirmed_source_links"] or 0),
            "confirmed_synonyms": int(row["confirmed_synonyms"] or 0),
        }
        items.append(item)
        if not gpc_code:
            tasks.append({"key": f"{product_id}:gpc", "global_product_id": product_id,
                          "system": "gpc", "status": "open"})
        if not cbs_code:
            tasks.append({"key": f"{product_id}:cbs", "global_product_id": product_id,
                          "system": "cbs", "status": "open"})
    return items, tasks


def load_classification_workqueue(conn, *, offset=0, limit=100):
    """No writes, implicit name matching, household joins or fabricated totals."""
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError("Ongeldige paginering.")
    total = int(conn.execute(text("""
        SELECT COUNT(*) FROM global_products
         WHERE LOWER(COALESCE(status, '')) <> 'deleted'
    """)).scalar_one())
    rows = conn.execute(text(CLASSIFICATION_SQL),
                        {"limit": limit, "offset": offset}).mappings().all()
    items, tasks = project_classification_tasks(rows)
    # Page-scoped counts must never masquerade as platform-wide totals.
    return {"items": items, "tasks": tasks, "total": total,
            "task_count_scope": "page", "product_count_scope": "global",
            "limit": limit, "offset": offset}


def group_workqueue_sources(source_rows):
    """One read-only task source per technical retailer/name/number tuple.

    Do not merge physical articles or invent Catalogus links. ED2 retains
    its exact presentation rows and original source IDs. Only the work queue
    groups case/whitespace and the verified Lidl transaction tail.
    """
    from app.integrations.retailer_receipts.normalizer import normalized_receipt_identity_label
    from app.services.catalog_retailer_identity_keys import canonical_catalog_retailer
    from app.services.barcode_identity_service import strict_receipt_gtin_key

    groups = {}
    seen_ids, seen_exact = set(), set()
    priority = {"review": 0, "saved_only": 1, "not_identified": 2, "catalog_linked": 3}
    for source in source_rows:
        source_id = str(source.get("id") or "").strip()
        retailer = str(source.get("retailer_code") or "")
        label = str(source.get("receipt_line_text") or "")
        article_code = str(source.get("receipt_article_number") or "")
        canonical_store = canonical_catalog_retailer(retailer)
        normalized_label = normalized_receipt_identity_label(canonical_store, label)
        exact = (retailer, label, article_code)
        if not source_id or not canonical_store or not normalized_label:
            raise ValueError("Bronartikelidentiteit ontbreekt; geen fictieve taak aanmaken.")
        if source_id in seen_ids or exact in seen_exact:
            raise ValueError("Dubbele bonartikelbronidentiteit in de werkvoorraad.")
        seen_ids.add(source_id)
        seen_exact.add(exact)
        state = source.get("identity_status")
        if state is not None and state not in priority:
            raise ValueError("Onbekende identificatiestatus in de werkvoorraad.")
        if source.get("link_status") not in {"unlinked", "linked", "classification_pending"}:
            raise ValueError("Onbekende koppelstatus in de werkvoorraad.")
        identity = (canonical_store, normalized_label, article_code.strip())
        groups.setdefault(identity, []).append(source)

    result = []
    for identity, variants in groups.items():
        def rank(row):
            state = row.get("identity_status") or (
                "not_identified" if row["link_status"] == "unlinked" else "catalog_linked"
            )
            return (priority[state], not bool(row.get("automatic_match_review_reason")),
                    row["link_status"] != "unlinked", str(row["id"]))

        representative = dict(min(variants, key=rank))
        representative["workqueue_source_key"] = json.dumps(identity, ensure_ascii=False)
        representative["workqueue_variant_count"] = len(variants)
        if len(variants) > 1:
            products = {str(row[field]).strip() for row in variants
                        for field in ("catalog_product_id", "identity_catalog_product_id",
                                      "pending_global_product_id") if row.get(field)}
            barcodes = {strict_receipt_gtin_key(row[field]) or str(row[field]).strip()
                        for row in variants for field in ("manual_barcode", "article_code")
                        if row.get(field)}
            states = {row.get("identity_status") or (
                "not_identified" if row["link_status"] == "unlinked" else "catalog_linked"
            ) for row in variants}
            # A different owner, barcode or confirmed/unconfirmed projection
            # is unresolved evidence, never authority to close the task.
            if len(products) > 1 or len(barcodes) > 1 or (
                "catalog_linked" in states and len(states) > 1
            ):
                representative["identity_status"] = "review"
                representative["identity_repairable"] = False
                representative["workqueue_review_reason"] = (
                    "Technische bronvarianten bevatten tegenstrijdige of "
                    "onvolledige koppelgegevens; beoordeel de bronartikelen."
                )
        result.append(representative)
    return result


def _identification_tasks_from_grouped_sources(source_rows):
    items = []
    for source in source_rows:
        if source.get("link_status") != "unlinked":
            continue
        items.append({
            "key": source["workqueue_source_key"],
            "source_receipt_id": str(source["id"]),
            "retailer_code": str(source["retailer_code"]),
            "receipt_line_text": str(source["receipt_line_text"]),
            "receipt_article_number": str(source.get("receipt_article_number") or ""),
            "manual_barcode": str(source.get("manual_barcode") or ""),
            "status": "needs_identification",
            "global_product_id": None,
        })
    return items


def project_identification_tasks(source_rows):
    """Keep the original identification-task contract, sharing the grouping."""
    return _identification_tasks_from_grouped_sources(group_workqueue_sources(source_rows))


def load_identification_workqueue(conn):
    """Reuse the proven, read-only ED2 identity authority; never write a link."""
    from app.services.external_unlinked_articles_service import list_all_external_articles

    source = list_all_external_articles(conn=conn)
    grouped = group_workqueue_sources(source["items"])
    items = _identification_tasks_from_grouped_sources(grouped)
    return {
        "items": items,
        "source_items": grouped,
        "source_total": len(grouped),
        "total": len(items),
        "count_scope": "verified_source_identities",
        "classification_task_count": None,
    }

"""Explicit, atomic bulk unlink of central OFF article relations from ED2.

Never change the OFF/Catalogus product, receipt/import source, household
article, candidate history or inventory. The old candidate-unlink endpoint
has different semantics and must not be reused here.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import bindparam, text

from app.db import engine
from app.services.external_unlinked_articles_service import list_all_external_articles
from app.services.authorization_foundation_service import write_authorization_audit
from app.services.barcode_identity_service import strict_receipt_gtin_key
from app.services.catalog_retailer_identity_keys import canonical_catalog_retailer, catalog_retailer_aliases
from app.services.external_article_product_link_service import (
    normalize_external_link_receipt_text, normalize_external_link_article_code,
)


MAX_BULK_UNLINK = 100


def unlink_selected_off_article_links(selections: Any) -> dict[str, Any]:
    if not isinstance(selections, list) or not 1 <= len(selections) <= MAX_BULK_UNLINK:
        raise ValueError(f'Selecteer 1 tot {MAX_BULK_UNLINK} bonartikelen om te ontkoppelen.')

    expected: dict[str, str] = {}
    for value in selections:
        if not isinstance(value, dict):
            raise ValueError('Ongeldige artikelkeuze.')
        item_id = str(value.get('receipt_item_id') or '').strip()
        link_id = str(value.get('link_id') or '').strip()
        if not item_id or not link_id or len(item_id) > 255 or len(link_id) > 255 or item_id in expected:
            raise ValueError('Een selectie is ongeldig of dubbel opgegeven.')
        expected[item_id] = link_id

    with engine.begin() as conn:
        # Recalculate from the canonical receipt sources and central link
        # authority inside the same transaction. Client IDs never confer
        # permission or validate a relationship on their own.
        overview = list_all_external_articles(conn=conn)
        link_ids = _deactivate_selected_off_links(conn, expected, overview)

        # Refuse success if a historical matching link or GTIN fallback would
        # immediately make an article look coupled again. Raising here rolls
        # back the entire batch, including the first updated link.
        refreshed = {row['id']: row for row in list_all_external_articles(conn=conn)['items']}
        if any(refreshed.get(item_id, {}).get('link_status') != 'unlinked' for item_id in expected):
            raise ValueError('Een oudere koppeling blijft actief. De bulkactie is veilig teruggedraaid.')

    return {
        'ok': True,
        'unlinked_articles': len(expected),
        'unlinked_links': len(link_ids),
        'mutates_receipt_or_inventory': False,
    }


def _deactivate_selected_off_links(conn, expected, overview):
    """The one existing OFF unlink writer, shared by both review entry points."""
    by_id = {row['id']: row for row in overview['items']}
    for item_id, link_id in expected.items():
        row = by_id.get(item_id)
        if not row or row.get('link_status') not in {'linked', 'classification_pending'}:
            raise ValueError('Een geselecteerd bonartikel is niet meer gekoppeld.')
        if not row.get('off_link_id') or row['off_link_id'] != link_id:
            raise ValueError('De OFF-koppeling is gewijzigd. Vernieuw de lijst en selecteer opnieuw.')

    link_ids = set(expected.values())
    # A central link may represent several bonartikel rows. Never silently
    # unlink rows outside the user's explicit selection.
    affected_ids = {row['id'] for row in overview['items'] if row.get('off_link_id') in link_ids}
    if affected_ids != set(expected):
        raise ValueError('De koppeling wordt door meer bonartikelen gebruikt. Selecteer ook die regels.')

    for link_id in sorted(link_ids):
        update = conn.execute(text("""
            UPDATE external_article_product_links
            SET status = 'inactive',
                confirmed_by = 'external_databases_off_unlinked',
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :link_id
              AND status IN ('confirmed', 'classification_pending')
              AND confirmed_by IN (
                'external_databases_off_link',
                'external_databases_off_manual_link',
                'external_databases_off_pending_gpc',
                 'external_databases_off_pending_gpc_brand_override',
                 'external_databases_off_manual_brand_override',
                 'external_databases_off_brand_override'
              )
        """), {'link_id': link_id})
        if int(update.rowcount or 0) != 1:
            raise ValueError('De koppeling is tussentijds gewijzigd. Er is niets ontkoppeld.')

    return link_ids


def _receipt_key(row):
    return (canonical_catalog_retailer(row["retailer_code"]),
            normalize_external_link_receipt_text(row["receipt_line_text"]),
            normalize_external_link_article_code(row.get("receipt_article_number")))


def conflict_unlink_snapshot(row, product_id, barcode):
    """Read-only selection eligibility shared with the transactional unlinker.

    A pending classification is safe to unlink through the existing explicit
    OFF relationship (not a GTIN fallback). Confirmed manual and same-product
    matches keep their existing exact-identity checks.
    """
    refs = {str(row.get(k)) for k in ("identity_catalog_product_id", "catalog_product_id", "pending_global_product_id") if row.get(k)}
    pending = row.get("link_status") == "classification_pending"
    manual = str(row.get("manual_barcode") or "")
    off = str(row.get("off_link_id") or "")
    family = bool(row.get("barcode_free_catalog_link"))
    if (refs != {product_id} or (not pending and (row.get("identity_status") != "catalog_linked" or row.get("pending_global_product_id")))
            or (pending and (not off or manual or family))
            or (not manual and not off and not family)
            or any(strict_receipt_gtin_key(row[k]) != strict_receipt_gtin_key(barcode) for k in ("manual_barcode", "article_code") if row.get(k))):
        return None
    return {"manual_gtin": manual, "off_link_id": off, "barcode_free": family, "pending": pending}


def unlink_conflicting_article_links(conn, selections, *, actor_id):
    """Explicit Superuser conflict repair within its caller's audited transaction.

    Reuse the central OFF unlink service and directly stored exact manual
    confirmations. Never hide/delete a product, raw receipt or household item.
    Any other surviving claim causes rollback, never an apparent success.
    """
    if not actor_id or not 1 <= len(selections) <= MAX_BULK_UNLINK:
        raise ValueError("Kies de betrokken bonartikelen expliciet.")
    ids = {str(target["id"]) for target in selections}
    if len(ids) != len(selections):
        raise ValueError("Een bonartikel is dubbel gekozen.")
    initial = list_all_external_articles(conn=conn)
    initial_rows = {row["id"]: row for row in initial["items"]}
    if not ids.issubset(initial_rows):
        raise ValueError("Een bonartikel bestaat niet meer.")
    keys = {_receipt_key(initial_rows[item_id]) for item_id in ids}
    if len(keys) != len(ids):
        raise ValueError("Gedeelde bonartikelidentiteit: ontkoppel niet automatisch.")
    # Match the existing manual barcode writer's advisory-lock namespace and
    # ordering. Re-read all identities after acquiring those locks.
    locks = {"ed2-receipt:" + "|".join(key) for key in keys}
    for selection in selections:
        barcode = strict_receipt_gtin_key(selection.get("gtin"))
        if not barcode:
            raise ValueError("De bevestigde barcode ontbreekt.")
        locks.add("ed2-barcode:global:" + barcode)
    for lock in sorted(locks):
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 677))"), {"key": lock})
    overview = list_all_external_articles(conn=conn)
    by_id = {row["id"]: row for row in overview["items"]}
    expected_off = {}
    manual_records = []
    family_records = []
    for target in selections:
        row = by_id.get(target["id"])
        expected = {"manual_gtin": target["manual_gtin"], "off_link_id": target["off_link_id"],
                    "barcode_free": bool(target.get("barcode_free")), "pending": bool(target.get("pending"))}
        if (not row or _receipt_key(row) != _receipt_key(initial_rows[target["id"]])
                or conflict_unlink_snapshot(row, target["product_id"], target["gtin"]) != expected):
            raise ValueError("Een gekozen koppeling is gewijzigd. Niets ontkoppeld.")
        if target["off_link_id"]:
            expected_off[target["id"]] = target["off_link_id"]
        if target["manual_gtin"]:
            retailer, label, code = _receipt_key(row)
            if any(other["id"] not in ids and _receipt_key(other) == (retailer, label, code) for other in overview["items"]):
                raise ValueError("Een gedeelde handmatige koppeling is niet volledig geselecteerd.")
            params = {"aliases": list(catalog_retailer_aliases(retailer)), "label": label, "code": code}
            records = conn.execute(text("""
                SELECT retailer_code, gtin, global_product_id, confirmed_by, confirmed_at
                FROM ed2_manual_barcodes WHERE retailer_code IN :aliases
                  AND receipt_text_normalized=:label AND external_article_code=:code FOR UPDATE
            """).bindparams(bindparam("aliases", expanding=True)), params).mappings().all()
            if (len(records) != 1 or str(records[0]["global_product_id"] or "") != target["product_id"]
                    or str(records[0]["gtin"]) != target["manual_gtin"]
                    or not records[0]["confirmed_by"] or not records[0]["confirmed_at"]):
                raise ValueError("De handmatige bevestiging is niet eenduidig. Niets ontkoppeld.")
            manual_records.append((target, dict(records[0]), label, code))
        if target.get("barcode_free"):
            retailer, label, code = _receipt_key(row)
            if any(other["id"] not in ids and _receipt_key(other) == (retailer, label, code) for other in overview["items"]):
                raise ValueError("Een gedeelde match is niet volledig geselecteerd.")
            records = conn.execute(text("""
                SELECT retailer_code, global_product_id, match_mode, confirmed_by, confirmed_at
                FROM ed2_receipt_family_links WHERE retailer_code IN :aliases
                  AND receipt_text_normalized=:label AND external_article_code=:code FOR UPDATE
            """).bindparams(bindparam("aliases", expanding=True)), {
                "aliases": list(catalog_retailer_aliases(retailer)), "label": label, "code": code,
            }).mappings().all()
            if (len(records) != 1 or str(records[0]["global_product_id"]) != target["product_id"]
                    or records[0]["match_mode"] != "same_product" or not records[0]["confirmed_by"]):
                raise ValueError("De bestaande match is niet eenduidig. Niets ontkoppeld.")
            family_records.append((dict(records[0]), label, code))
        if not target["manual_gtin"] and not target["off_link_id"] and not target.get("barcode_free"):
            raise ValueError("Deze koppeling heeft geen veilig ontkoppelbare bevestiging.")
    if expected_off:
        _deactivate_selected_off_links(conn, expected_off, overview)
    for target, old, label, code in manual_records:
        deleted = conn.execute(text("""
            DELETE FROM ed2_manual_barcodes WHERE retailer_code=:retailer
              AND receipt_text_normalized=:label AND external_article_code=:code
              AND gtin=:gtin AND global_product_id=:product
              AND confirmed_by=:confirmed_by AND confirmed_at=:confirmed_at
        """), {"retailer": old["retailer_code"], "label": label, "code": code,
                 "gtin": old["gtin"], "product": old["global_product_id"],
                 "confirmed_by": old["confirmed_by"], "confirmed_at": old["confirmed_at"]})
        if deleted.rowcount != 1:
            raise ValueError("De handmatige bevestiging is gewijzigd. Niets ontkoppeld.")
        write_authorization_audit(conn, actor_user_id=actor_id, actor_type="platform_user",
            action="catalog.ed2.manual_barcode.unlinked", object_type="ed2_manual_barcode",
            object_id="|".join((old["retailer_code"], label, code)),
            old_value={"gtin": str(old["gtin"]), "global_product_id": str(old["global_product_id"]),
                       "confirmed_by": str(old["confirmed_by"]), "confirmed_at": str(old["confirmed_at"])},
            new_value=None, reason="explicit_superuser_external_conflict_unlink")
    for old, label, code in family_records:
        deleted = conn.execute(text("""
            DELETE FROM ed2_receipt_family_links WHERE retailer_code=:retailer
              AND receipt_text_normalized=:label AND external_article_code=:code
              AND global_product_id=:product AND match_mode='same_product'
              AND confirmed_by=:confirmed_by AND confirmed_at=:confirmed_at
        """), {"retailer": old["retailer_code"], "label": label, "code": code,
                 "product": old["global_product_id"], "confirmed_by": old["confirmed_by"], "confirmed_at": old["confirmed_at"]})
        if deleted.rowcount != 1:
            raise ValueError("De bevestigde match is intussen gewijzigd.")
        write_authorization_audit(conn, actor_user_id=actor_id, actor_type="platform_user",
            action="catalog.ed2.manual_receipt_match.unlinked", object_type="ed2_receipt_family_link",
            object_id="|".join((old["retailer_code"], label, code)),
            old_value={"global_product_id": str(old["global_product_id"]), "confirmed_by": str(old["confirmed_by"]),
                       "confirmed_at": str(old["confirmed_at"]), "mode": old["match_mode"]},
            new_value=None, reason="explicit_superuser_external_conflict_unlink")
    refreshed = {row["id"]: row for row in list_all_external_articles(conn=conn)["items"]}
    if any(item_id not in refreshed or refreshed[item_id].get("link_status") != "unlinked"
           or refreshed[item_id].get("identity_status") != "not_identified"
           or any(refreshed[item_id].get(field) for field in ("manual_barcode", "article_code", "catalog_product_id", "identity_catalog_product_id", "pending_global_product_id")) for item_id in ids):
        raise ValueError("Een andere identiteitsclaim blijft bestaan. Alle wijzigingen zijn teruggedraaid.")
    return {"ok": True, "unlinked_articles": len(ids)}

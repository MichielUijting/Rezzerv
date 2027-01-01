"""One writer for explicitly confirmed sales-package evidence.

The canonical Catalogus size remains the total. No receipt, link, inventory,
identity or purchase is written by this service.
"""
from __future__ import annotations

import json
import uuid
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.services.authorization_foundation_service import write_authorization_audit
from app.services.barcode_identity_service import strict_receipt_gtin_key
from app.services.barcode_scope_service import classify_barcode_scope
from app.services.global_product_service import build_global_product_fingerprint
from app.services.package_content_service import (
    confirmed_composition, explicit_catalog_total, package_summary,
    normalized_total,
)


class SalePackageConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    units_per_pack: str = Field(max_length=20)
    amount_per_unit: str = Field(max_length=30)
    unit: str = Field(max_length=12)


class ComponentSalePackageConfirmation(SalePackageConfirmation):
    component_gtin: str = Field(max_length=14)
    component_name: str = Field(max_length=200)


def catalog_package_summary(row):
    legacy = explicit_catalog_total(row.get("size_value"), row.get("size_unit"))
    raw = row.get("sale_package_json")
    if raw:
        try:
            stored = json.loads(raw)
            package = confirmed_composition(stored["units_per_pack"], stored["amount_per_unit"], stored["unit"])
            key = strict_receipt_gtin_key(row.get("primary_gtin"))
            if (package and row.get("sale_package_component_id") and not row.get("primary_gtin")
                    and stored.get("kind") == "component_pack" and package.units_per_pack > 1
                    and strict_receipt_gtin_key(stored.get("component_gtin"))
                    and legacy and package.normalized() == legacy.normalized()):
                return {**package_summary(package, "confirmed"), "kind": "component_pack",
                        "component_product_id": row["sale_package_component_id"],
                        "component_gtin": stored["component_gtin"]}
            if (package and key and stored["gtin"] == key
                    and legacy and package.normalized() == legacy.normalized()):
                return package_summary(package, "confirmed")
        except (ValueError, KeyError, TypeError):
            pass
        return package_summary(None, "conflict")
    return package_summary(legacy, "total_only" if legacy else "unknown")


def confirm_catalog_sale_package(conn, *, product_id, gtin, composition, actor_id, source):
    package = confirmed_composition(composition.units_per_pack, composition.amount_per_unit, composition.unit)
    key = strict_receipt_gtin_key(gtin)
    if not package:
        raise ValueError("Vul een geheel aantal, geldige inhoud per stuk en inhoudseenheid in.")
    if not key or classify_barcode_scope(gtin)["scope"] != "global_candidate":
        raise ValueError("Bevestig eerst de wereldwijde barcode van deze verkoopverpakking.")
    lock = " FOR UPDATE" if conn.dialect.name == "postgresql" else ""
    row = conn.execute(text(
        "SELECT id, primary_gtin, status, name, brand, variant, size_value, size_unit, product_fingerprint, sale_package_json "
        "FROM global_products WHERE id = :id" + lock
    ), {"id": product_id}).mappings().first()
    if not row or row["status"] != "active" or strict_receipt_gtin_key(row["primary_gtin"]) != key:
        raise ValueError("De actuele Catalogusbarcode wijkt af. Er is niets opgeslagen.")
    current = catalog_package_summary(row)
    if row["sale_package_json"]:
        # Compare actual composition (including per-piece content), not only total.
        existing = confirmed_composition(current["units_per_pack"], current["amount_per_unit"], current["unit"])
        if (current["state"] == "confirmed" and existing.units_per_pack == package.units_per_pack
                and normalized_total(existing.amount_per_unit, existing.unit) == normalized_total(package.amount_per_unit, package.unit)):
            return current
        raise ValueError("Er bestaat al ander bevestigd verpakkingsbewijs. Bestaande gegevens blijven behouden.")
    size, unit = row["size_value"], row["size_unit"]
    fingerprint = row["product_fingerprint"]
    if size is not None or str(unit or "").strip():
        if normalized_total(size, unit) != package.normalized():
            raise ValueError("De totale inhoud verschilt van de Catalogus. Controleer de juiste verkoopverpakking; niets opgeslagen.")
    else:
        size, unit = package.total, package.unit
        fingerprint = build_global_product_fingerprint(row["name"], row["brand"], row["variant"], size, unit)
    facts = {**package_summary(package, "confirmed"), "gtin": key, "source": source, "actor": str(actor_id)}
    conn.execute(text(
        "UPDATE global_products SET sale_package_json = :facts, size_value = :size, size_unit = :unit, "
        "product_fingerprint = :fingerprint, updated_at = CURRENT_TIMESTAMP WHERE id = :id"
    ), {"facts": json.dumps(facts, ensure_ascii=False), "size": size, "unit": unit,
        "fingerprint": fingerprint, "id": product_id})
    saved = conn.execute(text(
        "SELECT primary_gtin, size_value, size_unit, sale_package_json FROM global_products WHERE id = :id"
    ), {"id": product_id}).mappings().first()
    if not saved or catalog_package_summary(saved)["state"] != "confirmed":
        raise ValueError("De Catalogus kan deze exacte inhoud niet opslaan. Niets opgeslagen.")
    write_authorization_audit(conn, actor_user_id=actor_id, actor_type="platform_user",
        action="catalog.sale_package.confirmed", object_type="global_product", object_id=str(product_id),
        old_value=current, new_value=facts, reason="explicit_sale_package_confirmation")
    return package_summary(package, "confirmed")

def require_matching_sale_package(conn, *, product_id, proposal):
    """Match only the same sale unit when an explicit composition is supplied."""
    lock = " FOR UPDATE" if conn.dialect.name == "postgresql" else ""
    row = conn.execute(text(
        "SELECT primary_gtin, size_value, size_unit, sale_package_json, sale_package_component_id FROM global_products WHERE id = :id" + lock
    ), {"id": product_id}).mappings().first()
    info = catalog_package_summary(row) if row else package_summary(None, "unknown")
    if info["state"] not in {"confirmed", "total_only"} or normalized_total(info["total"], info["unit"]) != normalized_total(proposal["total"], proposal["unit"]):
        raise ValueError("De verkoopverpakking van het doelartikel is niet gelijk of onvoldoende bekend. Controleer de Catalogus; niets gematcht.")
    if info["state"] == "confirmed" and (info["units_per_pack"] != proposal["units_per_pack"] or
            normalized_total(info["amount_per_unit"], info["unit"]) != normalized_total(proposal["amount_per_unit"], proposal["unit"])):
        raise ValueError("Aantal of inhoud per stuk wijkt af. Gebruik een apart verkoopartikel; niets gematcht.")

def confirm_component_sale_package(conn, *, composition, actor_id, source):
    """Create/reuse a distinct sale-unit identity. Only its component owns the GTIN.

    The barcode and component row locks serialize creation and prevent competing
    package factors. All writes are part of the caller's single transaction.
    """
    from app.services.ed2_confirmed_barcode_service import confirm_global_barcode_product
    package = confirmed_composition(composition.units_per_pack, composition.amount_per_unit, composition.unit)
    if not package or package.units_per_pack < 2:
        raise ValueError("Kies ten minste twee stuks en bevestig de inhoud per stuk.")
    component_id, component_created = confirm_global_barcode_product(
        conn, barcode=composition.component_gtin, confirmed_product_name=composition.component_name)
    # This existing writer locks the component and refuses any contradictory
    # established total or composition. It only fills missing evidence.
    confirm_catalog_sale_package(conn, product_id=component_id, gtin=composition.component_gtin,
        composition=SalePackageConfirmation(units_per_pack="1", amount_per_unit=composition.amount_per_unit,
                                            unit=composition.unit), actor_id=actor_id, source=source)
    component = conn.execute(text(
        "SELECT name, brand, variant, category FROM global_products WHERE id=:id"
    ), {"id": component_id}).mappings().one()
    key = strict_receipt_gtin_key(composition.component_gtin)
    rows = conn.execute(text(
        "SELECT id, status, primary_gtin, size_value, size_unit, sale_package_json, sale_package_component_id "
        "FROM global_products WHERE sale_package_component_id=:id FOR UPDATE"
    ), {"id": component_id}).mappings().all()
    for row in rows:
        info = catalog_package_summary(row)
        if info["state"] != "confirmed" or info.get("component_gtin") != key:
            raise ValueError("Een bestaande verpakkingsrelatie is onduidelijk. Niets gewijzigd.")
        if info["units_per_pack"] == package.units_per_pack:
            if row["status"] != "active" or normalized_total(info["total"], info["unit"]) != package.normalized():
                raise ValueError("De bestaande verkoopverpakking wijkt af. Niets gewijzigd.")
            return {"global_product_id": row["id"], "catalog_product_created": False,
                    "component_product_created": component_created, "component_product_id": component_id}
    product_id = str(uuid.uuid4())
    name = f'{component["name"]} ({package.units_per_pack} stuks)'
    facts = {**package_summary(package, "confirmed"), "kind": "component_pack",
             "component_gtin": key, "source": source, "actor": str(actor_id)}
    # Deliberately no generic name fingerprint: name or volume alone is not
    # proof that a different unbarcoded product is this exact multipack.
    conn.execute(text("""
        INSERT INTO global_products (id, primary_gtin, name, brand, variant, category,
            size_value, size_unit, product_fingerprint, source, status, created_at, updated_at,
            sale_package_json, sale_package_component_id)
        VALUES (:id, NULL, :name, :brand, :variant, :category, :size, :unit, NULL,
            'ed2_component_sale_package', 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :facts, :component)
    """), {"id": product_id, "name": name, "brand": component["brand"], "variant": component["variant"],
           "category": component["category"], "size": package.total, "unit": package.unit,
           "facts": json.dumps(facts, ensure_ascii=False), "component": component_id})
    saved = conn.execute(text(
        "SELECT primary_gtin, size_value, size_unit, sale_package_json, sale_package_component_id "
        "FROM global_products WHERE id=:id"
    ), {"id": product_id}).mappings().one()
    if catalog_package_summary(saved)["state"] != "confirmed":
        raise ValueError("De verkoopverpakking kon niet exact worden opgeslagen. Niets gewijzigd.")
    write_authorization_audit(conn, actor_user_id=actor_id, actor_type="platform_user",
        action="catalog.sale_package.component_confirmed", object_type="global_product", object_id=product_id,
        old_value=None, new_value={**facts, "component_product_id": component_id},
        reason="explicit_component_sale_package_confirmation")
    return {"global_product_id": product_id, "catalog_product_created": True,
            "component_product_created": component_created, "component_product_id": component_id}

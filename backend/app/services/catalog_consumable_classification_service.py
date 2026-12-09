"""Central explicit Ja/Nee decisions; never infer a decision from taxonomy or a household."""
from __future__ import annotations

from sqlalchemy import text


class CatalogConsumableConflict(ValueError):
    pass


def read_catalog_consumable(conn, product_id: str) -> dict:
    row = conn.execute(text("""
        SELECT gp.id, gp.name, d.version, d.consumable,
               d.confirmed_by, d.evidence, d.confirmed_at
        FROM global_products gp
        LEFT JOIN global_product_consumable_decisions d
          ON d.global_product_id = gp.id
         AND d.version = (SELECT MAX(h.version)
                            FROM global_product_consumable_decisions h
                           WHERE h.global_product_id = gp.id)
        WHERE gp.id = :id AND LOWER(COALESCE(gp.status, 'active')) = 'active'
    """), {"id": product_id}).mappings().first()
    if not row:
        raise CatalogConsumableConflict("Actief Catalogusartikel ontbreekt.")
    return {
        "global_product_id": str(row["id"]), "name": str(row["name"]),
        "version": int(row["version"] or 0),
        "consumable": None if row["consumable"] is None else bool(row["consumable"]),
        "confirmed_by": row["confirmed_by"], "evidence": row["evidence"],
        "confirmed_at": str(row["confirmed_at"]) if row["confirmed_at"] else None,
    }


def confirm_catalog_consumable(conn, *, product_id: str, expected_name: str,
                               expected_version: int, consumable: bool,
                               actor_id: str, evidence: str) -> dict:
    """Append an explicit decision in the owning transaction, with optimistic locking."""
    actor = str(actor_id or "").strip()
    proof = str(evidence or "").strip()
    if not actor or not proof or len(proof) > 500 or not isinstance(consumable, bool):
        raise ValueError("Een bevoegde beoordelaar, Ja/Nee en onderbouwing zijn vereist.")
    if not isinstance(expected_version, int) or isinstance(expected_version, bool) or expected_version < 0:
        raise ValueError("Ongeldige verwachte beslisversie.")
    if conn.dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(639643644)"))
        conn.execute(text("SELECT id FROM global_products WHERE id=:id FOR UPDATE"),
                     {"id": product_id}).all()
    current = read_catalog_consumable(conn, product_id)
    if current["name"] != expected_name or current["version"] != expected_version:
        raise CatalogConsumableConflict("Artikel of classificatie is gewijzigd; laad opnieuw.")
    if current["consumable"] is consumable:
        return current
    conn.execute(text("""
        INSERT INTO global_product_consumable_decisions
            (global_product_id, version, consumable, confirmed_by, evidence)
        VALUES (:id, :version, :value, :actor, :evidence)
    """), {"id": product_id, "version": expected_version + 1,
           "value": consumable, "actor": actor, "evidence": proof})
    return read_catalog_consumable(conn, product_id)

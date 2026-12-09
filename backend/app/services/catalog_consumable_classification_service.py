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
    _append_decision(conn, product_id, expected_version, consumable, actor, proof)
    from app.services.article_synonym_service import confirmed_pairs
    from app.services.synonym_classification_inheritance_service import propagate_consumable_for_groups
    report = propagate_consumable_for_groups(conn, confirmed_pairs(conn), {product_id}, actor)
    result = read_catalog_consumable(conn, product_id)
    if report["conflicts"]:
        result["conflicts"] = report["conflicts"]
    return result


def _append_decision(conn, product_id, expected_version, consumable, actor, proof):
    conn.execute(text("""
        INSERT INTO global_product_consumable_decisions
            (global_product_id, version, consumable, confirmed_by, evidence)
        VALUES (:id, :version, :value, :actor, :evidence)
    """), {"id": product_id, "version": expected_version + 1,
           "value": consumable, "actor": actor, "evidence": proof})

def copy_catalog_consumable(conn, *, source_id, target_id, source_version,
                            target_version, actor_id, explicit=False,
                            related_event_id=None):
    """Reuse the same append-only writer, under the synonym transaction lock."""
    from app.services.article_classification_sync_monitor import record_sync_event
    source = read_catalog_consumable(conn, source_id)
    target = read_catalog_consumable(conn, target_id)
    if (source_id == target_id or source["consumable"] is None
            or source["version"] != source_version or target["version"] != target_version
            or not str(actor_id or "").strip()):
        raise CatalogConsumableConflict("Verbruiksclassificatie gewijzigd; beoordeel opnieuw.")
    if target["consumable"] is source["consumable"]:
        return 0
    if target["consumable"] is not None and not explicit:
        raise CatalogConsumableConflict("Afwijkende bevestigde waarde vereist een expliciete keuze.")
    operation = "explicit_synonym_review" if explicit else "synonym_inheritance"
    _append_decision(conn, target_id, target_version, source["consumable"], str(actor_id),
                     f"{operation}: Catalogusartikel {source_id}, beslisversie {source_version}")
    record_sync_event(conn, source_id=source_id, target_id=target_id, system="CON",
                      code="yes" if source["consumable"] else "no",
                      reference=str(source_version), decision_version=target_version + 1,
                      status="processed", reason="Bevestigde verbruiksclassificatie overgenomen.",
                      actor_id=actor_id, operation=operation, related_event_id=related_event_id)
    return 1

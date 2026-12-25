"""
Gezaghebbende koppelingen tussen winkelartikelen/bonteksten en global_products.

Domeinregel:
- Externe databases bepaalt en bevestigt de koppeling.
- Kassa en Uitpakken mogen deze koppeling later alleen uitlezen.
- Deze service zoekt niet in Open Food Facts.
- Deze service maakt geen household_article of voorraadmutatie aan.

Schemaregel:
- Alembic is de enige runtime-authority voor external_article_product_links.
- Deze service leest en schrijft domeindata, maar maakt of wijzigt geen schema.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any, Mapping, Optional

from sqlalchemy import bindparam, inspect, text

from app.services.global_product_service import build_global_product_fingerprint
from app.services.gtin_validation_service import is_valid_gtin
from app.services.product_inventory_group_store import (
    link_global_product_to_inventory_group_with_connection,
)


CONFIRMED_STATUS = "confirmed"
INACTIVE_STATUS = "inactive"
CLASSIFICATION_PENDING_STATUS = "classification_pending"


def normalize_external_link_retailer_code(value: Any) -> str:
    """Normaliseer een winkelcode tot een stabiele technische sleutel."""
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower())
    return normalized.strip("-")


def normalize_external_link_article_code(value: Any) -> str:
    """Normaliseer een winkelartikelcode zonder betekenisvolle tekens te verliezen."""
    return re.sub(r"\s+", "", str(value or "").strip().lower())


def normalize_external_link_receipt_text(value: Any) -> str:
    """Normaliseer bontekst uitsluitend als stabiele sleutel."""
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^a-zA-Z0-9]+", " ", normalized.lower())
    return " ".join(normalized.split())


def _complete_global_product_link_data(conn, global_product_id: str) -> dict[str, Any]:
    product_id = str(global_product_id or "").strip()
    if not product_id:
        return {"complete": False, "reason": "global_product_id ontbreekt"}

    row = conn.execute(
        text(
            """
            SELECT
                gp.id,
                gp.name,
                COALESCE(gp.source, '') AS product_source,
                COALESCE(gp.primary_gtin, '') AS primary_gtin,
                EXISTS (
                    SELECT 1
                    FROM product_identities pi
                    WHERE pi.global_product_id = gp.id
                      AND pi.identity_type = 'gtin'
                      AND pi.identity_value = gp.primary_gtin
                ) AS has_matching_gtin_identity,
                EXISTS (
                    SELECT 1
                    FROM product_group_memberships pgm
                    JOIN product_inventory_groups pig
                      ON pig.inventory_group_key = pgm.inventory_group_key
                    WHERE pgm.global_product_id = gp.id
                      AND COALESCE(pgm.active, 1) = 1
                      AND pgm.inventory_group_key LIKE 'gpc:%'
                      AND pig.gpc_brick_code = substr(pgm.inventory_group_key, 5)
                      AND pig.source LIKE 'gs1_gpc_%'
                      AND COALESCE(pig.active, 1) = 1
                ) AS has_active_official_gpc
            FROM global_products gp
            WHERE gp.id = :global_product_id
            LIMIT 1
            """
        ),
        {"global_product_id": product_id},
    ).mappings().first()

    if not row:
        return {"complete": False, "reason": "Het universele artikel bestaat niet"}

    product_source = str(row.get("product_source") or "").strip().lower()
    primary_gtin = str(row.get("primary_gtin") or "").strip()
    has_valid_primary_gtin = is_valid_gtin(primary_gtin)
    has_matching_gtin_identity = bool(row.get("has_matching_gtin_identity"))
    has_active_official_gpc = bool(row.get("has_active_official_gpc"))
    is_generic_catalog_product = product_source == "external_databases_generic"

    reasons = []
    if is_generic_catalog_product:
        if primary_gtin:
            reasons.append("generiek Catalogusartikel mag geen GTIN/EAN dragen")
        if not has_active_official_gpc:
            reasons.append("officieel GS1 GPC-Producttype ontbreekt")
    else:
        if not has_valid_primary_gtin:
            reasons.append("geldige GTIN/EAN ontbreekt")
        if not has_matching_gtin_identity:
            reasons.append("bijpassende GTIN-identiteit ontbreekt")
        if not has_active_official_gpc:
            reasons.append("officieel GS1 GPC-Producttype ontbreekt")

    return {
        "complete": not reasons,
        "reason": "; ".join(reasons),
        "link_mode": "generic" if is_generic_catalog_product else "exact",
        "product_source": product_source,
        "primary_gtin": primary_gtin,
        "has_valid_primary_gtin": has_valid_primary_gtin,
        "has_matching_gtin_identity": has_matching_gtin_identity,
        "has_active_official_gpc": has_active_official_gpc,
        "is_generic_catalog_product": is_generic_catalog_product,
    }


def _require_complete_global_product_link(conn, global_product_id: str) -> dict[str, Any]:
    result = _complete_global_product_link_data(conn, global_product_id)
    if not result.get("complete"):
        raise ValueError(
            "Kassabonartikel kan niet worden gekoppeld: "
            + str(result.get("reason") or "artikelgegevens incompleet")
        )
    return result


def _active_official_gpc_membership(conn, global_product_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        text(
            """
            SELECT
                pgm.inventory_group_key,
                pgm.comparison_group_key,
                pgm.confidence,
                pgm.source AS membership_source,
                pgm.confirmed_by_user,
                pig.gpc_brick_code
            FROM product_group_memberships pgm
            JOIN product_inventory_groups pig
              ON pig.inventory_group_key = pgm.inventory_group_key
            WHERE pgm.global_product_id = :global_product_id
              AND COALESCE(pgm.active, 1) = 1
              AND pgm.inventory_group_key LIKE 'gpc:%'
              AND pig.gpc_brick_code = substr(pgm.inventory_group_key, 5)
              AND pig.source LIKE 'gs1_gpc_%'
              AND COALESCE(pig.active, 1) = 1
            ORDER BY pgm.updated_at DESC, pgm.created_at DESC
            LIMIT 1
            """
        ),
        {"global_product_id": global_product_id},
    ).mappings().first()
    return dict(row) if row else None


def _valid_gtin_identities(conn, global_product_id: str) -> list[str]:
    rows = conn.execute(
        text(
            """
            SELECT identity_value, COALESCE(is_primary, FALSE) AS is_primary
            FROM product_identities
            WHERE global_product_id = :global_product_id
              AND identity_type = 'gtin'
            ORDER BY COALESCE(is_primary, FALSE) DESC, created_at, id
            """
        ),
        {"global_product_id": global_product_id},
    ).mappings().all()
    return [
        str(row.get("identity_value") or "").strip()
        for row in rows
        if is_valid_gtin(row.get("identity_value"))
    ]


def _copy_gpc_assignment(
    conn,
    *,
    source_global_product_id: str,
    target_global_product_id: str,
    membership: dict[str, Any],
) -> None:
    source_assignment = conn.execute(
        text(
            """
            SELECT brick_code, assignment_source, confidence
            FROM global_product_gpc_bricks
            WHERE global_product_id = :global_product_id
            LIMIT 1
            """
        ),
        {"global_product_id": source_global_product_id},
    ).mappings().first()

    brick_code = str(
        (source_assignment or {}).get("brick_code")
        or membership.get("gpc_brick_code")
        or ""
    ).strip()
    if not brick_code:
        return
    membership_source = str(membership.get("membership_source") or "").lower()
    assignment_source = str(
        (source_assignment or {}).get("assignment_source")
        or ("manual" if "manual" in membership_source else "external")
    ).strip()
    confidence = float(
        (source_assignment or {}).get("confidence")
        or membership.get("confidence")
        or 1.0
    )
    conn.execute(
        text(
            """
            INSERT INTO global_product_gpc_bricks (
                global_product_id,
                brick_code,
                assignment_source,
                confidence,
                migrated_from,
                updated_at
            ) VALUES (
                :global_product_id,
                :brick_code,
                :assignment_source,
                :confidence,
                'invalid_gtin_exact_link_repair',
                CURRENT_TIMESTAMP
            )
            ON CONFLICT(global_product_id) DO UPDATE SET
                brick_code = excluded.brick_code,
                assignment_source = excluded.assignment_source,
                confidence = excluded.confidence,
                migrated_from = excluded.migrated_from,
                updated_at = CURRENT_TIMESTAMP
            """
        ),
        {
            "global_product_id": target_global_product_id,
            "brick_code": brick_code,
            "assignment_source": assignment_source,
            "confidence": max(0.0, min(confidence, 1.0)),
        },
    )


def _repair_invalid_exact_product(conn, global_product_id: str) -> dict[str, Any]:
    product_id = str(global_product_id or "").strip()
    product = conn.execute(
        text(
            """
            SELECT
                id, name, COALESCE(primary_gtin, '') AS primary_gtin,
                COALESCE(source, '') AS source
            FROM global_products
            WHERE id = :global_product_id
              AND lower(COALESCE(status, 'active')) = 'active'
            LIMIT 1
            """
        ),
        {"global_product_id": product_id},
    ).mappings().first()
    if not product:
        return {"repaired": False, "reason": "product_missing"}

    source = str(product.get("source") or "").strip().lower()
    invalid_gtin = str(product.get("primary_gtin") or "").strip()
    if source == "external_databases_generic" or not invalid_gtin or is_valid_gtin(invalid_gtin):
        return {"repaired": False, "reason": "not_invalid_exact"}

    membership = _active_official_gpc_membership(conn, product_id)
    if not membership:
        return {"repaired": False, "reason": "official_gpc_missing"}

    valid_identities = _valid_gtin_identities(conn, product_id)
    if valid_identities:
        promoted_gtin = valid_identities[0]
        conn.execute(
            text(
                """
                UPDATE global_products
                SET primary_gtin = :primary_gtin,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :global_product_id
                """
            ),
            {"global_product_id": product_id, "primary_gtin": promoted_gtin},
        )
        conn.execute(
            text(
                """
                UPDATE product_identities
                SET is_primary = CASE
                    WHEN identity_type = 'gtin' AND identity_value = :primary_gtin
                    THEN TRUE ELSE FALSE
                END,
                updated_at = CURRENT_TIMESTAMP
                WHERE global_product_id = :global_product_id
                  AND identity_type = 'gtin'
                """
            ),
            {"global_product_id": product_id, "primary_gtin": promoted_gtin},
        )
        return {
            "repaired": True,
            "mode": "promoted_valid_gtin",
            "global_product_id": product_id,
            "primary_gtin": promoted_gtin,
            "redirected_links": 0,
        }

    product_name = " ".join(str(product.get("name") or "").strip().split())
    if not product_name:
        return {"repaired": False, "reason": "product_name_missing"}

    generic_fingerprint = build_global_product_fingerprint(product_name)
    existing_generic = conn.execute(
        text(
            """
            SELECT id
            FROM global_products
            WHERE id <> :global_product_id
              AND lower(COALESCE(status, 'active')) = 'active'
              AND COALESCE(trim(primary_gtin), '') = ''
              AND product_fingerprint = :product_fingerprint
            LIMIT 1
            """
        ),
        {
            "global_product_id": product_id,
            "product_fingerprint": generic_fingerprint,
        },
    ).mappings().first()

    replacement_id = str((existing_generic or {}).get("id") or "").strip()
    if replacement_id:
        existing_membership = _active_official_gpc_membership(conn, replacement_id)
        existing_group = str((existing_membership or {}).get("inventory_group_key") or "").strip()
        required_group = str(membership.get("inventory_group_key") or "").strip()
        if existing_group and existing_group != required_group:
            return {"repaired": False, "reason": "generic_product_gpc_conflict"}

        conn.execute(
            text(
                """
                DELETE FROM product_identities
                WHERE global_product_id = :global_product_id
                  AND identity_type = 'gtin'
                """
            ),
            {"global_product_id": replacement_id},
        )
        conn.execute(
            text(
                """
                UPDATE global_products
                SET primary_gtin = NULL,
                    brand = NULL,
                    variant = NULL,
                    category = NULL,
                    size_value = NULL,
                    size_unit = NULL,
                    image_url = NULL,
                    product_fingerprint = :product_fingerprint,
                    source = 'external_databases_generic',
                    status = 'active',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :global_product_id
                """
            ),
            {
                "global_product_id": replacement_id,
                "product_fingerprint": generic_fingerprint,
            },
        )

        linked = link_global_product_to_inventory_group_with_connection(
            conn,
            global_product_id=replacement_id,
            inventory_group_key=required_group,
            comparison_group_key=(
                str(membership.get("comparison_group_key") or "").strip()
                or required_group
            ),
            confidence=float(membership.get("confidence") or 1.0),
            source="external_databases_generic",
            confirmed_by_user=True,
        )
        if not linked.get("ok"):
            return {"repaired": False, "reason": str(linked.get("error") or "membership_copy_failed")}
        _copy_gpc_assignment(
            conn,
            source_global_product_id=product_id,
            target_global_product_id=replacement_id,
            membership=membership,
        )
        redirected = conn.execute(
            text(
                """
                UPDATE external_article_product_links
                SET global_product_id = :replacement_id,
                    confirmed_by = 'external_databases_generic_link',
                    updated_at = CURRENT_TIMESTAMP
                WHERE global_product_id = :global_product_id
                  AND status = 'confirmed'
                """
            ),
            {"replacement_id": replacement_id, "global_product_id": product_id},
        )
        conn.execute(
            text(
                """
                DELETE FROM product_identities
                WHERE global_product_id = :global_product_id
                  AND identity_type = 'gtin'
                """
            ),
            {"global_product_id": product_id},
        )
        conn.execute(
            text(
                """
                UPDATE global_products
                SET status = 'deleted',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :global_product_id
                """
            ),
            {"global_product_id": product_id},
        )
        return {
            "repaired": True,
            "mode": "redirected_to_existing_generic",
            "global_product_id": replacement_id,
            "redirected_links": int(redirected.rowcount or 0),
        }

    conn.execute(
        text(
            """
            DELETE FROM product_identities
            WHERE global_product_id = :global_product_id
              AND identity_type = 'gtin'
            """
        ),
        {"global_product_id": product_id},
    )
    conn.execute(
        text(
            """
            UPDATE global_products
            SET primary_gtin = NULL,
                brand = NULL,
                variant = NULL,
                category = NULL,
                size_value = NULL,
                size_unit = NULL,
                image_url = NULL,
                product_fingerprint = :product_fingerprint,
                source = 'external_databases_generic',
                status = 'active',
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :global_product_id
            """
        ),
        {
            "global_product_id": product_id,
            "product_fingerprint": generic_fingerprint,
        },
    )
    redirected = conn.execute(
        text(
            """
            UPDATE external_article_product_links
            SET confirmed_by = 'external_databases_generic_link',
                updated_at = CURRENT_TIMESTAMP
            WHERE global_product_id = :global_product_id
              AND status = 'confirmed'
            """
        ),
        {"global_product_id": product_id},
    )
    return {
        "repaired": True,
        "mode": "converted_in_place_to_generic",
        "global_product_id": product_id,
        "redirected_links": int(redirected.rowcount or 0),
    }


def reconcile_incomplete_confirmed_external_links(conn) -> dict[str, int]:
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT global_product_id
            FROM external_article_product_links
            WHERE status = 'confirmed'
            ORDER BY global_product_id
            """
        )
    ).mappings().all()

    stats = {
        "checked_products": 0,
        "repaired_to_generic_products": 0,
        "promoted_valid_gtin_products": 0,
        "redirected_links": 0,
        "deactivated_links": 0,
    }

    for row in rows:
        product_id = str(row.get("global_product_id") or "").strip()
        if not product_id:
            continue
        stats["checked_products"] += 1
        completeness = _complete_global_product_link_data(conn, product_id)
        if completeness.get("complete"):
            continue

        if (
            completeness.get("link_mode") == "exact"
            and completeness.get("primary_gtin")
            and not completeness.get("has_valid_primary_gtin")
            and completeness.get("has_active_official_gpc")
        ):
            repair = _repair_invalid_exact_product(conn, product_id)
            if repair.get("repaired"):
                mode = str(repair.get("mode") or "")
                if mode == "promoted_valid_gtin":
                    stats["promoted_valid_gtin_products"] += 1
                else:
                    stats["repaired_to_generic_products"] += 1
                stats["redirected_links"] += int(repair.get("redirected_links") or 0)
                repaired_id = str(repair.get("global_product_id") or product_id)
                if _complete_global_product_link_data(conn, repaired_id).get("complete"):
                    continue

        deactivated = conn.execute(
            text(
                """
                UPDATE external_article_product_links
                SET status = 'inactive',
                    updated_at = CURRENT_TIMESTAMP
                WHERE global_product_id = :global_product_id
                  AND status = 'confirmed'
                """
            ),
            {"global_product_id": product_id},
        )
        stats["deactivated_links"] += int(deactivated.rowcount or 0)

    return stats


def deactivate_incomplete_confirmed_external_links(conn) -> int:
    """Compatibility wrapper for older callers."""
    return int(
        reconcile_incomplete_confirmed_external_links(conn).get(
            "deactivated_links", 0
        )
    )


def ensure_external_article_product_link_schema(conn) -> None:
    """Legacy compatibility shim; schema authority lives exclusively in Alembic."""
    del conn


def _serialize_external_article_product_link(
    row: Optional[Mapping[str, Any]],
) -> Optional[dict[str, Any]]:
    if not row:
        return None
    return {
        "id": str(row.get("id") or ""),
        "retailer_code": str(row.get("retailer_code") or ""),
        "receipt_text_normalized": str(row.get("receipt_text_normalized") or ""),
        "external_article_code": str(row.get("external_article_code") or ""),
        "global_product_id": str(row.get("global_product_id") or ""),
        "global_product_name": row.get("global_product_name"),
        "primary_gtin": str(row.get("primary_gtin") or ""),
        "status": str(row.get("status") or ""),
        "confirmed_by": row.get("confirmed_by"),
        "confirmed_at": row.get("confirmed_at"),
        "source_candidate_id": row.get("source_candidate_id"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def save_external_article_product_link(
    conn,
    *,
    retailer_code: Any,
    global_product_id: Any,
    receipt_text: Any = None,
    external_article_code: Any = None,
    confirmed_by: Any = None,
    source_candidate_id: Any = None,
) -> dict[str, Any]:
    normalized_retailer = normalize_external_link_retailer_code(retailer_code)
    normalized_code = normalize_external_link_article_code(external_article_code)
    normalized_text = normalize_external_link_receipt_text(receipt_text)
    normalized_product_id = str(global_product_id or "").strip()
    normalized_confirmed_by = str(confirmed_by or "").strip() or None
    normalized_candidate_id = str(source_candidate_id or "").strip() or None

    if not normalized_retailer:
        raise ValueError("retailer_code ontbreekt")
    if not normalized_product_id:
        raise ValueError("global_product_id ontbreekt")
    if not normalized_code and not normalized_text:
        raise ValueError("external_article_code of receipt_text is verplicht")

    product = conn.execute(
        text(
            """
            SELECT id, name, status
            FROM global_products
            WHERE id = :global_product_id
            LIMIT 1
            """
        ),
        {"global_product_id": normalized_product_id},
    ).mappings().first()
    if not product:
        raise ValueError("Het universele artikel bestaat niet")
    if str(product.get("status") or "active").strip().lower() != "active":
        raise ValueError("Het universele artikel is niet actief")

    _require_complete_global_product_link(conn, normalized_product_id)

    conflict_conditions = []
    if normalized_code:
        conflict_conditions.append(
            "(retailer_code = :retailer_code AND external_article_code = :external_article_code)"
        )
    if normalized_text:
        conflict_conditions.append(
            "(retailer_code = :retailer_code AND receipt_text_normalized = :receipt_text_normalized)"
        )
    conflict_where = " OR ".join(conflict_conditions)

    conn.execute(
        text(
            f"""
            UPDATE external_article_product_links
            SET status = 'inactive', updated_at = CURRENT_TIMESTAMP
            WHERE status IN ('confirmed', 'classification_pending') AND ({conflict_where})
            """
        ),
        {
            "retailer_code": normalized_retailer,
            "external_article_code": normalized_code,
            "receipt_text_normalized": normalized_text,
        },
    )

    link_id = str(uuid.uuid4())
    conn.execute(
        text(
            """
            INSERT INTO external_article_product_links (
                id, retailer_code, receipt_text_normalized, external_article_code,
                global_product_id, status, confirmed_by, confirmed_at,
                source_candidate_id, created_at, updated_at
            ) VALUES (
                :id, :retailer_code, :receipt_text_normalized, :external_article_code,
                :global_product_id, 'confirmed', :confirmed_by, CURRENT_TIMESTAMP,
                :source_candidate_id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """
        ),
        {
            "id": link_id,
            "retailer_code": normalized_retailer,
            "receipt_text_normalized": normalized_text,
            "external_article_code": normalized_code,
            "global_product_id": normalized_product_id,
            "confirmed_by": normalized_confirmed_by,
            "source_candidate_id": normalized_candidate_id,
        },
    )

    saved = conn.execute(
        text(
            """
            SELECT link.*, gp.name AS global_product_name
            FROM external_article_product_links link
            JOIN global_products gp ON gp.id = link.global_product_id
            WHERE link.id = :id
            LIMIT 1
            """
        ),
        {"id": link_id},
    ).mappings().first()
    serialized = _serialize_external_article_product_link(saved)
    if not serialized:
        raise RuntimeError("De bevestigde externe artikelkoppeling kon niet worden gelezen")
    return serialized


def stage_external_article_product_link_without_gpc(
    conn,
    *,
    retailer_code: Any,
    global_product_id: Any,
    receipt_text: Any = None,
    external_article_code: Any = None,
    confirmed_by: str = "external_databases_off_pending_gpc",
) -> dict[str, Any]:
    """Persist a verified GTIN identity without claiming a complete GPC link.

    Only the Externe databases 2 user-confirmed OFF flow calls this. The row is
    NOT returned to receipt/inventory consumers until a real official GPC Brick
    has subsequently been assigned. No household or inventory row is touched.
    """
    if confirmed_by not in {"external_databases_off_pending_gpc", "external_databases_off_pending_gpc_brand_override"}:
        raise ValueError("Ongeldige herkomst voor voorlopige OFF-koppeling")
    retailer = normalize_external_link_retailer_code(retailer_code)
    code = normalize_external_link_article_code(external_article_code)
    label = normalize_external_link_receipt_text(receipt_text)
    product_id = str(global_product_id or "").strip()
    if not retailer or not product_id or not (code or label):
        raise ValueError("Winkel, bonartikel en Catalogusproduct zijn verplicht")
    completeness = _complete_global_product_link_data(conn, product_id)
    if (
        completeness.get("is_generic_catalog_product")
        or not completeness.get("has_valid_primary_gtin")
        or not completeness.get("has_matching_gtin_identity")
    ):
        raise ValueError("Een controleerbaar exact Catalogusartikel met GTIN is verplicht")
    if completeness.get("has_active_official_gpc"):
        raise ValueError("Een al geclassificeerd artikel moet volledig worden gekoppeld")
    product = conn.execute(text("""
        SELECT id, status FROM global_products WHERE id = :global_product_id LIMIT 1
    """), {"global_product_id": product_id}).mappings().first()
    if not product or str(product.get("status") or "").strip().lower() != "active":
        raise ValueError("Catalogusproduct is niet actief")

    # Retailer + bonartikelnummer is the identity when a number is present.
    # A label match for a differently numbered product must never block or
    # deactivate the selected article's confirmed/pending link.
    if code:
        identity_where = "(retailer_code = :retailer_code AND external_article_code = :external_article_code)"
    else:
        identity_where = (
            "(retailer_code = :retailer_code "
            "AND receipt_text_normalized = :receipt_text_normalized "
            "AND COALESCE(TRIM(external_article_code), '') = '')"
        )
    params = {"retailer_code": retailer, "external_article_code": code,
              "receipt_text_normalized": label, "global_product_id": product_id}
    # A partial OFF candidate must never silently demote an already confirmed
    # different product for the same retailer/code or normalized receipt text.
    active_conflict = conn.execute(text(f"""
        SELECT id FROM external_article_product_links
        WHERE status = 'confirmed' AND ({identity_where})
          AND global_product_id <> :global_product_id LIMIT 1
    """), params).mappings().first()
    if active_conflict:
        raise ValueError("Dit winkelartikel heeft al een andere bevestigde Cataloguskoppeling")
    existing = conn.execute(text(f"""
        SELECT link.*, gp.name AS global_product_name
        FROM external_article_product_links link
        JOIN global_products gp ON gp.id = link.global_product_id
        WHERE link.status = 'classification_pending' AND ({identity_where})
          AND link.global_product_id = :global_product_id
        ORDER BY link.created_at DESC, link.id DESC LIMIT 1
    """), params).mappings().first()
    if existing:
        return _serialize_external_article_product_link(existing)

    conn.execute(text(f"""
        UPDATE external_article_product_links
        SET status = 'inactive', updated_at = CURRENT_TIMESTAMP
        WHERE status = 'classification_pending' AND ({identity_where})
    """), params)
    link_id = str(uuid.uuid4())
    conn.execute(text("""
        INSERT INTO external_article_product_links (
            id, retailer_code, receipt_text_normalized, external_article_code,
            global_product_id, status, confirmed_by, confirmed_at,
            source_candidate_id, created_at, updated_at
        ) VALUES (
            :id, :retailer_code, :receipt_text_normalized, :external_article_code,
            :global_product_id, 'classification_pending',
            :confirmed_by, CURRENT_TIMESTAMP,
            NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
    """), {**params, "id": link_id, "confirmed_by": confirmed_by})
    saved = conn.execute(text("""
        SELECT link.*, gp.name AS global_product_name
        FROM external_article_product_links link
        JOIN global_products gp ON gp.id = link.global_product_id
        WHERE link.id = :id LIMIT 1
    """), {"id": link_id}).mappings().first()
    serialized = _serialize_external_article_product_link(saved)
    if not serialized or serialized.get("status") != CLASSIFICATION_PENDING_STATUS:
        raise RuntimeError("Catalogusopslag kon niet worden bevestigd; transactie teruggedraaid")
    return serialized


def get_pending_classification_external_article_link(
    conn, *, retailer_code: Any, receipt_text: Any = None,
    external_article_code: Any = None,
) -> Optional[dict[str, Any]]:
    """Read staged identity for Externe databases 2, never for Kassa/Voorraad."""
    retailer = normalize_external_link_retailer_code(retailer_code)
    code = normalize_external_link_article_code(external_article_code)
    label = normalize_external_link_receipt_text(receipt_text)
    if not retailer:
        return None
    if not (code or label):
        return None
    if code:
        identity_predicate = "link.external_article_code = :identity_value"
        identity_value = code
    else:
        identity_predicate = (
            "link.receipt_text_normalized = :identity_value "
            "AND COALESCE(TRIM(link.external_article_code), '') = ''"
        )
        identity_value = label
    row = conn.execute(text(f"""
        SELECT link.*, gp.name AS global_product_name, gp.primary_gtin
        FROM external_article_product_links link
        JOIN global_products gp ON gp.id = link.global_product_id
        WHERE link.retailer_code = :retailer_code
          AND {identity_predicate}
          AND link.status = 'classification_pending'
          AND LOWER(COALESCE(gp.status, 'active')) = 'active'
        ORDER BY link.confirmed_at DESC, link.id DESC LIMIT 1
    """), {"retailer_code": retailer, "identity_value": identity_value}).mappings().first()
    if row:
        complete = _complete_global_product_link_data(conn, row.get("global_product_id"))
        if (complete.get("has_valid_primary_gtin")
                and complete.get("has_matching_gtin_identity")
                and not complete.get("is_generic_catalog_product")):
            return _serialize_external_article_product_link(row)
    return None


def has_explicitly_unlinked_off_article(
    conn, *, retailer_code: Any, receipt_text: Any = None,
    external_article_code: Any = None,
) -> bool:
    """An explicit ED2 OFF-unlink wins over historical implicit GTIN matching.

    Only the dedicated OFF bulk operation writes this marker. Re-linking the
    article creates a new confirmed row, which takes precedence over it.
    """
    retailer = normalize_external_link_retailer_code(retailer_code)
    code = normalize_external_link_article_code(external_article_code)
    label = normalize_external_link_receipt_text(receipt_text)
    if not retailer or not (code or label):
        return False
    row = conn.execute(text("""
        SELECT id FROM external_article_product_links
        WHERE retailer_code = :retailer
          AND status = 'inactive'
          AND confirmed_by = 'external_databases_off_unlinked'
          AND ((:code <> '' AND external_article_code = :code)
            OR (:label <> '' AND receipt_text_normalized = :label))
        LIMIT 1
    """), {"retailer": retailer, "code": code, "label": label}).first()
    return row is not None


def _read_saved_ed2_barcode_links(conn, normalized_retailer, normalized_text, normalized_code):
    """Read the exact saved barcode tuple for both Catalogus evidence consumers.

    Keep the result cardinality so stricter callers can reject ambiguity rather
    than falling through to a weaker identity.
    """
    if (normalized_text and inspect(conn).has_table("ed2_manual_barcodes")
        and {"global_product_id", "barcode_scope"}.issubset({
            col["name"] for col in inspect(conn).get_columns("ed2_manual_barcodes")
        })):
        from app.services.catalog_retailer_identity_keys import catalog_retailer_aliases
        saved_stmt = text("""
            SELECT s.global_product_id, s.gtin AS barcode_value,
                   s.barcode_scope, s.confirmed_by, s.confirmed_at,
                   gp.name AS global_product_name
            FROM ed2_manual_barcodes s
            JOIN global_products gp ON gp.id = s.global_product_id
            WHERE s.retailer_code IN :aliases AND s.receipt_text_normalized = :label
              AND s.external_article_code = :code
              AND gp.status = 'active'
            LIMIT 2
        """).bindparams(bindparam("aliases", expanding=True))
        saved = conn.execute(saved_stmt, {
            "aliases": list(catalog_retailer_aliases(normalized_retailer)),
            "label": normalized_text, "code": normalized_code,
        }).mappings().all()
        return saved
    return []


def get_confirmed_external_article_product_link(
    conn,
    *,
    retailer_code: Any,
    receipt_text: Any = None,
    external_article_code: Any = None,
) -> Optional[dict[str, Any]]:
    normalized_retailer = normalize_external_link_retailer_code(retailer_code)
    normalized_code = normalize_external_link_article_code(external_article_code)
    normalized_text = normalize_external_link_receipt_text(receipt_text)
    if not normalized_retailer:
        return None

    # Exact saved-barcode identity (retailer, receipt label, article code)
    # outranks legacy code-only lookups; it is never matched by label alone.
    saved = _read_saved_ed2_barcode_links(conn, normalized_retailer, normalized_text, normalized_code)
    if len(saved) == 1:
        current = saved[0]
        return {
            "global_product_id": current["global_product_id"],
            "global_product_name": current["global_product_name"],
            "primary_gtin": current["barcode_value"] if
                current["barcode_scope"] == "global_candidate" else "",
            "retailer_code": normalized_retailer, "external_article_code": normalized_code,
            "receipt_text_normalized": normalized_text, "status": "confirmed",
            "confirmed_by": current["confirmed_by"], "confirmed_at": current["confirmed_at"],
            "source_candidate_id": None,
        }

    # Strong, explicitly confirmed barcode-free tuple has identity authority
    # independent of GS1. Never infer the store barcode from the target
    # product's primary GTIN. A contradictory code-only or GTIN claim is
    # rejected by the central resolver before projection.
    if normalized_text and inspect(conn).has_table("ed2_receipt_family_links"):
        from app.services.catalog_identity_resolution_service import resolve_catalog_identity
        from app.services.catalog_retailer_identity_keys import catalog_retailer_aliases
        exact = resolve_catalog_identity(
            conn, retailer_code=normalized_retailer,
            external_article_code=normalized_code, receipt_text=normalized_text,
        )
        if exact["status"] == "conflict":
            return None
        if (exact["status"] == "matched"
                and "confirmed_receipt_tuple" in exact["evidence"]):
            matches = conn.execute(text("""
                SELECT f.global_product_id, f.confirmed_by, f.confirmed_at,
                       gp.name AS global_product_name
                FROM ed2_receipt_family_links f
                JOIN global_products gp ON gp.id=f.global_product_id
                WHERE f.retailer_code IN :aliases
                  AND f.receipt_text_normalized=:label
                  AND f.external_article_code=:code
                  AND f.global_product_id=:product
                  AND TRIM(f.confirmed_by) <> ''
                  AND LOWER(COALESCE(gp.status, 'active'))='active'
                LIMIT 2
            """).bindparams(bindparam("aliases", expanding=True)), {
                "aliases": catalog_retailer_aliases(normalized_retailer),
                "label": normalized_text, "code": normalized_code,
                "product": exact["global_product_id"],
            }).mappings().all()
            if len(matches) != 1:
                return None
            match = matches[0]
            return {
                "global_product_id": str(match["global_product_id"]),
                "global_product_name": match["global_product_name"],
                "primary_gtin": "",
                "retailer_code": normalized_retailer,
                "external_article_code": normalized_code,
                "receipt_text_normalized": normalized_text,
                "status": "confirmed",
                "source": "confirmed_receipt_tuple",
                "confirmed_by": match["confirmed_by"],
                "confirmed_at": match["confirmed_at"],
                "source_candidate_id": None,
            }

    if normalized_code:
        # This is the shared operational Catalogus identity reader. A valid
        # retailer/article-code identity is independent from GS1/CBS
        # classification. Never fall back to a receipt-text match when the
        # actual article code has no unique, proven owner.
        from app.services.catalog_identity_resolution_service import resolve_catalog_identity
        from app.services.catalog_retailer_identity_keys import catalog_retailer_aliases

        identity = resolve_catalog_identity(
            conn, retailer_code=normalized_retailer,
            external_article_code=normalized_code,
        )
        if identity["status"] != "matched":
            return None
        rows = conn.execute(
            text("""
                SELECT link.*, gp.name AS global_product_name
                FROM external_article_product_links link
                JOIN global_products gp ON gp.id = link.global_product_id
                WHERE link.retailer_code IN :retailer_aliases
                  AND link.external_article_code = :external_article_code
                  AND link.global_product_id = :global_product_id
                  AND link.status IN ('confirmed', 'classification_pending')
                  AND LOWER(COALESCE(gp.status, 'active')) = 'active'
                ORDER BY CASE WHEN link.status = 'confirmed' THEN 0 ELSE 1 END,
                         link.confirmed_at DESC, link.id DESC
                LIMIT 1
            """).bindparams(bindparam("retailer_aliases", expanding=True)),
            {
                "retailer_aliases": catalog_retailer_aliases(normalized_retailer),
                "external_article_code": normalized_code,
                "global_product_id": identity["global_product_id"],
            },
        ).mappings().first()
        return _serialize_external_article_product_link(rows) if rows else None

    if normalized_text:
        row = conn.execute(
            text(
                """
                SELECT link.*, gp.name AS global_product_name
                FROM external_article_product_links link
                JOIN global_products gp ON gp.id = link.global_product_id
                WHERE link.retailer_code = :retailer_code
                  AND link.receipt_text_normalized = :receipt_text_normalized
                  AND link.status IN ('confirmed', 'classification_pending')
                  AND lower(COALESCE(gp.status, 'active')) = 'active'
                ORDER BY CASE WHEN link.status = 'confirmed' THEN 0 ELSE 1 END,
                         link.confirmed_at DESC, link.id DESC
                LIMIT 1
                """
            ),
            {
                "retailer_code": normalized_retailer,
                "receipt_text_normalized": normalized_text,
            },
        ).mappings().first()
        if row:
            serialized = _serialize_external_article_product_link(row)
            if serialized and _complete_global_product_link_data(
                conn, serialized.get("global_product_id") or ""
            ).get("complete"):
                return serialized
    return None

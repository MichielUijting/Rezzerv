"""Explicit, household-scoped review of historical consumable classifications.

Legacy stored False/NULL values do not encode whether a user set them. Never
rewrite that history speculatively. A household administrator may explicitly
choose the classification; that decision and its audit history are persisted in
existing canonical household_article_settings alongside the article update.
All writes belong to the caller's single database transaction.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from uuid import uuid4

from sqlalchemy import text

from app.services.product_taxonomy_store import (
    infer_food_consumable_from_seed, infer_consumable_classification,
)

ORIGIN_KEY = "consumable_origin"
HISTORY_KEY = "consumable_review_history"
EXPLICIT = "explicit_user"
CATALOG_CONFIRMED = "confirmed_catalog"
MAX_HISTORY = 5000


class ReviewConflict(ValueError):
    pass


class ReviewNotFound(LookupError):
    pass


def _require_household_and_actor(household_id: str, actor_id: str | None = None):
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("Een geldig huishouden is vereist")
    if actor_id is not None and not str(actor_id).strip():
        raise ValueError("Een geauthenticeerde beoordelaar is vereist")
    return owner


def _state(value) -> str:
    if value is None:
        return "unknown"
    return "true" if bool(value) else "false"


def list_consumable_review_candidates(conn, *, household_id: str,
                                      limit: int = 10, offset: int = 0) -> dict:
    """Show uncertain legacy false/unknown items without changing data."""
    owner = _require_household_and_actor(household_id)
    if not 1 <= int(limit) <= 50 or not 0 <= int(offset) <= 100000:
        raise ValueError("Ongeldige paginering voor classificatiebeoordeling")
    params = {"household_id": owner, "origin_key": ORIGIN_KEY,
              "limit": int(limit), "offset": int(offset)}
    filter_sql = """
        FROM household_articles ha
        LEFT JOIN household_article_settings hs
          ON hs.household_article_id = ha.id AND hs.setting_key = :origin_key
        LEFT JOIN global_products gp
          ON gp.id = ha.global_product_id
         AND LOWER(COALESCE(gp.status, 'active')) = 'active'
        WHERE ha.household_id = :household_id
          AND COALESCE(ha.status, 'active') = 'active'
          AND (ha.consumable IS NULL OR ha.consumable = 0)
          AND hs.id IS NULL
    """
    count = conn.execute(text("SELECT COUNT(*) " + filter_sql), params).scalar_one()
    rows = conn.execute(text("""
        SELECT ha.id, ha.naam, ha.consumable,
               gp.id AS catalog_product_id, gp.name AS catalog_product_name
    """ + filter_sql + """
        ORDER BY CASE WHEN gp.id IS NOT NULL THEN 0 ELSE 1 END,
                 CASE WHEN ha.consumable = 0 THEN 0 ELSE 1 END,
                 LOWER(TRIM(ha.naam)), ha.id
        LIMIT :limit OFFSET :offset
    """), params).mappings().all()
    return {
        "total": int(count or 0),
        "limit": int(limit),
        "offset": int(offset),
        "items": [
            {
                "id": str(row["id"]),
                "naam": str(row.get("naam") or ""),
                "consumable": (
                    None if row.get("consumable") is None
                    else bool(row["consumable"])
                ),
                # Informational hint; neither proof of identity nor a write.
                # A confirmed, active Catalogus identity provides the more
                # reliable review hint. A hint never changes a stored False.
                "catalog_linked": bool(row.get("catalog_product_id")),
                "food_hint": infer_food_consumable_from_seed(
                    row.get("catalog_product_name")
                    if row.get("catalog_product_id") else row.get("naam")
                ) is True,
                "provenance": "unknown",
            }
            for row in rows
        ],
    }


def _read_setting(conn, article_id: str, setting_key: str):
    return conn.execute(text("""
        SELECT setting_value
        FROM household_article_settings
        WHERE household_article_id = :article_id AND setting_key = :setting_key
        FOR UPDATE
    """), {"article_id": article_id, "setting_key": setting_key}).mappings().first()


def _put_setting(conn, article_id: str, setting_key: str, value):
    conn.execute(text("""
        INSERT INTO household_article_settings (
            id, household_article_id, setting_key, setting_value,
            created_at, updated_at
        ) VALUES (
            :id, :article_id, :setting_key, :setting_value,
            CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        ON CONFLICT(household_article_id, setting_key) DO UPDATE
        SET setting_value = excluded.setting_value, updated_at = CURRENT_TIMESTAMP
    """), {
        "id": str(uuid4()),
        "article_id": article_id,
        "setting_key": setting_key,
        "setting_value": json.dumps(value, sort_keys=True),
    })


def record_explicit_consumable_review(
    conn, *, household_id: str, article_id: str,
    actor_id: str, consumable: bool, expected_state: str,
) -> dict:
    """Transactional, audited, guarded explicit choice; no stock write."""
    return _record_consumable_review(
        conn, household_id=household_id, article_id=article_id,
        actor_id=actor_id, consumable=consumable, expected_state=expected_state,
    )


def _record_consumable_review(
    conn, *, household_id: str, article_id: str, actor_id: str,
    consumable: bool, expected_state: str, catalog_source: dict | None = None,
    locked_catalog_article: dict | None = None,
) -> dict:
    """One audited household classification writer for manual and Catalogus decisions."""
    owner = _require_household_and_actor(household_id, actor_id)
    kind = CATALOG_CONFIRMED if catalog_source is not None else EXPLICIT
    identifier = str(article_id or "").strip()
    if not identifier:
        raise ValueError("Het artikel-ID is verplicht")
    if expected_state not in {"unknown", "true", "false"}:
        raise ValueError("Ongeldige verwachte classificatie")
    if not isinstance(consumable, bool):
        raise ValueError("Een expliciete Ja/Nee-keuze is verplicht")

    if locked_catalog_article is None:
        article = conn.execute(text("""
            SELECT id, consumable
            FROM household_articles
            WHERE household_id = :household_id AND id = :article_id
              AND COALESCE(status, 'active') = 'active'
            FOR UPDATE
        """), {"household_id": owner, "article_id": identifier}).mappings().first()
    else:
        # Only the internal Catalogus path passes its freshly selected and
        # locked row. The same transaction holds the household article lock.
        if (catalog_source is None or locked_catalog_article.get("id") != identifier
                or locked_catalog_article.get("household_id") != owner):
            raise ReviewConflict("Ongeldig vergrendeld classificatiebewijs")
        article = locked_catalog_article
    if not article:
        raise ReviewNotFound("Artikel ontbreekt of hoort bij een ander huishouden")
    previous = (
        None if article.get("consumable") is None
        else bool(article["consumable"])
    )
    if _state(previous) != expected_state:
        raise ReviewConflict("De classificatie is intussen gewijzigd; laad de lijst opnieuw")

    original_origin = _read_setting(conn, identifier, ORIGIN_KEY)
    origin = None
    if original_origin and original_origin.get("setting_value"):
        try:
            origin = json.loads(original_origin["setting_value"])
        except (ValueError, TypeError) as exc:
            raise ReviewConflict("De bestaande herkomst is ongeldig; geen gegevens gewijzigd") from exc
    if origin is not None and not isinstance(origin, dict):
        raise ReviewConflict("De bestaande herkomst is niet veilig te beoordelen")

    if (previous is consumable and origin and origin.get("kind") == kind
            and (catalog_source is None or all(origin.get(k) == v for k, v in catalog_source.items()))):
        return {"status": "unchanged", "article_id": identifier,
                "consumable": consumable, "provenance": kind}

    history_row = _read_setting(conn, identifier, HISTORY_KEY)
    try:
        history = json.loads(history_row["setting_value"]) if history_row else []
    except (ValueError, TypeError) as exc:
        raise ReviewConflict("Beoordelingshistorie is ongeldig; geen gegevens gewijzigd") from exc
    if not isinstance(history, list) or len(history) >= MAX_HISTORY:
        raise ReviewConflict("Beoordelingshistorie kon niet veilig worden uitgebreid")

    moment = datetime.now(timezone.utc).isoformat()
    history.append({
        "actor_id": str(actor_id).strip(),
        "at": moment,
        "old": previous,
        "new": consumable,
        "previous_provenance": origin.get("kind") if origin else None,
        **({"catalog_source": catalog_source} if catalog_source is not None else {}),
    })
    updated = conn.execute(text("""
        UPDATE household_articles
        SET consumable = :consumable, updated_at = CURRENT_TIMESTAMP
        WHERE household_id = :household_id AND id = :article_id
          AND COALESCE(status, 'active') = 'active'
    """), {
        "consumable": int(consumable),  # canonical integer 0/1 column on PostgreSQL
        "household_id": owner,
        "article_id": identifier,
    })
    if updated.rowcount != 1:
        raise ReviewConflict("Artikel is intussen gewijzigd; gehele transactie afgebroken")
    _put_setting(conn, identifier, HISTORY_KEY, history)
    _put_setting(conn, identifier, ORIGIN_KEY, {
        "kind": kind, "actor_id": str(actor_id).strip(), "at": moment,
        **(catalog_source or {}),
    })
    return {"status": "reviewed", "article_id": identifier,
            "consumable": consumable, "provenance": kind}

CLASSIFICATION_ORIGINS = {"automatic_positive", "automatic_negative", "caller_supplied"}


def record_classification_origin(
    conn, *, household_id: str, article_id: str, kind: str,
) -> None:
    """Persist a proven automatic/caller source without overwriting user provenance.

    The owning transaction has already created or classified the
    article. An explicit later administrator choice always takes precedence.
    """
    owner = _require_household_and_actor(household_id)
    identifier = str(article_id or "").strip()
    if not identifier or kind not in CLASSIFICATION_ORIGINS:
        raise ValueError("Ongeldige classificatiebron")
    conn.execute(text("""
        INSERT INTO household_article_settings (
            id, household_article_id, setting_key, setting_value,
            created_at, updated_at
        )
        SELECT :id, ha.id, :key, :value,
               CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        FROM household_articles ha
        WHERE ha.household_id = :household_id AND ha.id = :article_id
          AND ha.consumable IS NOT NULL
        ON CONFLICT (household_article_id, setting_key) DO NOTHING
    """), {
        "id": str(uuid4()),
        "article_id": identifier,
        "household_id": owner,
        "key": ORIGIN_KEY,
        "value": json.dumps({
            "kind": kind,
            "at": datetime.now(timezone.utc).isoformat(),
        }, sort_keys=True),
    })


def persist_unknown_consumable(conn, *, household_id: str, article_id: str,
                               decision: bool) -> bool:
    """One guarded automatic write for live and historical owned articles."""
    owner = _require_household_and_actor(household_id)
    if not isinstance(decision, bool):
        raise ValueError("Een bewezen Ja/Nee-classificatie is verplicht")
    changed = conn.execute(text("""
        UPDATE household_articles
        SET consumable = :consumable, updated_at = CURRENT_TIMESTAMP
        WHERE household_id = :household_id AND id = :article_id
          AND COALESCE(status, 'active') = 'active'
          AND consumable IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM household_article_settings hs
              WHERE hs.household_article_id = household_articles.id
                AND hs.setting_key IN ('consumable_origin', 'consumable_review_history')
          )
          AND NOT EXISTS (
              SELECT 1 FROM global_product_consumable_decisions d
              WHERE d.global_product_id = household_articles.global_product_id
          )
    """), {"household_id": owner, "article_id": article_id,
           "consumable": int(decision)})
    if getattr(changed, "rowcount", 0) != 1:
        return False
    record_classification_origin(
        conn, household_id=owner, article_id=article_id,
        kind="automatic_positive" if decision else "automatic_negative",
    )
    return True


def fill_unknown_catalog_consumables(conn, *, household_id: str) -> int:
    """Classify only unknown owned articles using one tri-state taxonomy authority.

    Prefer an active linked Catalogus name; when no Catalogus identity exists,
    the canonical *household article's own* name may supply a conservative
    exact consumable or durable taxonomy match. This is a hint, NEVER a product
    identity match. A dangling/inactive Catalogus link is not fallback proof.
    Existing False, explicit choices and any historical provenance are untouched.
    All writes occur within the caller's single maintenance transaction.
    """
    owner = _require_household_and_actor(household_id)
    rows = conn.execute(text("""
        SELECT ha.id, ha.naam AS article_name,
               ha.global_product_id, gp.id AS active_product_id,
               gp.name AS product_name
        FROM household_articles ha
        LEFT JOIN global_products gp
          ON gp.id = ha.global_product_id
         AND LOWER(COALESCE(gp.status, 'active')) = 'active'
        WHERE ha.household_id = :household_id
          AND COALESCE(ha.status, 'active') = 'active'
          AND ha.consumable IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM household_article_settings hs
              WHERE hs.household_article_id = ha.id
                AND hs.setting_key IN ('consumable_origin', 'consumable_review_history')
          )
        ORDER BY ha.id
        FOR UPDATE OF ha
    """), {"household_id": owner}).mappings().all()
    count = 0
    for row in rows:
        if row.get("global_product_id") and not row.get("active_product_id"):
            # Neither inactive nor dangling product links may be reinterpreted.
            continue
        name = (
            row.get("product_name") if row.get("global_product_id")
            else row.get("article_name") or row.get("product_name")
        )
        decision = infer_consumable_classification(name)
        if decision is None:
            continue
        if persist_unknown_consumable(conn, household_id=owner,
                                      article_id=str(row["id"]), decision=decision):
            count += 1
    return count


def apply_confirmed_catalog_consumable(conn, *, household_id: str, article_id: str) -> bool:
    """13B: apply only an explicit decision for the persisted exact Catalogus link.

    No product/name inference, cross-household fallback or inventory write.
    The authoritative source remains the versioned central decision. The
    current household value and its earlier manual origin are retained in
    the existing review history. A missing decision changes nothing.
    """
    owner = _require_household_and_actor(household_id)
    row = conn.execute(text("""
        SELECT ha.id, ha.household_id, ha.consumable, gp.id AS product_id,
               d.version, d.consumable AS catalog_consumable, d.confirmed_by, d.confirmed_at
        FROM household_articles ha
        JOIN global_products gp ON gp.id = ha.global_product_id
          AND LOWER(COALESCE(gp.status, 'active')) = 'active'
        JOIN global_product_consumable_decisions d ON d.global_product_id = gp.id
          AND d.version = (SELECT MAX(h.version) FROM global_product_consumable_decisions h
                           WHERE h.global_product_id = gp.id)
        WHERE ha.household_id = :household_id AND ha.id = :article_id
          AND COALESCE(ha.status, 'active') = 'active'
        FOR UPDATE OF ha
    """), {"household_id": owner, "article_id": article_id}).mappings().first()
    if not row:
        return False
    result = _record_consumable_review(
        conn, household_id=owner, article_id=article_id,
        actor_id=str(row["confirmed_by"]), consumable=bool(row["catalog_consumable"]),
        expected_state=_state(row["consumable"]),
        locked_catalog_article=dict(row),
        catalog_source={"global_product_id": str(row["product_id"]),
                        "catalog_version": int(row["version"]),
                        "catalog_confirmed_at": str(row["confirmed_at"])},
    )
    return result["status"] == "reviewed"


def sync_confirmed_catalog_consumables(conn, *, household_id: str) -> int:
    """Reconcile explicitly linked products within one server-selected household."""
    owner = _require_household_and_actor(household_id)
    ids = conn.execute(text("""
        SELECT ha.id
        FROM household_articles ha
        JOIN global_products gp ON gp.id = ha.global_product_id
          AND LOWER(COALESCE(gp.status, 'active')) = 'active'
        WHERE ha.household_id = :household_id
          AND COALESCE(ha.status, 'active') = 'active'
          AND EXISTS (SELECT 1 FROM global_product_consumable_decisions d
                      WHERE d.global_product_id = gp.id)
        ORDER BY ha.id
    """), {"household_id": owner}).scalars().all()
    return sum(apply_confirmed_catalog_consumable(
        conn, household_id=owner, article_id=str(article_id),
    ) for article_id in ids)

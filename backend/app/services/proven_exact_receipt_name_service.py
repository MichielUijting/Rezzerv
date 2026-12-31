"""Safely reuse independently confirmed receipt identity by exact name.

This is central product identity, NOT a synonym link or a household article
identity. No product, GTIN, receipt source, inventory or household is created
or modified. Automatic writes are initiated by a Superuser-only explicit POST or by
the trusted internal post-commit worker, never by a GET or a household session.

A normalized label may be reused when an independently confirmed retailer
article number OR a verified Catalogus-linked GTIN proves exactly ONE active
central Catalogus product
across ALL retailers. Any conflicting or disputed evidence fails closed.
"""
from __future__ import annotations

import re

from fastapi import HTTPException
from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError

from app.services.authorization_foundation_service import write_authorization_audit
from app.services.article_recognition_service_actor import validate_recognition_actor
from app.services.catalog_retailer_identity_keys import (
    canonical_catalog_retailer, catalog_retailer_aliases,
)
from app.services.external_article_confirmation_service import resolve_external_article_identity
from app.services.external_article_product_link_service import (
    normalize_external_link_article_code, normalize_external_link_receipt_text,
)
from app.services.external_unlinked_articles_service import list_all_external_articles
from app.services.gtin_validation_service import is_valid_gtin
from app.services.barcode_identity_service import strict_receipt_gtin_key
from app.services.barcode_scope_service import classify_barcode_scope

MAX_EXACT_NAME_BATCH = 50


def _key(store, label, number):
    retailer = canonical_catalog_retailer(store)
    name = normalize_external_link_receipt_text(label)
    code = normalize_external_link_article_code(number)
    if (not retailer or not re.fullmatch(r"[a-z0-9-]{1,80}", retailer)
            or not name or len(name) > 200 or len(code) > 100):
        return None
    return retailer, name, code


# Receipt names are compared store-neutrally ONLY for this explicitly
# authorized central matching route. The original name and store+number
# tuple remain untouched in all persisted identity records.
#
# Only remove an actual retailer's own name at the BEGINNING or END of
# its receipt line. Do not remove arbitrary interior words or another
# retailer's name (e.g. an AH-labelled brand sold at Lidl).
_RETAILER_LABEL_MARKERS = {
    "ah": (("albert", "heijn"), ("ah",)),
    "jumbo": (("jumbo",),),
    "lidl": (("lidl",),),
    "aldi": (("aldi",),),
    "plus": (("plus",),),
    "picnic": (("picnic",),),
    "dirk": (("dirk",),),
    "hoogvliet": (("hoogvliet",),),
    "vomar": (("vomar",),),
    "dekamarkt": (("dekamarkt",),),
    "spar": (("spar",),),
    "coop": (("coop",),),
    "boni": (("boni",),),
    "nettorama": (("nettorama",),),
}


def _matching_name(retailer, receipt_name):
    """Remove ONLY the receipt's own retailer name at either outer edge.

    This is a transient evidence-comparison key, never a barcode, Catalogus
    ID, receipt source, or stored retailer/name/number identity.
    """
    words = normalize_external_link_receipt_text(receipt_name).split()
    markers = _RETAILER_LABEL_MARKERS.get(canonical_catalog_retailer(retailer), ())
    while words:
        for marker in markers:
            length = len(marker)
            if len(words) <= length:
                continue  # Do not reduce a name to nothing.
            if tuple(words[:length]) == marker:
                words = words[length:]
                break
            if tuple(words[-length:]) == marker:
                words = words[:-length]
                break
        else:
            break
    return " ".join(words)


def _has_pending_catalog_claim(row):
    """Staged classification is not an independently confirmed match witness."""
    return (row.get("link_status") == "classification_pending"
            or bool(row.get("pending_global_product_id")))


def _barcode_conflict(row):
    """Only proven literal, globally scoped GTIN equivalence may clear a conflict."""
    saved = str(row.get("manual_barcode") or "").strip()
    linked = str(row.get("article_code") or "").strip()
    if not saved or not linked or saved == linked:
        return False
    saved_key = strict_receipt_gtin_key(saved)
    linked_key = strict_receipt_gtin_key(linked)
    return not (saved_key and saved_key == linked_key
                and classify_barcode_scope(saved)["scope"] == "global_candidate"
                and classify_barcode_scope(linked)["scope"] == "global_candidate")


def _confirmed_catalog_barcode(row):
    """One verified barcode for this receipt identity, never inferred by name.

    A merely saved (not Catalogus-confirmed) barcode is insufficient.
    Barcode-free family links do not inherit the central product's GTIN.
    """
    if (str(row.get("identity_status") or "") != "catalog_linked" or
            row.get("barcode_free_catalog_link") or _has_pending_catalog_claim(row)):
        return ""
    saved = str(row.get("manual_barcode") or "").strip()
    linked = str(row.get("article_code") or "").strip()
    if _barcode_conflict(row):
        return ""  # Existing conflict guard rejects inconsistent source.
    for barcode in (saved, linked):
        if barcode and is_valid_gtin(barcode):
            return barcode
    return ""


def _proven_name_targets(rows):
    """Map each exact bonnaam to one independently proven Catalogus-ID.

    Different article numbers (even in the same retailer) are intentionally
    allowed. A code-free receipt with a verified Catalogus-linked GTIN
    can also independently prove its product. Saved-only barcodes, disputed
    and competing identity claims still block the complete name group.
    A name alone never creates a product identity.
    """
    ids, witnesses, disputed = {}, {}, set()
    for row in rows:
        key = _key(row.get("retailer_code"), row.get("receipt_line_text"),
                   row.get("receipt_article_number"))
        if not key:
            continue
        retailer, original_name, code = key
        name = _matching_name(retailer, original_name)
        status = str(row.get("identity_status") or "")
        if status in {"saved_only", "review"} or _has_pending_catalog_claim(row):
            disputed.add(name)
            continue
        if status != "catalog_linked":
            if row.get("manual_barcode"):
                disputed.add(name)
            continue
        explicit = str(row.get("identity_catalog_product_id") or "").strip()
        central = str(row.get("catalog_product_id") or "").strip()
        if ((explicit and central and explicit != central) or
                not (explicit or central) or
                _barcode_conflict(row)):
            disputed.add(name)
            continue
        product_id = explicit or central
        ids.setdefault(name, set()).add(product_id)
        confirmed_barcode = _confirmed_catalog_barcode(row)
        if code or confirmed_barcode:
            witnesses.setdefault(name, []).append({
                "retailer": key[0], "receipt_article_number": code,
                "confirmed_barcode": confirmed_barcode,
                "product_id": product_id,
            })
    return {
        name: {"product_id": next(iter(product_ids)),
               "witness": sorted(witnesses[name], key=lambda w: (
                   not bool(w["receipt_article_number"]), w["retailer"],
                   w["receipt_article_number"], w["confirmed_barcode"]))[0]}
        for name, product_ids in ids.items()
        if len(product_ids) == 1 and name not in disputed
        and witnesses.get(name)
    }, disputed | {name for name, product_ids in ids.items()
                   if len(product_ids) > 1}



def confirmed_product_variant_review_reasons(rows):
    """Explain multiple distinct confirmed Catalogus identities per neutral name.

    Several barcodes attached to ONE Catalogusproduct are not a conflict.
    This is read-only presentation data, never an identity or write decision.
    """
    products_by_name = {}
    for row in rows:
        if row.get("identity_status") != "catalog_linked" or _has_pending_catalog_claim(row):
            continue
        key = _key(row.get("retailer_code"), row.get("receipt_line_text"),
                   row.get("receipt_article_number"))
        if not key:
            continue
        explicit = str(row.get("identity_catalog_product_id") or "").strip()
        central = str(row.get("catalog_product_id") or "").strip()
        if (explicit and central and explicit != central) or not (explicit or central):
            continue
        # Mirror the witness requirements of the manual confirmation route:
        # only genuinely selectable confirmed receipt identities count.
        if _barcode_conflict(row):
            continue
        barcode = _confirmed_catalog_barcode(row)
        if not (key[2] or barcode):
            continue
        product = explicit or central
        name = _matching_name(key[0], key[1])
        product_name = str(row.get("catalog_product_name") or "").strip()
        label = product_name or "Catalogusproduct"
        if barcode:
            label += " (barcode " + barcode + ")"
        products_by_name.setdefault(name, {}).setdefault(product, set()).add(label)

    reasons_by_name = {}
    for name, products in products_by_name.items():
        if len(products) < 2:
            continue
        examples = sorted(sorted(labels)[0] for labels in products.values())
        details = "; ".join(examples[:3])
        if len(examples) > 3:
            details += "; en " + str(len(examples) - 3) + " andere"
        reasons_by_name[name] = (
            "Niet automatisch gematcht: deze bonnaam hoort bij "
            + str(len(products)) + " verschillende bevestigde "
            "Catalogusproducten of uitvoeringen"
            + (": " + details if details else "")
            + ". Kies het juiste product; Inhuis kiest geen willekeurige barcode."
        )
    result = {}
    for row in rows:
        if row.get("identity_status") != "not_identified":
            continue
        key = _key(row.get("retailer_code"), row.get("receipt_line_text"),
                   row.get("receipt_article_number"))
        if not key:
            continue
        reason = reasons_by_name.get(_matching_name(key[0], key[1]))
        if reason:
            result[str(row.get("id") or "")] = reason
    return result


def _same_sku_label_variant(left, right):
    """Conservative presentation hint, NOT evidence of product equivalence.

    Work on the technical labels with punctuation and meaningful quantities
    preserved. Never remove a qualifier or a number. Only the position of
    a standalone Bio qualifier, one alphabetic compound-word boundary,
    an explicit prefix abbreviation, or an unfinished final word can produce
    this hint. The operator must confirm
    the exact source tuple through the existing Catalogus authority.
    """
    if left == right:
        return False
    a, b = left.split(), right.split()
    if abs(len(a) - len(b)) == 1:
        # A single added/removed space between alphabetic word parts is a
        # presentation hint. Do not collapse arbitrary whitespace or alter
        # numbers, units, punctuation, qualifiers, or the stored exact tuple.
        parts, joined = (a, b) if len(a) > len(b) else (b, a)
        for i in range(len(parts) - 1):
            x, y = parts[i:i + 2]
            if (min(len(x), len(y)) >= 2 and len(x + y) >= 5
                    and x.isalpha() and y.isalpha()
                    and joined == parts[:i] + [x + y] + parts[i + 2:]):
                return True
        return False
    if len(a) != len(b):
        return False
    if (len(a) == 2 and a == list(reversed(b)) and "bio" in a
            and all(word.isalpha() for word in a)):
        return True
    differences = [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if len(differences) != 1:
        return False
    i, x, y = differences[0]
    short, long = sorted((x, y), key=len)
    if short.endswith("."):
        prefix = short[:-1]
        return (len(prefix) >= 2 and prefix.isalpha()
                and long.isalpha() and long.startswith(prefix)
                and len(long) > len(prefix))
    return (i == len(a) - 1 and len(short) >= 4
            and short.isalpha() and long.isalpha()
            and len(long) > len(short) and long.startswith(short))


def same_sku_variant_review_reasons(rows):
    """Read-only same-retailer/number review in the existing Artikelbeheer.

    Return two independent sets of explanations. Only a plausible text
    variation with an independently confirmed, unambiguous product anchor
    can enter Matchen. All other unresolved variants remain in Identificeren.
    No alias or identity is inferred, and automatic matching is unchanged.
    """
    from app.integrations.retailer_receipts.normalizer import normalized_receipt_identity_label

    groups = {}
    for row in rows:
        key = _key(row.get("retailer_code"), row.get("receipt_line_text"),
                   row.get("receipt_article_number"))
        if not key or not key[2]:
            continue
        label = normalized_receipt_identity_label(key[0], row.get("receipt_line_text"))
        if not label:
            continue
        # Preserve the actual store-number value, including leading zeroes.
        number = str(row.get("receipt_article_number") or "").strip()
        groups.setdefault((key[0], number), []).append((label, row))

    matching, identifying = {}, {}
    for (_retailer, _number), entries in groups.items():
        labels = sorted({label for label, _ in entries})
        if len(labels) < 2:
            continue
        anchors, disputed = {}, False
        for label, row in entries:
            state = row.get("identity_status")
            explicit = str(row.get("identity_catalog_product_id") or "").strip()
            central = str(row.get("catalog_product_id") or "").strip()
            barcode_conflict = _barcode_conflict(row)
            if (state == "catalog_linked" and (explicit or central)
                    and not _has_pending_catalog_claim(row) and not (
                        explicit and central and explicit != central or barcode_conflict)):
                anchors.setdefault(label, set()).add(explicit or central)
            elif (state != "not_identified" or explicit or central
                  or row.get("article_code") or row.get("manual_barcode")
                  or _has_pending_catalog_claim(row)):
                disputed = True
        products = {pid for ids in anchors.values() for pid in ids}
        for label, row in entries:
            if row.get("identity_status") != "not_identified" or _has_pending_catalog_claim(row) or any(
                    row.get(field) for field in ("article_code", "manual_barcode",
                        "identity_catalog_product_id", "catalog_product_id",
                        "pending_global_product_id")):
                continue
            row_id = str(row.get("id") or "")
            if not row_id:
                continue
            # Bound expensive comparisons and text size; oversized groups stay
            # visible as review, never assumed complete for a matching proposal.
            if len(labels) > 50:
                identifying[row_id] = (
                    "Meerdere bonnamen bij hetzelfde winkelartikelnummer; "
                    "beoordeel de bronartikelen afzonderlijk."
                )
                continue
            variants = [other for other in labels if other != label]
            plausible = [other for other in variants if _same_sku_label_variant(label, other)]
            examples = "; ".join((plausible or variants)[:3])
            if not disputed and len(products) == 1 and any(other in anchors for other in plausible):
                matching[row_id] = (
                    "Mogelijke bonnaamvariant bij hetzelfde winkelartikelnummer: "
                    + examples + ". Bevestig alleen bij bewezen hetzelfde product en dezelfde verpakking."
                )
            else:
                identifying[row_id] = (
                    "Andere bonnaam bij hetzelfde winkelartikelnummer: "
                    + examples + ". Controleer product en verpakking; geen automatische koppeling."
                )
    return matching, identifying


def _candidate_plan(rows, aliases=None):
    """All unresolved shop+label+number tuples may reuse a unique proven ID.

    A PO-approved alias is directed from one exact receipt name to another
    exact name, and can only apply if that target still has the original
    unique independently proven coded identity. No transitive alias guessing.
    """
    proofs, disputed = _proven_name_targets(rows)
    aliases = aliases or {}
    candidates, blocked, without_proof = [], 0, 0
    seen = set()
    for row in rows:
        key = _key(row.get("retailer_code"), row.get("receipt_line_text"),
                   row.get("receipt_article_number"))
        if not key or key in seen or row.get("identity_status") != "not_identified":
            continue
        if (row.get("article_code") or row.get("manual_barcode") or
                row.get("identity_catalog_product_id") or
                row.get("catalog_product_id") or _has_pending_catalog_claim(row)
                or row.get("same_sku_unconfirmed_tuple")):
            blocked += 1
            continue
        seen.add(key)
        comparable_name = _matching_name(key[0], key[1])
        if comparable_name in disputed:
            blocked += 1
            continue
        proof = proofs.get(comparable_name)
        alias = aliases.get(comparable_name)
        if alias:
            target = proofs.get(alias["target_name"])
            # An explicit alias is not an override of old central claims.
            if (alias["target_name"] in disputed or not target or
                    target["product_id"] != str(alias["product_id"]) or
                    (proof and proof["product_id"] != target["product_id"])):
                blocked += 1
                continue
            proof = target
        if not proof:
            without_proof += 1
            continue
        candidates.append({
            "receipt_item_id": str(row["id"]),
            "source_key": key,
            "product_id": proof["product_id"],
            "witness": proof["witness"],
            "proof_name": alias["target_name"] if alias else comparable_name,
        })
    candidates.sort(key=lambda c: c["source_key"])
    return candidates, blocked, without_proof


def load_confirmed_bonnaam_aliases(conn):
    """Persisted central PO-reviewed receipt-name equivalences, no GET writes."""
    return {
        str(row["alias_name_normalized"]): {
            "target_name": str(row["target_name_normalized"]),
            "product_id": str(row["global_product_id"]),
        }
        for row in conn.execute(text("""
            SELECT alias_name_normalized, target_name_normalized, global_product_id
              FROM ed2_receipt_name_aliases
        """)).mappings()
    }


def confirm_bonnaam_alias(conn, *, alias_name, target_name, actor_id):
    """Confirm ONE globally applicable name alias, never overwrite old proof.

    The authorized operator explicitly declares the naming equivalence. The
    target must already have exactly one independently confirmed receipt number or verified barcode
    product. Any conflicting source/product evidence requires manual review.
    """
    if getattr(getattr(conn, "dialect", None), "name", None) != "postgresql":
        raise ValueError("Het vastleggen van bonnaamsynoniemen vereist PostgreSQL.")
    if not actor_id:
        raise ValueError("Een geautoriseerde bevestiger ontbreekt.")
    alias = normalize_external_link_receipt_text(alias_name)
    target = normalize_external_link_receipt_text(target_name)
    if (not alias or not target or alias == target or
            len(alias) > 200 or len(target) > 200):
        raise ValueError("Kies twee verschillende volledige bonnamen.")
    conn.execute(text("SELECT pg_advisory_xact_lock(639643644)"))
    rows = list_all_external_articles(conn=conn)["items"]
    proofs, disputed = _proven_name_targets(rows)
    confirmed = proofs.get(target)
    if not confirmed or target in disputed:
        raise ValueError("De doelbonnaam heeft geen unieke bevestigde bron met winkelartikelnummer of Catalogusbarcode.")
    product_id = confirmed["product_id"]
    if not _ensure_active_product(conn, product_id):
        raise ValueError("Het bewezen Catalogusproduct is niet actief.")
    source_proof = proofs.get(alias)
    if alias in disputed or (source_proof and source_proof["product_id"] != product_id):
        raise ValueError("De gekozen bonnaam heeft al een tegenstrijdige productidentiteit.")
    aliases = load_confirmed_bonnaam_aliases(conn)
    if target in aliases:
        raise ValueError("De doelbonnaam is zelf een alias: kies een bewezen originele bonnaam.")
    existing = aliases.get(alias)
    if existing:
        if existing == {"target_name": target, "product_id": product_id}:
            return {"ok": True, "already_confirmed": True,
                    "alias_name": alias, "target_name": target,
                    "catalog_product_id": product_id}
        raise ValueError("Deze bonnaam heeft al een andere bevestigde synoniemrelatie.")
    conn.execute(text("""
        INSERT INTO ed2_receipt_name_aliases
          (alias_name_normalized, target_name_normalized, global_product_id,
           confirmed_by, confirmed_at)
        VALUES (:alias, :target, :product, :actor, CURRENT_TIMESTAMP)
    """), {"alias": alias, "target": target,
           "product": product_id, "actor": actor_id})
    write_authorization_audit(
        conn, actor_user_id=actor_id, actor_type="platform_user",
        action="catalog.ed2.receipt_name_alias.confirmed",
        object_type="ed2_receipt_name_alias", object_id=alias,
        old_value=None,
        new_value={"target_name": target, "global_product_id": product_id},
        reason="explicit_authorized_global_receipt_name_alias_v1",
    )
    return {"ok": True, "already_confirmed": False,
            "alias_name": alias, "target_name": target,
            "catalog_product_id": product_id}


def _ensure_active_product(conn, product_id):
    return conn.execute(text("""
        SELECT id FROM global_products WHERE id=:product_id AND status='active'
        LIMIT 1
    """), {"product_id": product_id}).first() is not None



def _guard_explicit_same_sku_variant(conn, *, source_key, target_key, product_id):
    """Allow only the selected, independently proven exact target's claims.

    Called under the existing source/target tuple locks and retailer-code
    lock, only for an authorized human-confirmed variant. Every other
    saved barcode, pending link, or competing product remains a veto.
    No pre-existing claim is overwritten or copied to the source.
    """
    from app.services.catalog_identity_resolution_service import resolve_strict_confirmed_receipt_identity

    retailer, name, code = source_key
    target_name = target_key[1]
    params = {"aliases": list(catalog_retailer_aliases(retailer)), "name": name, "code": code}
    predicate = """
        retailer_code IN :aliases
          AND ((receipt_text_normalized=:name AND COALESCE(TRIM(external_article_code), '')=:code)
               OR external_article_code=:code)
    """
    for table, status_filter, description in (
        ("ed2_manual_barcodes", "", "bewaarde barcode"),
        ("external_article_product_links",
         " AND status IN ('confirmed', 'classification_pending')", "bestaande of wachtende koppeling"),
    ):
        # Both table names and the optional status predicate are fixed above.
        columns = "receipt_text_normalized, external_article_code, global_product_id, confirmed_by"
        if status_filter:
            columns += ", status"
        claims = conn.execute(text(
            f"SELECT {columns} FROM {table} WHERE {predicate}{status_filter} FOR UPDATE"
        ).bindparams(bindparam("aliases", expanding=True)), params).mappings().all()
        if len(claims) > 1 or any(
                claim["receipt_text_normalized"] != target_name
                or claim["external_article_code"] != code
                or str(claim.get("global_product_id") or "") != product_id
                or not str(claim.get("confirmed_by") or "").strip()
                or (status_filter and claim["status"] != "confirmed")
                for claim in claims):
            raise ValueError("Dit winkelartikelnummer heeft een tegenstrijdige " + description + ".")
    family = conn.execute(text("""
        SELECT retailer_code, receipt_text_normalized, global_product_id, confirmed_by
        FROM ed2_receipt_family_links
        WHERE retailer_code IN :aliases AND external_article_code=:code FOR UPDATE
    """).bindparams(bindparam("aliases", expanding=True)), params).mappings().all()
    if any(str(claim["global_product_id"]) != product_id
           or not str(claim.get("confirmed_by") or "").strip()
           or claim["receipt_text_normalized"] == name for claim in family):
        raise ValueError("Dit winkelartikelnummer heeft een tegenstrijdige exacte bronkoppeling.")
    if resolve_strict_confirmed_receipt_identity(
            conn, retailer_code=retailer, external_article_code=code,
            receipt_text=target_name) != product_id:
        raise ValueError("De gekozen doelbonnaam heeft niet meer dezelfde bewezen exacte Catalogusidentiteit.")


def _persist_exact_name_match(conn, *, source_key, product_id, witness, actor_id,
                              audit_action="catalog.ed2.proven_receipt_name.confirmed",
                              audit_reason="automatic_confirmed_receipt_name_v2",
                              actor_type="platform_user", confirmed_variant_target=None):
    """Store one exact retailer+name+number tuple under the central write lock.

    Receipt item numbers are NOT GTINs. A different number is no reason to
    reject an independently proven name, but existing claims on that exact
    tuple or its store-bound number are never overwritten.
    """
    validate_recognition_actor(actor_id, actor_type)
    retailer, name, code = source_key
    if not _ensure_active_product(conn, product_id):
        raise ValueError("Het bewezen Catalogusproduct is niet meer actief.")
    if audit_reason == "automatic_confirmed_receipt_name_v2" and conn.execute(text(
        "SELECT 1 FROM global_products gp WHERE id=:id AND to_jsonb(gp)->>'source'='ed2_component_sale_package'"
    ), {"id": product_id}).first():
        raise ValueError("Verkoopverpakking vereist een eigen bevestiging per winkelartikel.")
    if confirmed_variant_target is not None:
        if (actor_type != "platform_user"
                or audit_action != "catalog.ed2.manual_receipt_match.confirmed"
                or audit_reason != "explicit_same_sku_label_variant_v1"
                or not code or confirmed_variant_target[0] != retailer
                or confirmed_variant_target[2] != code
                or confirmed_variant_target[1] == name):
            raise ValueError("Bonnaamvariant vereist een expliciete bevoegde bevestiging.")
        # Reuse the canonical retailer-code lock and the existing sorted
        # exact-tuple locks. Neither a barcode nor another link is changed.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 671))"), {
            "key": "identity:" + retailer + ":" + code,
        })
    lock_keys = [source_key]
    if confirmed_variant_target is not None:
        lock_keys.append(confirmed_variant_target)
    for lock_key in sorted(lock_keys):
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 677))"), {
            "key": "ed2-receipt:" + "|".join(lock_key),
        })
    existing = conn.execute(text("""
        SELECT global_product_id, match_mode FROM ed2_receipt_family_links
        WHERE retailer_code=:retailer AND receipt_text_normalized=:name
          AND external_article_code=:code FOR UPDATE
    """), {"retailer": retailer, "name": name, "code": code}).mappings().first()
    if existing:
        if (str(existing["global_product_id"]) == product_id
                and existing["match_mode"] == "same_product"):
            return False
        raise ValueError("Het bonartikel heeft al een andere bevestigde Catalogusidentiteit.")

    if confirmed_variant_target is not None:
        _guard_explicit_same_sku_variant(
            conn, source_key=source_key, target_key=confirmed_variant_target,
            product_id=product_id,
        )
    else:
        aliases = list(catalog_retailer_aliases(retailer))
        # Store-code collisions and historically saved barcodes always override
        # name-derived suggestions. Never promote a retailer number into a GTIN.
        saved = conn.execute(text("""
            SELECT 1 FROM ed2_manual_barcodes
            WHERE retailer_code IN :aliases
              AND (receipt_text_normalized=:name AND
                    COALESCE(TRIM(external_article_code), '')=:code
                   OR (:has_code AND external_article_code=:code))
            LIMIT 1
        """).bindparams(bindparam("aliases", expanding=True)), {
            "aliases": aliases, "name": name, "code": code,
            "has_code": bool(code),
        }).first()
        if saved:
            raise ValueError("Het bonartikel heeft al een bewaarde barcode.")
        central = conn.execute(text("""
            SELECT 1 FROM external_article_product_links
            WHERE retailer_code IN :aliases
              AND status IN ('confirmed', 'classification_pending')
              AND (receipt_text_normalized=:name AND
                    COALESCE(TRIM(external_article_code), '')=:code
                   OR (:has_code AND external_article_code=:code))
            LIMIT 1
        """).bindparams(bindparam("aliases", expanding=True)), {
            "aliases": aliases, "name": name, "code": code,
            "has_code": bool(code),
        }).first()
        if central:
            raise ValueError("Het bonartikel heeft al een bestaande of wachtende koppeling.")
        if code:
            conflicting_number = conn.execute(text("""
                SELECT 1 FROM ed2_receipt_family_links
                WHERE retailer_code=:retailer AND external_article_code=:code
                  AND global_product_id<>:product LIMIT 1
            """), {"retailer": retailer, "code": code, "product": product_id}).first()
            if conflicting_number:
                raise ValueError("Dit winkelartikelnummer verwijst al naar een ander product.")

    conn.execute(text("""
        INSERT INTO ed2_receipt_family_links
          (retailer_code, receipt_text_normalized, external_article_code,
           global_product_id, match_mode, confirmed_by, confirmed_at)
        VALUES (:retailer, :name, :code, :product, 'same_product', :actor,
                CURRENT_TIMESTAMP)
    """), {
        "retailer": retailer, "name": name, "code": code,
        "product": product_id, "actor": actor_id,
    })
    write_authorization_audit(
        conn, actor_user_id=actor_id, actor_type=actor_type,
        action=audit_action,
        object_type="ed2_receipt_family_link",
        object_id="|".join(source_key),
        old_value=None,
        new_value={
            "global_product_id": product_id, "mode": "same_product",
            "receipt_article_number": code,
            "witness_store": witness["retailer"],
            "witness_article_number": witness["receipt_article_number"],
            "witness_confirmed_barcode": witness.get("confirmed_barcode") or "",
            **({"confirmed_variant_target": list(confirmed_variant_target)}
               if confirmed_variant_target is not None else {}),
        },
        reason=audit_reason,
    )
    return True


def confirm_component_package_receipt(conn, *, source, product_id, actor_id):
    """Persist only the exact confirmed sales-unit tuple, not the component GTIN."""
    key = _key(source["retailer_code"], source["receipt_text"], source["external_article_code"])
    if not key or not all(key):
        raise ValueError("Een uniek winkelartikelnummer is vereist voor deze verkoopverpakking.")
    if not _persist_exact_name_match(conn, source_key=key, product_id=product_id,
            witness={"retailer": key[0], "receipt_article_number": key[2]},
            actor_id=actor_id, audit_action="catalog.ed2.component_package.confirmed",
            audit_reason="explicit_component_sale_package_confirmation"):
        raise ValueError("Het bonartikel is intussen gekoppeld. Controleer opnieuw.")


def confirmed_receipt_match_witness(target: dict) -> tuple[str, str]:
    """Shared Matchen eligibility: a confirmed receipt SKU OR confirmed GTIN.

    An unclassified/staged receipt is not a confirmed witness; a confirmed
    barcode-free numbered receipt can be one. No barcode is inferred.
    """
    if target.get("identity_status") != "catalog_linked" or _has_pending_catalog_claim(target):
        raise ValueError("Het rechter bonartikel heeft geen bevestigde Catalogusidentiteit.")
    explicit = str(target.get("identity_catalog_product_id") or "").strip()
    central = str(target.get("catalog_product_id") or "").strip()
    if (not (explicit or central) or (explicit and central and explicit != central)
            or _barcode_conflict(target)):
        raise ValueError("De rechter Catalogusidentiteit is niet eenduidig.")
    product_id = explicit or central
    confirmed_barcode = _confirmed_catalog_barcode(target)
    if not (str(target.get("receipt_article_number") or "").strip() or confirmed_barcode):
        raise ValueError("Het rechter artikel mist onafhankelijk bevestigd codebewijs.")
    return product_id, confirmed_barcode


def manually_match_confirmed_receipt(
    conn, *, source_receipt_item_id: str, target_receipt_item_id: str,
    actor_id: str, expected_target_product_id: str | None = None,
    expected_target_gtin: str | None = None,
) -> dict:
    """Superuser chooses a receipt and an independently confirmed receipt.

    Link only the exact source tuple to the confirmed Catalogusproduct.
    No GTIN, product, name alias, receipt, household or inventory mutation.
    """
    if conn.dialect.name != "postgresql":
        raise ValueError("Handmatige centrale matches vereisen PostgreSQL.")
    if not actor_id:
        raise ValueError("Een geautoriseerde Superuser ontbreekt.")
    if (not source_receipt_item_id or not target_receipt_item_id or
            source_receipt_item_id == target_receipt_item_id):
        raise ValueError("Kies twee verschillende bonartikelen.")

    if expected_target_product_id is not None:
        # Conflict review also allows the operator to unlink a target. Lock
        # both exact tuples before re-reading the independently proven witness.
        keys = []
        for ref in (source_receipt_item_id, target_receipt_item_id):
            actual = resolve_external_article_identity(conn, ref)
            key = _key(actual.get("retailer_code"), actual.get("receipt_text"), actual.get("external_article_code"))
            if not key:
                raise ValueError("De bonartikelidentiteit is gewijzigd.")
            keys.append(key)
        if keys[0][0] == keys[1][0] and keys[0][2] and keys[0][2] == keys[1][2]:
            raise ValueError("Beoordeel een bonnaamvariant van hetzelfde winkelartikelnummer via het bestaande werkgebied Matchen.")
        for key in sorted(keys):
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 677))"), {"key": "ed2-receipt:" + "|".join(key)})

    rows = list_all_external_articles(conn=conn)["items"]
    sources = [row for row in rows if row.get("id") == source_receipt_item_id]
    targets = [row for row in rows if row.get("id") == target_receipt_item_id]
    if len(sources) != 1 or len(targets) != 1:
        raise ValueError("Een gekozen bonartikel bestaat niet meer. Vernieuw Matchen.")
    source, target = sources[0], targets[0]
    if (source.get("identity_status") != "not_identified"
            or source.get("manual_barcode") or source.get("article_code")
            or source.get("identity_catalog_product_id")
            or source.get("catalog_product_id") or _has_pending_catalog_claim(source)):
        raise ValueError("Het linker bonartikel is niet meer ongeïdentificeerd.")
    product_id, confirmed_barcode = confirmed_receipt_match_witness(target)
    if (expected_target_product_id is not None and product_id != expected_target_product_id
            or expected_target_gtin is not None and (not confirmed_barcode
                or strict_receipt_gtin_key(confirmed_barcode) != strict_receipt_gtin_key(expected_target_gtin))):
        raise ValueError("De gekozen Catalogusidentiteit of barcode is gewijzigd. Beoordeel opnieuw.")
    for row in (source, target):
        actual = resolve_external_article_identity(conn, str(row["id"]))
        from_overview = _key(row.get("retailer_code"), row.get("receipt_line_text"),
                             row.get("receipt_article_number"))
        from_source = _key(actual.get("retailer_code"), actual.get("receipt_text"),
                           actual.get("external_article_code"))
        if not from_overview or from_overview != from_source:
            raise ValueError("De bonartikelidentiteit is veranderd. Vernieuw Matchen.")
    source_key = _key(source["retailer_code"], source["receipt_line_text"],
                      source["receipt_article_number"])
    target_key = _key(target["retailer_code"], target["receipt_line_text"],
                      target["receipt_article_number"])
    if source_key == target_key:
        raise ValueError("Een bonartikel kan niet met zichzelf worden gematcht.")
    # Only the existing manual route can confirm an explicitly selected
    # same-SKU variant. Candidate hints never reach the automatic writer.
    variant_options = {}
    if (source_key[0] == target_key[0] and source_key[2]
            and source_key[2] == target_key[2]
            and str(source.get("receipt_article_number") or "").strip()
                == str(target.get("receipt_article_number") or "").strip()):
        from app.integrations.retailer_receipts.normalizer import normalized_receipt_identity_label
        variant_matches, _ = same_sku_variant_review_reasons(rows)
        if _same_sku_label_variant(
                normalized_receipt_identity_label(source_key[0], source["receipt_line_text"]),
                normalized_receipt_identity_label(target_key[0], target["receipt_line_text"])):
            if str(source["id"]) not in variant_matches:
                raise ValueError("De variant of het Catalogusbewijs is gewijzigd. Beoordeel opnieuw.")
            variant_options = {"confirmed_variant_target": target_key}

    if source.get("same_sku_unconfirmed_tuple") and not variant_options:
        raise ValueError("Dit winkelartikelnummer is alleen voor een andere bonnaam bevestigd. "
                         "Bevestig uitsluitend een bewezen variant van dezelfde bronidentiteit; "
                         "beoordeel overige gevallen via Identificeren.")

    witness = {
        "retailer": canonical_catalog_retailer(target["retailer_code"]),
        "receipt_article_number": normalize_external_link_article_code(
            target.get("receipt_article_number")),
        "confirmed_barcode": confirmed_barcode,
    }
    linked = _persist_exact_name_match(
        conn, source_key=source_key, product_id=product_id,
        witness=witness, actor_id=actor_id,
        audit_action="catalog.ed2.manual_receipt_match.confirmed",
        audit_reason=("explicit_same_sku_label_variant_v1" if variant_options
                      else "explicit_superuser_two_table_match_v1"),
        **variant_options,
    )
    return {"ok": True, "linked": int(linked), "barcode_written": False,
            "catalog_product_id": product_id}


def automatically_match_proven_exact_names(conn, *, actor_id, actor_type="platform_user",
                                         include_match_overview=False,
                                         progress_callback=None):
    """One controlled PostgreSQL batch, max 50 matches; no GET-time mutation."""
    if getattr(getattr(conn, "dialect", None), "name", None) != "postgresql":
        raise ValueError("Automatische centrale matching vereist PostgreSQL.")
    validate_recognition_actor(actor_id, actor_type)
    # Uses the same global central-identity write lock as curated-family writes.
    conn.execute(text("SELECT pg_advisory_xact_lock(639643644)"))
    # The complete ED2 projection is expensive: real local diagnostics
    # observed 15-17 seconds for 1,175 unique receipt identities. Never
    # rebuild it once for EACH candidate (previously up to 51 scans).
    # Instead collect the proof once and re-check the entire projection ONCE
    # before the first write under the same serialized batch transaction.
    # Per-row raw identity and exact-tuple database guards still run inside
    # independent savepoints and block stale or conflicting records.
    # Reuse this fully resolved, read-only identity snapshot after a zero-write
    # pass. The Matchen screen no longer needs to repeat an expensive scan.
    first_scan_options = (
        {"on_progress": lambda checked, total:
            progress_callback("controleren", checked, total)}
        if progress_callback is not None else {}
    )
    overview_rows = list_all_external_articles(conn=conn, **first_scan_options)["items"]
    candidates, ambiguous, no_proof = _candidate_plan(
        overview_rows, load_confirmed_bonnaam_aliases(conn))
    selected = candidates[:MAX_EXACT_NAME_BATCH]
    verified_by_key = {}
    if selected:
        second_scan_options = (
            {"on_progress": lambda checked, total:
                progress_callback("hercontroleren", checked, total)}
            if progress_callback is not None else {}
        )
        refreshed, _, _ = _candidate_plan(
            list_all_external_articles(conn=conn, **second_scan_options)["items"],
            load_confirmed_bonnaam_aliases(conn))
        verified_by_key = {
            (row["source_key"], row["receipt_item_id"]): row
            for row in refreshed
        }
    linked, conflicts, codefree_linked = 0, 0, 0
    for candidate in selected:
        try:
            current = verified_by_key.get(
                (candidate["source_key"], candidate["receipt_item_id"]))
            if (not current or
                    current["product_id"] != candidate["product_id"] or
                    current["witness"] != candidate["witness"] or
                    current["proof_name"] != candidate["proof_name"]):
                raise ValueError("De unieke bewijsbron is veranderd.")
            with conn.begin_nested():
                source = resolve_external_article_identity(conn, candidate["receipt_item_id"])
                if _key(source.get("retailer_code"), source.get("receipt_text"),
                        source.get("external_article_code")) != candidate["source_key"]:
                    raise ValueError("De bonartikelbron is gewijzigd.")
                if _persist_exact_name_match(
                    conn, source_key=candidate["source_key"],
                    product_id=candidate["product_id"],
                    witness=candidate["witness"], actor_id=actor_id,
                    actor_type=actor_type,
                ):
                    linked += 1
                    if not candidate["source_key"][2]:
                        codefree_linked += 1
        except (ValueError, HTTPException, IntegrityError):
            conflicts += 1
    result = {
        "ok": True, "status": "applied",
        "linked": linked, "linked_without_article_number": codefree_linked,
        "synonyms_created": 0, "barcode_written": False,
        "blocked": ambiguous + conflicts,
        "without_proof": no_proof,
        "unprocessed": max(0, len(candidates) - linked) + ambiguous + no_proof,
        "limit_reached": len(candidates) > MAX_EXACT_NAME_BATCH,
        "requires_review": bool(conflicts or ambiguous or no_proof or
                                len(candidates) > MAX_EXACT_NAME_BATCH),
    }
    # Only a completed pass with ZERO writes can be returned as the current
    # workspace. Any write requires another verification pass on fresh data.
    # The same projection already drives the authoritative candidate plan.
    if include_match_overview and linked == 0 and len(candidates) <= MAX_EXACT_NAME_BATCH:
        result["matching_overview"] = {
            "items": overview_rows, "total": len(overview_rows),
        }
    return result

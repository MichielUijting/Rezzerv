"""Superuser-only, explicitly reviewed import of spreadsheet barcode proposals.

CSV preview is read-only. Each accepted row is resolved again against the
central receipt-article identity and written through the existing ED2 service.
Never replace a confirmed barcode, use a fuzzy match or change household stock.
"""
from __future__ import annotations

import csv
import io
import hashlib
import json
import re
from urllib.parse import urlsplit
from collections import Counter
from typing import Any, Literal
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from app.api.catalog_routes import save_ed2_manual_barcode, Ed2ManualBarcodeRequest
from app.db import engine
from app.services.ed2_confirmed_barcode_service import materialize_saved_ed2_barcode
from app.services.catalog_sale_package_service import (SalePackageConfirmation, ComponentSalePackageConfirmation, confirm_catalog_sale_package,
    confirm_component_sale_package, require_matching_sale_package)
from app.services.package_content_service import confirmed_composition, package_summary, parse_sale_package, normalized_total
from app.services.external_article_confirmation_service import resolve_external_article_identity
from app.services.authorization_foundation_service import write_authorization_audit
from app.services.barcode_scope_service import classify_barcode_scope
from app.services.external_unlinked_articles_service import (
    list_all_external_articles, _overview_retailer_code, list_shared_article_purchase_context,
)
from app.services.external_article_product_link_service import (
    normalize_external_link_receipt_text,
    normalize_external_link_article_code,
)
from app.services.barcode_identity_service import validate_barcode, calculate_gtin_check_digit, strict_receipt_gtin_key
from app.services.session_request_context import resolve_current_server_session, require_platform_permission_from_session
from app.services.off_search_service import lookup_off_product_by_gtin

router = APIRouter(prefix="/api/catalog/ed2/barcode-import", tags=["catalog"])
HEADERS = ("Artikel", "Winkelketen", "Bonartikelnummer", "Art./Barcode")
MAX_BYTES = 2_000_000
MAX_ROWS = 3000
MAX_OFF_NAMES = 10
MAX_ENRICHMENT_APPROVAL = 100


# Preview never writes. Exact SKU evidence and explicitly human-confirmed
# candidates/numberless identities use the same existing central barcode writer.
ENRICHMENT_FORMAT = "inhuis-artikelverrijking-v1"
ENRICHMENT_SOURCE_FIELDS = (
    "Exportformaat", "Artikelreferentie", "Winkelcode", "Bestaande Catalogusbarcode",
    "Bestaande handmatige barcode", "Catalogusreferentie", "Catalogusnaam",
    "Identificatiestatus", "Koppelingstatus", "Omvang / gewicht",
    "Identificatie", "GS1-class.", "Reden controle",
)
ENRICHMENT_PROPOSAL_FIELDS = (
    "Voorgestelde barcode", "Gevonden productnaam", "Merk", "Variant", "Verpakking",
    "Voorgestelde Catalogusreferentie", "Bron-URL", "Onderbouwing", "Bewijsstatus",
)
ENRICHMENT_HEADERS = (*HEADERS, *ENRICHMENT_SOURCE_FIELDS, *ENRICHMENT_PROPOSAL_FIELDS)
PACKAGE_PROPOSAL_FIELDS = ("Aantal per verpakking", "Inhoud per stuk", "Inhoudseenheid")


def _package_proposal(proposal):
    values = [proposal.get(field, "") for field in PACKAGE_PROPOSAL_FIELDS]
    hint = parse_sale_package(proposal.get("Verpakking"))
    if not any(values):
        return package_summary(hint, "candidate" if hint else "unknown")
    package = confirmed_composition(*values)
    if (package is None or (hint and (
            (hint.units_per_pack is not None and hint.units_per_pack != package.units_per_pack)
            or (hint.total is not None and hint.normalized() != package.normalized())
            or (hint.amount_per_unit is not None and normalized_total(hint.amount_per_unit, hint.unit)
                != normalized_total(package.amount_per_unit, package.unit))))):
        return package_summary(None, "conflict")
    return package_summary(package, "explicit")


ENRICHMENT_STATUSES = {"bewezen", "kandidaat", "conflict", "niet_gevonden"}

# Read-only presentation contract. The status/approval authority stays the
# existing preview; the issue is never supplied by the CSV or the client.
IMPORT_ISSUES = {
    "reference_invalid": ("Artikelreferentie onduidelijk", "Exporteer de bedoelde artikelen opnieuw vanuit Identificeren.", ("identify",)),
    "source_changed": ("Artikelgegevens gewijzigd", "Controleer het actuele bonartikel en exporteer het opnieuw.", ("identify",)),
    "package_conflict": ("Verpakking onduidelijk", "Controleer het aantal stuks, de inhoud per stuk en de barcode van de verkoopverpakking.", ("identify", "catalog")),
    "proof_invalid": ("Bewijsstatus onjuist", "Corrigeer de bewijsstatus in het bestand en importeer opnieuw.", ()),
    "barcode_invalid": ("Barcode ongeldig", "Controleer de barcode op de verpakking of bij de bron. Corrigeer het bestand en importeer opnieuw.", ("identify",)),
    "proof_conflict": ("Bewijs tegenstrijdig", "Controleer welk product en welke barcode werkelijk bedoeld zijn. Corrigeer het importbestand.", ("identify",)),
    "proof_incomplete": ("Onvoldoende bewijs", "Controleer de bron, exacte productvariant, verpakking en barcode. Vul het bewijs aan of identificeer het artikel zelf.", ("identify",)),
    "barcode_present": ("Barcode al aanwezig", "Controleer de bewaarde barcode en eventuele Cataloguskoppeling in Identificeren. Vervang niets via dit importbestand.", ("identify",)),
    "barcode_diff": ("Bestaande barcode wijkt af", "Vergelijk de voorgestelde en bestaande barcode. Beoordeel de juiste verpakking en corrigeer uitsluitend een aantoonbaar onjuiste registratie.", ("identify", "catalog")),
    "catalog_diff": ("Catalogusidentiteit wijkt af", "Controleer welk Catalogusproduct werkelijk hoort bij het bonartikel. Behoud de bevestigde koppeling totdat een correctie bewezen is.", ("identify", "catalog")),
    "classification_pending": ("Classificatie ontbreekt", "Beoordeel de bestaande wachtende Cataloguskoppeling en rond de classificatie af in Artikelbeheer. Niet opnieuw koppelen.", ("identify", "catalog")),
    "identity_ambiguous": ("Artikelidentiteit onduidelijk", "Zoek het juiste bonartikel in Identificeren. Controleer winkel, artikelnummer en omschrijving voordat je opnieuw exporteert.", ("identify",)),
    "sku_conflict": ("Tegenstrijdige barcodes", "Vergelijk de barcodes bij hetzelfde winkelartikelnummer en de werkelijke verpakkingen. Corrigeer het bewijs of de onjuiste registratie.", ("identify", "catalog")),
    "linked_without_barcode": ("Cataloguskoppeling controleren", "Controleer het bestaande Catalogusproduct in Artikelbeheer. Leg geen tweede koppeling aan.", ("identify", "catalog")),
    "duplicate_row": ("Dubbele importregel", "Verwijder de dubbele voorstellen uit het importbestand en lees het opnieuw in.", ()),
}


def _import_issue(code: str | None) -> dict | None:
    if code is None:
        return None
    label, next_step, workspaces = IMPORT_ISSUES[code]
    return {"code": code, "label": label, "next_step": next_step, "workspaces": list(workspaces)}



def _export_cell(value: Any) -> str:
    """Existing CSV spreadsheet-safe representation; compare, never unescape blindly."""
    value = str(value if value is not None else "")
    return "'" + value if re.match(r"^\s*[=+@-]", value) else value


def _enrichment_snapshot(item: dict) -> dict[str, str]:
    return {name: _export_cell(value) for name, value in {
        "Artikelreferentie": item.get("id"),
        "Artikel": item.get("receipt_line_text"),
        "Winkelcode": item.get("retailer_code"),
        "Bonartikelnummer": item.get("receipt_article_number"),
        "Bestaande Catalogusbarcode": item.get("article_code"),
        "Bestaande handmatige barcode": item.get("manual_barcode"),
        "Catalogusreferentie": item.get("identity_catalog_product_id") or item.get("catalog_product_id"),
        "Catalogusnaam": item.get("catalog_product_name"),
        "Identificatiestatus": item.get("identity_status"),
        "Koppelingstatus": item.get("link_status"),
        "Omvang / gewicht": item.get("quantity_label"),
    }.items()}


def _valid_evidence_url(value: str) -> bool:
    # The URL is displayed as untrusted text; never request it server-side.
    try:
        parsed = urlsplit(value)
        return (parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
                and not any(ch.isspace() for ch in value))
    except ValueError:
        return False


def _conflict_barcode_hints(note, article_number):
    """Literal, globally scoped GTIN hints only; no attribution or approval."""
    codes = {}
    for value in re.findall(r"(?<![0-9])[0-9]{8,14}(?![0-9])", note):
        gtin_key = strict_receipt_gtin_key(value)
        if (value != article_number and gtin_key and not _is_derived_receipt_barcode(article_number, value)
                and classify_barcode_scope(value)["scope"] == "global_candidate"):
            codes[gtin_key] = value
    return codes


def _reviewable_conflict_barcode(row, identity, key, index, sku_gtins, proposal_gtins):
    proposal = row["external_proposal"]
    note = proposal["Onderbouwing"]
    if (not key[2] or len(index.get(key, [])) != 1
            or identity.get("identity_status") != "not_identified"
            or identity.get("link_status") != "unlinked" or identity.get("same_sku_unconfirmed_tuple")
            or any(identity.get(field) for field in ("manual_barcode", "article_code",
                "catalog_product_id", "identity_catalog_product_id", "pending_global_product_id"))
            or not _valid_evidence_url(proposal["Bron-URL"])
            or not 0 < len(proposal["Gevonden productnaam"]) <= 200
            or not re.search(r"(?<![\w])" + re.escape(key[2]) + r"(?![\w])", note)):
        return None
    # Only one unambiguous globally scoped clue is eligible for explicit review.
    codes = _conflict_barcode_hints(note, key[2])
    if len(codes) != 1:
        return None
    gtin_key, barcode = next(iter(codes.items()))
    if (row["gtin"] and strict_receipt_gtin_key(row["gtin"]) != gtin_key
            or (sku_gtins.get((key[0], key[2]), set()) | proposal_gtins.get((key[0], key[2]), set())) - {gtin_key}):
        return None
    return (barcode, gtin_key)


def _component_package_review(row, identity, key, index, sku_gtins, proposal_gtins, owner_lookup):
    """Offer explicit constituent confirmation, never infer a verified barcode role."""
    clue = _reviewable_conflict_barcode(row, identity, key, index, sku_gtins, proposal_gtins)
    if not clue:
        return None
    barcode, gtin_key = clue
    proposal = row["external_proposal"]
    hint = row["sale_package"]
    # A source can describe a single-unit EAN alongside a multipack. Do not
    # infer this from a product name, GTIN prefix, or the purchased quantity.
    note = re.sub(r"https?://[^\s]+", " . ", proposal["Onderbouwing"])
    claim = re.search(r"barcode\s+per\s+stuk|ean\s+per\s+stuk|"
                      r"(?:van|voor|bij)\s+(?:een|één|1)\s+(?:losse?\s+)?(?:fles(?:je)?|blik(?:je)?|stuk|eenheid|zak(?:je)?)\b",
                      note, re.I)
    count = hint.get("units_per_pack")
    if not (count and count > 1):
        # If explicit count conflicts, the product's sale-unit label is only
        # a hint; the superuser decides the true count from the original source.
        label = parse_sale_package(proposal["Verpakking"])
        count = label.units_per_pack if label else None
    if not (count and count > 1) and not claim:
        return None
    owner, ambiguous = owner_lookup(barcode)
    if ambiguous or (proposal["Voorgestelde Catalogusreferentie"] and
            (not owner or proposal["Voorgestelde Catalogusreferentie"] != owner["product_id"])):
        return None
    suggestion = hint
    if claim and count and not hint.get("amount_per_unit"):
        # Extract one measure from the single-unit statement, not from other
        # alternative multipack totals. Multiple measures remain unconfirmed.
        segment = re.split(r"[;\n]|\.\s", note[claim.start():], maxsplit=1)[0]
        measure = parse_sale_package(segment, embedded=True)
        if measure and measure.units_per_pack is None and measure.total:
            normalized = normalized_total(measure.total, measure.unit)
            base_unit = {"volume": "ml", "mass": "g", "count": "stuk"}[normalized[0]]
            composition = confirmed_composition(count, format(normalized[1], "f"), base_unit)
            if composition:
                suggestion = package_summary(composition, "candidate")
    review = {"barcode": barcode, "component_claim": bool(claim), "can_package": True,
              "product_id": owner["product_id"] if owner else "",
              "component_name": owner["product_name"] if owner else re.sub(r"\s+\d+\s*-?\s*pack\s*$", "", proposal["Gevonden productnaam"], flags=re.I),
              "package": suggestion}
    snapshot = {"source": _enrichment_snapshot(identity), "proof": proposal, "review": review}
    return {**review, "fingerprint": hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}


def _conflict_review(row, identity, key, index, sku_gtins, proposal_gtins, relation_index, owner_lookup):
    """An external note is a search hint, never a new barcode or approval.

    Find the live barcode owner and each related receipt independently.
    No conflict can join the standard/bulk approval set.
    """
    clue = _reviewable_conflict_barcode(row, identity, key, index, sku_gtins, proposal_gtins)
    if not clue:
        return None
    barcode, gtin_key = clue
    proposal = row["external_proposal"]
    by_gtin, by_product = relation_index
    owner, owner_error = owner_lookup(barcode)
    products = set(by_gtin.get(gtin_key, set()))
    if owner:
        products.add(owner["product_id"])
    if len(products) != 1:
        return None  # genuine identity ambiguity is still fail-closed
    product_id = next(iter(products))
    if proposal["Voorgestelde Catalogusreferentie"] and proposal["Voorgestelde Catalogusreferentie"] != product_id:
        return None
    from app.services.proven_exact_receipt_name_service import confirmed_receipt_match_witness
    from app.services.external_off_bulk_unlink_service import conflict_unlink_snapshot
    targets = []
    for item in by_product.get(product_id, []):
        target = {"id": str(item["id"]), "article": item["receipt_line_text"],
                  "retailer": item["retailer_code"], "article_number": item.get("receipt_article_number") or "",
                  "product_id": product_id, "product_name": item.get("catalog_product_name") or "",
                  "gtin": barcode, "manual_gtin": item.get("manual_barcode") or "",
                  "off_link_id": item.get("off_link_id") or "", "barcode_free": bool(item.get("barcode_free_catalog_link")),
                  "pending": item.get("link_status") == "classification_pending", "can_match": False,
                  "confirmed_gtin": "", "can_unlink": False}
        try:
            witness_product, witness_gtin = confirmed_receipt_match_witness(item)
            # The existing match service accepts a confirmed SKU even when
            # that exact receipt has no separately stored barcode.
            target["can_match"] = (not owner_error and witness_product == product_id
                and (not witness_gtin or strict_receipt_gtin_key(witness_gtin) == gtin_key)
                and (key[0], key[2]) != (_overview_retailer_code(item.get("retailer_code")),
                    normalize_external_link_article_code(item.get("receipt_article_number"))))
            target["confirmed_gtin"] = witness_gtin
        except ValueError:
            pass
        target["can_unlink"] = conflict_unlink_snapshot(item, product_id, barcode) is not None
        targets.append(target)
    targets.sort(key=lambda target: target["id"])
    if len(targets) > 100 or len({target["id"] for target in targets}) != len(targets):
        return None
    name = owner["product_name"] if owner else next((target["product_name"] for target in targets if target["product_name"]), "")
    # Linking needs an active exact GTIN owner, not a match witness or a
    # removable receipt relation. Matchen and unlink have their own rules.
    review = {"barcode": barcode, "product_id": product_id, "product_name": name, "targets": targets,
              "can_link": bool(owner and owner["product_id"] == product_id and not owner_error),
              "can_match": any(target["can_match"] for target in targets),
              "can_unlink": any(target["can_unlink"] for target in targets)}
    snapshot = {"source": _enrichment_snapshot(identity), "proof": proposal, "review": review}
    return {**review, "fingerprint": hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}


def _conflict_relation_index(index):
    """Index current related receipts, independently of target eligibility.

    A staged relation with an actual Catalogusbarcode identifies a product for
    review but cannot itself serve as a confirmed Matchen witness. Other
    numbered or numberless relations to that product remain visible.
    """
    by_gtin, by_product = {}, {}
    for items in index.values():
        for item in items:
            if item.get("identity_status") != "catalog_linked" and item.get("link_status") != "classification_pending":
                continue
            refs = {str(item.get(k)) for k in ("identity_catalog_product_id", "catalog_product_id", "pending_global_product_id") if item.get(k)}
            if len(refs) != 1:
                continue
            product_id = next(iter(refs))
            by_product.setdefault(product_id, []).append(item)
            barcodes = [value for value in (item.get("article_code"), item.get("manual_barcode")) if value]
            keys = {strict_receipt_gtin_key(value) for value in barcodes}
            if len(keys) == 1 and None not in keys and all(classify_barcode_scope(value)["scope"] == "global_candidate" for value in barcodes):
                by_gtin.setdefault(next(iter(keys)), set()).add(product_id)
    return by_gtin, by_product


def _lookup_conflict_owner(barcode, conn=None):
    """Same unique owner as the barcode writer; read-only during preview."""
    from app.services.ed2_confirmed_barcode_service import resolve_existing_global_barcode_owner
    if conn is None:
        with engine.connect() as read_conn:
            return _lookup_conflict_owner(barcode, read_conn)
    try:
        return resolve_existing_global_barcode_owner(conn, barcode), False
    except ValueError:
        return None, True


def _confirmed_enrichment_replay(row, identity, proposal, raw_gtin, evidence_status):
    """Recognize the same already-confirmed live receipt without a new write.

    Use the existing confirmed-receipt witness, not a second Catalogus resolver.
    A saved-only barcode, pending classification or conflicting product ID is
    never evidence of a finished link. The exact source is checked by the caller.
    """
    if identity.get("identity_status") != "catalog_linked" or identity.get("same_sku_unconfirmed_tuple"):
        return False
    from app.services.proven_exact_receipt_name_service import confirmed_receipt_match_witness
    try:
        product_id, confirmed_gtin = confirmed_receipt_match_witness(identity)
    except ValueError:
        return False
    if evidence_status == "conflict":
        # An independently resolved old conflict becomes read-only, not an
        # approval of the disputed external claim (existing contract).
        return (row["Identificatiestatus"] == "not_identified"
                and row["Koppelingstatus"] == "unlinked"
                and not any(row[name] for name in ("Catalogusreferentie", "Bestaande Catalogusbarcode", "Bestaande handmatige barcode")))
    proposed_key = strict_receipt_gtin_key(raw_gtin)
    return (evidence_status in {"bewezen", "kandidaat"}
            and bool(proposed_key and confirmed_gtin)
            and not _is_derived_receipt_barcode(row["Bonartikelnummer"], raw_gtin)
            and classify_barcode_scope(raw_gtin)["scope"] == "global_candidate"
            and classify_barcode_scope(confirmed_gtin)["scope"] == "global_candidate"
            and proposed_key == strict_receipt_gtin_key(confirmed_gtin)
            and proposal["Voorgestelde Catalogusreferentie"] in {"", product_id})


def _preview_enrichment_rows(source_rows: list[dict], index: dict, conn=None) -> dict:
    by_id: dict[str, list[dict]] = {}
    for items in index.values():
        for item in items:
            by_id.setdefault(_export_cell(item.get("id")), []).append(item)
    # An exact SKU must not claim competing worldwide GTINs. Compare using
    # the existing GTIN equivalence rule, not a second normalization policy.
    sku_gtins: dict[tuple[str, str], set[str]] = {}
    for (retailer, _label, number), items in index.items():
        if number:
            for item in items:
                for value in (item.get("article_code"), item.get("manual_barcode")):
                    gtin_key = strict_receipt_gtin_key(value)
                    if gtin_key:
                        sku_gtins.setdefault((retailer, number), set()).add(gtin_key)
    duplicate_refs = Counter(row.get("Artikelreferentie") for row in source_rows)
    proposal_gtins: dict[tuple[str, str], set[str]] = {}
    for row in source_rows:
        key = _key(row.get("Winkelcode"), row.get("Artikel"), row.get("Bonartikelnummer"))
        value = strict_receipt_gtin_key(row.get("Voorgestelde barcode"))
        if key[2] and value and str(row.get("Bewijsstatus") or "").strip().lower() in {"bewezen", "kandidaat"}:
            proposal_gtins.setdefault((key[0], key[2]), set()).add(value)
    relation_index = _conflict_relation_index(index) if any(str(row.get("Bewijsstatus") or "").strip().lower() == "conflict" for row in source_rows) else ({}, {})
    owner_cache = {}
    def owner_lookup(barcode):
        key = strict_receipt_gtin_key(barcode)
        if key not in owner_cache:
            owner_cache[key] = _lookup_conflict_owner(barcode, conn)
        return owner_cache[key]
    results = []
    skipped = 0
    for line, row in enumerate(source_rows, start=2):
        if None in row or any(row.get(name) is None for name in ENRICHMENT_HEADERS):
            raise HTTPException(status_code=422, detail=f"Onvolledige of extra velden op regel {line}.")
        if row.get("Exportformaat") != ENRICHMENT_FORMAT:
            raise HTTPException(status_code=422, detail=f"Onbekend exportformaat op regel {line}.")
        proposal = {name: str(row[name]).strip() for name in ENRICHMENT_PROPOSAL_FIELDS}
        proposal.update({name: str(row.get(name) or "").strip() for name in PACKAGE_PROPOSAL_FIELDS if str(row.get(name) or "").strip()})
        package = _package_proposal(proposal)
        if not any(proposal.values()):
            skipped += 1
            continue
        ref = row["Artikelreferentie"]
        matches = by_id.get(ref, [])
        identity = matches[0] if len(matches) == 1 else {}
        raw_gtin = proposal["Voorgestelde barcode"]
        barcode_validation = validate_barcode(raw_gtin, "gtin") if raw_gtin else None
        gtin = barcode_validation["normalized_value"] if barcode_validation and barcode_validation["valid"] else raw_gtin
        evidence_status = proposal["Bewijsstatus"].lower()
        status = "review_only"
        reason = "Extern voorstel; alleen beoordeling, geen opslag."
        issue_code = None
        requires_numberless_confirmation = False
        key = _key(identity.get("retailer_code"), identity.get("receipt_line_text"), identity.get("receipt_article_number"))
        snapshot = _enrichment_snapshot(identity)
        same_source = all(row[name] == snapshot[name] for name in
                          ("Artikelreferentie", "Artikel", "Winkelcode", "Bonartikelnummer", "Omvang / gewicht"))
        changed = any(row.get(name) != value for name, value in snapshot.items())
        proposed_key = strict_receipt_gtin_key(raw_gtin)
        existing_codes = [identity[field] for field in ("article_code", "manual_barcode") if identity.get(field)]
        if not ref or len(matches) != 1 or duplicate_refs[ref] != 1:
            status, reason, issue_code = "geblokkeerd", "Artikelreferentie ontbreekt, is dubbel of bestaat niet meer.", "reference_invalid"
        elif not same_source:
            status, reason, issue_code = "geblokkeerd", "Bronartikel of bestaande identiteit is gewijzigd; exporteer opnieuw.", "source_changed"
        elif _confirmed_enrichment_replay(row, identity, proposal, raw_gtin, evidence_status):
            status, reason = "al_gekoppeld", "Inmiddels gekoppeld in Artikelbeheer; dit importvoorstel wordt niet opnieuw verwerkt."
        elif evidence_status not in ENRICHMENT_STATUSES:
            status, reason, issue_code = "geblokkeerd", "Ongeldige of ontbrekende bewijsstatus.", "proof_invalid"
        elif barcode_validation and (not barcode_validation["valid"] or
                       _is_derived_receipt_barcode(row["Bonartikelnummer"], gtin)):
            status, reason, issue_code = "geblokkeerd", "Ongeldige of afgeleide voorgestelde barcode.", "barcode_invalid"
        elif evidence_status == "niet_gevonden" and (gtin or proposal["Voorgestelde Catalogusreferentie"]):
            status, reason, issue_code = "geblokkeerd", "Niet gevonden is niet verenigbaar met een voorgestelde identiteit.", "proof_conflict"
        elif proposed_key and existing_codes and any(strict_receipt_gtin_key(code) != proposed_key for code in existing_codes):
            status, reason, issue_code = "geblokkeerd", "De voorgestelde barcode wijkt af van de bestaande registratie.", "barcode_diff"
        elif ((changed or evidence_status in {"bewezen", "kandidaat"})
                and proposal["Voorgestelde Catalogusreferentie"] and snapshot["Catalogusreferentie"]
                and proposal["Voorgestelde Catalogusreferentie"] != snapshot["Catalogusreferentie"]):
            status, reason, issue_code = "geblokkeerd", "Het voorgestelde Catalogusproduct verschilt van de bestaande koppeling.", "catalog_diff"
        elif ((changed or evidence_status in {"bewezen", "kandidaat"})
                and (identity.get("link_status") == "classification_pending" or identity.get("pending_global_product_id"))):
            status, reason, issue_code = "geblokkeerd", "De bestaande Cataloguskoppeling wacht op classificatie.", "classification_pending"
        elif changed:
            # A changed snapshot always remains non-approvable. Describe the
            # current recorded state rather than asking to re-import blindly.
            status = "geblokkeerd"
            if existing_codes:
                reason, issue_code = "Er is intussen een barcode opgeslagen; geen vervanging via deze import.", "barcode_present"
            elif snapshot["Catalogusreferentie"]:
                reason, issue_code = "Er bestaat intussen een Cataloguskoppeling zonder zichtbare barcode.", "linked_without_barcode"
            else:
                reason, issue_code = "Bronartikel of bestaande identiteit is gewijzigd; exporteer opnieuw.", "source_changed"
        elif evidence_status == "bewezen" and (not _valid_evidence_url(proposal["Bron-URL"])
                or not proposal["Onderbouwing"] or not proposal["Gevonden productnaam"]
                or not (gtin or proposal["Voorgestelde Catalogusreferentie"])):
            status, reason, issue_code = "geblokkeerd", "Voor bewijs ontbreken product, identiteit, bron-URL of onderbouwing.", "proof_incomplete"
        elif gtin and existing_codes:
            # Never offer an external proposal as a replacement of existing evidence.
            status, reason, issue_code = "geblokkeerd", "Er is al een barcode; geen vervanging via deze import.", "barcode_present"
        elif (not key[2] and evidence_status in {"kandidaat", "bewezen"}
                and gtin and not proposal["Voorgestelde Catalogusreferentie"]):
            # A candidate without SKU must not be promoted to external proof.
            # Offer the existing manual confirmation only for the precise,
            # still unlinked source identity and a concrete global GTIN.
            # Reuse the legacy import's uniqueness rule across ALL numbers.
            matching_sources = _matches_for_import(index, key)
            if (not key[0] or not key[1]
                    or len(matching_sources) != 1
                    or str(matching_sources[0].get("id")) != str(identity.get("id"))
                    or identity.get("link_status") != "unlinked"
                    or identity.get("identity_status") != "not_identified"
                    or identity.get("catalog_product_id") or identity.get("identity_catalog_product_id")
                    or identity.get("pending_global_product_id")):
                status, reason, issue_code = "geblokkeerd", "Geen unieke, nog ongeïdentificeerde bonomschrijving zonder winkelartikelnummer.", "identity_ambiguous"
            elif (strict_receipt_gtin_key(raw_gtin)
                    and classify_barcode_scope(gtin)["scope"] == "global_candidate"
                    and _valid_evidence_url(proposal["Bron-URL"])
                    and proposal["Onderbouwing"]
                    and 0 < len(proposal["Gevonden productnaam"]) <= 200):
                status, reason = "klaar", "Zonder bonartikelnummer: expliciete handmatige product- en variantbevestiging door Superuser vereist."
                requires_numberless_confirmation = True
            else:
                reason, issue_code = "Product, bron, onderbouwing of geldige wereldwijde GTIN ontbreekt.", "proof_incomplete"
        elif evidence_status in {"bewezen", "kandidaat"} and gtin and not proposal["Voorgestelde Catalogusreferentie"]:
            # Use exactly the same identity and proof checks for a numbered
            # candidate. Its external claim stays unchanged; only an explicit
            # individual human confirmation can authorize its write.
            gtin_key = strict_receipt_gtin_key(raw_gtin)
            sku = (key[0], key[2])
            note = proposal["Onderbouwing"]
            if (identity.get("link_status") != "unlinked"
                    or identity.get("identity_status") != "not_identified"
                    or identity.get("catalog_product_id") or identity.get("identity_catalog_product_id")
                    or identity.get("pending_global_product_id")
                    or len(index.get(key, [])) != 1):
                status, reason, issue_code = "geblokkeerd", "Geen unieke, nog ongeïdentificeerde artikelidentiteit.", "identity_ambiguous"
            elif (gtin_key and (sku_gtins.get(sku, set()) | proposal_gtins.get(sku, set())) - {gtin_key}):
                status, reason, issue_code = "geblokkeerd", "Tegenstrijdige barcodes voor hetzelfde winkelartikelnummer.", "sku_conflict"
            elif (key[2] and gtin_key and classify_barcode_scope(gtin)["scope"] == "global_candidate"
                    and _valid_evidence_url(proposal["Bron-URL"])
                    and 0 < len(proposal["Gevonden productnaam"]) <= 200
                    and re.search(r"(?<![\w])" + re.escape(key[2]) + r"(?![\w])", note)
                    and re.search(r"(?<![0-9])" + re.escape(raw_gtin) + r"(?![0-9])", note)):
                if evidence_status == "kandidaat":
                    status, reason = "manual_candidate", "Kandidaat: selecteer alleen dit artikel en bevestig zelf de bron, het winkelartikelnummer, de productvariant en barcode."
                else:
                    status, reason = "klaar", "Exacte winkelcode en GTIN in bronverantwoording; controle door Superuser vereist."
            else:
                reason, issue_code = "Exact bewijs van winkelartikelnummer en wereldwijde GTIN, productnaam of bron-URL ontbreekt.", "proof_incomplete"
        elif evidence_status == "conflict":
            reason = "Tegenstrijdig extern bewijs; los het conflict eerst op. Geen opslag."
        elif evidence_status == "niet_gevonden":
            reason = "Geen bewezen productidentiteit gevonden; geen opslag."
        elif evidence_status in {"bewezen", "kandidaat"}:
            reason, issue_code = "De voorgestelde Catalogusidentiteit of barcode is onvoldoende bewezen.", "proof_incomplete"
        if package["state"] == "conflict" and status in {"klaar", "manual_candidate"}:
            status, reason, issue_code = "geblokkeerd", "Aantal of inhoud van de verkoopverpakking is tegenstrijdig.", "package_conflict"
        results.append({
            "purchase_quantity": row["Omvang / gewicht"], "sale_package": package,
            "line": line, "article": row["Artikel"], "retailer": row["Winkelcode"],
            "article_number": row["Bonartikelnummer"], "gtin": gtin,
            "source": proposal["Bron-URL"], "product_name": proposal["Gevonden productnaam"],
            "external_proposal": proposal, "receipt_item_id": str(identity.get("id") or ""),
            "status": status, "reason": reason, "issue": _import_issue(issue_code),
            "requires_numberless_confirmation": requires_numberless_confirmation,
            "existing_catalog_gtin": str(identity.get("article_code") or ""),
            "existing_manual_gtin": str(identity.get("manual_barcode") or ""),
            "existing_catalog_product": str(identity.get("catalog_product_name") or ""),
            "existing_link_status": str(identity.get("link_status") or ""),
            "has_barcode_conflict": False,
        })
        if status == "review_only" and evidence_status == "conflict":
            # Keep even zero or ambiguous clues visible for the operator's
            # read-only search. They never enter gtin/ready or a writer.
            results[-1]["conflict_barcode_hints"] = list(
                _conflict_barcode_hints(proposal["Onderbouwing"], key[2]).values())
            review = _conflict_review(results[-1], identity, key, index, sku_gtins, proposal_gtins, relation_index, owner_lookup)
            component = _component_package_review(results[-1], identity, key, index, sku_gtins, proposal_gtins, owner_lookup)
            if component:
                results[-1]["component_package_review"] = component
                # A potentially single-unit barcode must not become the direct
                # identity of the multipack through the conflict override.
                if review:
                    review = {**review, "can_link": False, "can_match": False}
            if review:
                results[-1]["conflict_review"] = review
    return {"format": ENRICHMENT_FORMAT, "items": results, "skipped": skipped,
            "ready": sum(item["status"] == "klaar" for item in results),
            "manual_candidate": sum(item["status"] == "manual_candidate" for item in results),
            "review_only": sum(item["status"] == "review_only" for item in results),
            "blocked": sum(item["status"] == "geblokkeerd" for item in results), "total": len(source_rows)}


class PreviewRequest(BaseModel):
    csv_text: str


class OffNamesRequest(BaseModel):
    gtins: list[str]


class ApproveRequest(BaseModel):
    receipt_item_id: str
    retailer: str
    article: str
    article_number: str
    gtin: str
    allow_off_mismatch: bool = False
    export_format: str | None = None


def _require_superuser() -> None:
    context = resolve_current_server_session()
    if not context.is_platform_superuser:
        raise HTTPException(status_code=403, detail="Alleen de Superuser mag barcodes importeren.")


def _key(retailer: Any, article: Any, number: Any) -> tuple[str, str, str]:
    return (
        _overview_retailer_code(retailer),
        normalize_external_link_receipt_text(article),
        normalize_external_link_article_code(number),
    )


def _is_derived_receipt_barcode(article_number: Any, barcode: Any) -> bool:
    """A calculated receipt identifier is not evidence of an assigned GTIN."""
    number = str(article_number or "").strip()
    value = str(barcode or "").strip()
    if not number.isascii() or not number.isdigit() or not (1 <= len(number) <= 7):
        return False
    body = "2" + number.zfill(7) + "0000"
    return value == body + str(calculate_gtin_check_digit(body))


def _live_index(conn=None) -> dict[tuple[str, str, str], list[dict]]:
    index: dict[tuple[str, str, str], list[dict]] = {}
    for item in (list_all_external_articles() if conn is None else list_all_external_articles(conn=conn)).get("items", []):
        key = _key(item.get("retailer_code"), item.get("receipt_line_text"),
                   item.get("receipt_article_number"))
        index.setdefault(key, []).append(item)
    return index


def _matches_for_import(
    index: dict[tuple[str, str, str], list[dict]],
    key: tuple[str, str, str],
) -> list[dict]:
    """Resolve exact retailer identity, with a safe name-only fallback.

    A blank retail article number is a legitimate source identity, not a
    validation error. For it, require a unique retailer + normalized bontekst
    across *all* article numbers. Never attach a numberless CSV row to a
    differently numbered source or silently pick one of several candidates.
    """
    if key[2]:
        return index.get(key, [])
    same_name = [
        item
        for (retailer, label, _number), items in index.items()
        if retailer == key[0] and label == key[1]
        for item in items
    ]
    if len(same_name) != 1:
        return same_name
    if normalize_external_link_article_code(same_name[0].get("receipt_article_number")):
        return []
    return same_name


def _parse_import_file(csv_text: str):
    raw = csv_text.lstrip("\ufeff")
    if not raw or len(raw.encode("utf-8")) > MAX_BYTES or "\x00" in raw:
        raise HTTPException(status_code=422, detail="CSV ontbreekt, is te groot of is ongeldig.")
    try:
        reader = csv.DictReader(io.StringIO(raw, newline=""), delimiter=";", strict=True)
        if not reader.fieldnames:
            raise ValueError("Het CSV-bestand heeft geen kolomkoppen.")
        # Four-column exports are accepted for preview; enhanced CSV may
        # additionally carry verified provenance in Aanvulstatus.
        missing = [column for column in HEADERS if column not in reader.fieldnames]
        if missing:
            raise ValueError("De volgende kolommen ontbreken: " + ", ".join(missing) + ".")
        enrichment = bool({"Exportformaat", "Artikelreferentie", "Voorgestelde barcode"}
                          & set(reader.fieldnames))
        if enrichment and (len(reader.fieldnames) != len(set(reader.fieldnames))
                           or any(name not in reader.fieldnames for name in ENRICHMENT_HEADERS)):
            raise ValueError("Het versiegebonden verrijkingsbestand is onvolledig of heeft dubbele kolommen.")
        source_rows = list(reader)
    except (csv.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"CSV kon niet worden gelezen: {exc}") from exc
    if len(source_rows) > MAX_ROWS:
        raise HTTPException(status_code=422, detail="Maximaal 3000 artikelregels per import.")
    return source_rows, enrichment, reader.fieldnames


class ArticlePurchaseContextRequest(BaseModel):
    article_references: list[str] = Field(min_length=1, max_length=MAX_ROWS)


@router.post("/export-context")
def article_purchase_export_context(payload: ArticlePurchaseContextRequest):
    # Explicit platform-only action. The service returns product-level
    # privacy-thresholded statistics, not scoped household purchase records.
    actor = require_platform_permission_from_session("platform.external_products.view")
    if not actor.is_platform_superuser or actor.context_type != "system":
        raise HTTPException(status_code=403, detail="Alleen de Superuser mag productgegevens exporteren.")
    if any(not ref or len(ref) > 160 for ref in payload.article_references):
        raise HTTPException(status_code=422, detail="Ongeldige artikelreferentie.")
    return {"items": list_shared_article_purchase_context(payload.article_references)}


@router.post("/preview")
def preview_barcode_import(payload: PreviewRequest):
    _require_superuser()
    source_rows, enrichment, fieldnames = _parse_import_file(payload.csv_text)
    index = _live_index()
    if enrichment:
        return _preview_enrichment_rows(source_rows, index)
    seen: set[tuple[str, str, str]] = set()
    results: list[dict] = []
    skipped = 0
    for line, row in enumerate(source_rows, start=2):
        if None in row:
            raise HTTPException(status_code=422, detail=f"Extra kolommen op regel {line}.")
        barcode = str(row.get("Art./Barcode") or "").strip()
        if not barcode and "Aanvulstatus" not in fieldnames:
            skipped += 1
            continue
        # Keep explicit provenance filtering for enhanced spreadsheets.
        if "Aanvulstatus" in fieldnames and (
            (row.get("Aanvulstatus") or "").strip().lower() != "aangevuld: officieel artikelnummer"
        ):
            skipped += 1
            continue
        key = _key(row.get("Winkelketen"), row.get("Artikel"), row.get("Bonartikelnummer"))
        validation = validate_barcode(barcode, "gtin")
        current = _matches_for_import(index, key)
        status = "klaar"
        reason = ""
        issue_code = None
        if not key[0] or not key[1]:
            status, reason, issue_code = "geblokkeerd", "Winkelketen of artikelnaam ontbreekt.", "reference_invalid"
        elif key in seen:
            status, reason, issue_code = "geblokkeerd", "Dubbele artikelregel in het importbestand.", "duplicate_row"
        elif not validation["valid"]:
            status, reason, issue_code = "geblokkeerd", "Barcode heeft geen geldige GTIN-controle.", "barcode_invalid"
        elif _is_derived_receipt_barcode(row.get("Bonartikelnummer"), barcode):
            status, reason, issue_code = "geblokkeerd", "Afgeleide code uit het bonartikelnummer; geen aangetoonde productbarcode.", "barcode_invalid"
        elif len(current) != 1:
            status, reason, issue_code = "geblokkeerd", (
                "Bonartikel zonder nummer is niet uniek op winkelketen en bonomschrijving."
                if not key[2] else "Geen unieke overeenkomst in Artikelbeheer."
            ), "identity_ambiguous"
        elif current[0].get("link_status") != "unlinked" or current[0].get("article_code") or current[0].get("manual_barcode"):
            existing = current[0]
            catalog_gtin = str(existing.get("article_code") or "").strip()
            manual_gtin = str(existing.get("manual_barcode") or "").strip()
            proposed = validation["normalized_value"]
            if (catalog_gtin and manual_gtin and catalog_gtin != manual_gtin):
                status, reason, issue_code = "conflict", "Barcodeconflict: Catalogus en handmatige barcode verschillen", "barcode_diff"
            elif (catalog_gtin and catalog_gtin == proposed) or (
                not catalog_gtin and manual_gtin == proposed
            ):
                status, reason = "al_gekoppeld", "Al gekoppeld – barcode komt overeen"
                if existing.get("link_status") == "classification_pending":
                    reason += " (classificatie ontbreekt)"
            elif (catalog_gtin and catalog_gtin != proposed) or (manual_gtin and manual_gtin != proposed):
                status, reason, issue_code = "conflict", "Barcodeconflict: bestaande barcode wijkt af", "barcode_diff"
            else:
                status, reason, issue_code = "geblokkeerd", "Cataloguskoppeling bestaat zonder zichtbare barcode", "linked_without_barcode"
        seen.add(key)
        existing = current[0] if len(current) == 1 else {}
        results.append({
            "line": line, "article": row.get("Artikel") or "",
            "retailer": row.get("Winkelketen") or "",
            "article_number": row.get("Bonartikelnummer") or "",
            "gtin": validation["normalized_value"] if validation["valid"] else barcode,
            "source": row.get("Bron/onderbouwing") or "",
            "product_name": row.get("Gevonden productnaam") or "",
            "receipt_item_id": str(current[0].get("id")) if len(current) == 1 else "",
            "status": status, "reason": reason, "issue": _import_issue(issue_code),
            "existing_catalog_gtin": str(existing.get("article_code") or ""),
            "existing_manual_gtin": str(existing.get("manual_barcode") or ""),
            "existing_catalog_product": str(existing.get("catalog_product_name") or ""),
            "existing_link_status": str(existing.get("link_status") or ""),
            "has_barcode_conflict": bool(
                existing.get("article_code") and existing.get("manual_barcode")
                and existing.get("article_code") != existing.get("manual_barcode")
            ) or status == "conflict",
        })
    return {
        "items": results, "skipped": skipped,
        "ready": sum(item["status"] == "klaar" for item in results),
        "blocked": sum(item["status"] != "klaar" for item in results),
        "total": len(source_rows),
    }


def _off_name_lookup(gtin: str) -> dict:
    """Exact GTIN lookup, never a fuzzy product suggestion or catalog write."""
    try:
        result = lookup_off_product_by_gtin(gtin)
    except Exception:
        return {"gtin": gtin, "status": "unavailable", "product_name": "", "brand": "", "quantity": ""}
    product = result.get("product") or {}
    status = result.get("status")
    if status == "found" and str(product.get("product_name") or "").strip():
        return {
            "gtin": gtin, "status": "found",
            "product_name": str(product["product_name"]).strip(),
            "brand": str(product.get("brand") or "").strip(),
            "quantity": str(product.get("quantity") or "").strip(),
        }
    return {
        "gtin": gtin,
        "status": "unavailable" if status == "external_source_unavailable" else (
            "no_name" if status == "found" else "not_found"
        ),
        "product_name": "", "brand": "", "quantity": "",
    }


@router.post("/off-names")
def lookup_barcode_import_off_names(payload: OffNamesRequest):
    """Read-only enrichment for the visible import page; never writes to InHuis."""
    _require_superuser()
    if not payload.gtins or len(payload.gtins) > MAX_OFF_NAMES:
        raise HTTPException(status_code=422, detail="Maximaal 10 barcodes per OFF-controle.")
    normalized = []
    for raw in payload.gtins:
        validation = validate_barcode(raw, "gtin")
        if not validation["valid"]:
            raise HTTPException(status_code=422, detail="Ongeldige barcode voor OFF-controle.")
        gtin = validation["normalized_value"]
        if gtin not in normalized:
            normalized.append(gtin)
    # Bounded requests: one page, maximum three simultaneous OFF lookups.
    with ThreadPoolExecutor(max_workers=3) as pool:
        items = list(pool.map(_off_name_lookup, normalized))
    return {"items": items, "mutated": False}


class ApproveEnrichmentRequest(BaseModel):
    # The versioned batch must be distinguishable from the unchanged, single-row
    # import contract. Do not silently accept the other contract's fields.
    model_config = ConfigDict(extra="forbid")
    export_format: str
    csv_text: str
    lines: list[int]
    confirm_evidence: bool = False
    confirm_numberless_identity: bool = False
    confirm_candidate_identity: bool = False
    confirm_sale_packages: bool = False
    sale_package: SalePackageConfirmation | None = None
    component_package: ComponentSalePackageConfirmation | None = None
    conflict_action: Literal["link", "match", "unlink", "package"] | None = None
    conflict_fingerprint: str = ""
    conflict_target_ids: list[str] = []


@router.post("/approve")
def approve_barcode_import(payload: ApproveRequest | ApproveEnrichmentRequest):
    """One approval entry point; retain each input format's evidence contract."""
    _require_superuser()
    if isinstance(payload, ApproveEnrichmentRequest):
        if payload.export_format != ENRICHMENT_FORMAT:
            raise HTTPException(status_code=422, detail="Onbekend exportformaat.")
        return _approve_enrichment_batch(payload)
    if payload.export_format is not None:
        raise HTTPException(status_code=422, detail="Gebruik het volledige verrijkingsbestand en bevestigde bronbewijzen.")
    validation = validate_barcode(payload.gtin, "gtin")
    if not validation["valid"]:
        raise HTTPException(status_code=422, detail="Ongeldige barcode.")
    if _is_derived_receipt_barcode(payload.article_number, validation["normalized_value"]):
        raise HTTPException(
            status_code=422,
            detail="Afgeleide code uit het bonartikelnummer is geen aangetoonde productbarcode.",
        )
    matches = _matches_for_import(
        _live_index(), _key(payload.retailer, payload.article, payload.article_number),
    )
    if len(matches) != 1 or str(matches[0].get("id")) != payload.receipt_item_id:
        raise HTTPException(status_code=409, detail="Artikelidentiteit is gewijzigd. Importeer het bestand opnieuw.")
    item = matches[0]
    if item.get("link_status") != "unlinked" or item.get("article_code") or item.get("manual_barcode"):
        raise HTTPException(status_code=409, detail="Artikel is intussen gekoppeld of heeft al een barcode.")
    return save_ed2_manual_barcode(
        Ed2ManualBarcodeRequest(receipt_item_id=payload.receipt_item_id,
                                gtin=validation["normalized_value"],
                                allow_off_mismatch=payload.allow_off_mismatch,
                                import_off_product_override=payload.allow_off_mismatch)
    )


def _resolve_enrichment_conflict(conn, *, payload, row, actor):
    """Single explicit Superuser decision, using the existing central writers."""
    if payload.conflict_action == "package":
        review = row.get("component_package_review") if row else None
        if (not review or row["status"] != "review_only" or not payload.component_package
                or review["fingerprint"] != payload.conflict_fingerprint or payload.conflict_target_ids
                or strict_receipt_gtin_key(payload.component_package.component_gtin) != strict_receipt_gtin_key(review["barcode"])):
            raise ValueError("Controleer de actuele verkoopverpakking en barcode opnieuw. Niets opgeslagen.")
        source = resolve_external_article_identity(conn, row["receipt_item_id"])
        identity = _key(source["retailer_code"], source["receipt_text"], source["external_article_code"])
        if identity != _key(row["retailer"], row["article"], row["article_number"]):
            raise ValueError("Het bonartikel is gewijzigd. Controleer opnieuw.")
        result = confirm_component_sale_package(conn, composition=payload.component_package,
            actor_id=actor.user_id, source="external_conflict")
        if review["product_id"] and result["component_product_id"] != review["product_id"]:
            raise ValueError("De actuele eigenaar van de barcode is gewijzigd. Niets opgeslagen.")
        from app.services.proven_exact_receipt_name_service import confirm_component_package_receipt
        confirm_component_package_receipt(conn, source=source, product_id=result["global_product_id"], actor_id=actor.user_id)
        write_authorization_audit(conn, actor_user_id=actor.user_id, actor_type="platform_user",
            action="catalog.ed2.external_enrichment.conflict_resolved", object_type="ed2_import_conflict",
            object_id="|".join(identity), old_value={"proof": row["external_proposal"]},
            new_value={**result, "decision": "package", "composition": payload.component_package.model_dump()},
            reason="explicit_superuser_component_package_decision")
        return {"line": row["line"], **result, "decision": "package", "unlinked_articles": 0}
    review = row.get("conflict_review") if row else None
    if (not review or row["status"] != "review_only"
            or review["fingerprint"] != payload.conflict_fingerprint):
        raise ValueError("Het bronconflict of de betrokken koppelingen zijn gewijzigd. Controleer opnieuw.")
    ids = payload.conflict_target_ids
    targets = {target["id"]: target for target in review["targets"]}
    action = payload.conflict_action
    if (not review.get("can_" + action) or len(ids) != len(set(ids))
            or any(item_id not in targets for item_id in ids)
            or (action == "link" and ids)
            or (action == "match" and (len(ids) != 1 or not targets[ids[0]]["can_match"]))
            or (action == "unlink" and (not ids or not all(targets[item_id]["can_unlink"] for item_id in ids)))):
        raise ValueError("Deze actie of de gekozen bonartikelen zijn niet meer beschikbaar. Controleer opnieuw.")
    source = resolve_external_article_identity(conn, row["receipt_item_id"])
    identity = _key(source["retailer_code"], source["receipt_text"], source["external_article_code"])
    if identity != _key(row["retailer"], row["article"], row["article_number"]):
        raise ValueError("Het bonartikel is gewijzigd. Controleer opnieuw.")
    product_id = review["product_id"]
    if payload.conflict_action == "link":
        # The existing barcode writer resolves the owner again under its locks.
        # An override can NEVER create a product or replace an existing source.
        result = materialize_saved_ed2_barcode(
            conn, retailer_code=source["retailer_code"], receipt_text=source["receipt_text"],
            external_article_code=source["external_article_code"], barcode=review["barcode"],
            confirmed_by=actor.user_id, require_unlinked=True, expected_existing_product_id=product_id,
        )
        if result["status"] != "confirmed" or str(result["global_product_id"]) != product_id or result["catalog_product_created"]:
            raise ValueError("De bestaande Catalogusidentiteit is niet bevestigd. Niets opgeslagen.")
        if payload.sale_package is not None:
            confirm_catalog_sale_package(conn, product_id=product_id, gtin=review["barcode"],
                composition=payload.sale_package, actor_id=actor.user_id, source="external_conflict")
    elif payload.conflict_action == "match":
        if row.get("sale_package", {}).get("state") == "explicit":
            require_matching_sale_package(conn, product_id=product_id, proposal=row["sale_package"])
        from app.services.proven_exact_receipt_name_service import manually_match_confirmed_receipt
        result = manually_match_confirmed_receipt(conn, source_receipt_item_id=row["receipt_item_id"],
            target_receipt_item_id=ids[0], actor_id=actor.user_id,
            expected_target_product_id=product_id, expected_target_gtin=targets[ids[0]]["confirmed_gtin"] or None)
        if result.get("linked") != 1 or result.get("catalog_product_id") != product_id:
            raise ValueError("De gekozen match is niet bevestigd. Niets opgeslagen.")
    elif payload.conflict_action == "unlink":
        from app.services.external_off_bulk_unlink_service import unlink_conflicting_article_links
        unlink_conflicting_article_links(conn, [targets[item_id] for item_id in ids], actor_id=actor.user_id)
    write_authorization_audit(
        conn, actor_user_id=actor.user_id, actor_type="platform_user",
        action="catalog.ed2.external_enrichment.conflict_resolved", object_type="ed2_import_conflict",
        object_id="|".join(identity), old_value={"proof": row["external_proposal"], "targets": [targets[i] for i in ids]},
        new_value={"decision": payload.conflict_action, "global_product_id": product_id,
                   "barcode": review["barcode"], "source_linked": payload.conflict_action != "unlink"},
        reason="explicit_superuser_external_conflict_decision",
    )
    return {"line": row["line"], "global_product_id": product_id,
            "catalog_product_created": False, "decision": payload.conflict_action,
            "unlinked_articles": len(ids) if payload.conflict_action == "unlink" else 0}


def _approve_enrichment_batch(payload: ApproveEnrichmentRequest):
    """Revalidate the original evidence and apply one atomic, audited batch."""
    actor = require_platform_permission_from_session("platform.external_products.link_existing")
    if (payload.conflict_action and (len(payload.lines) != 1 or payload.confirm_numberless_identity or payload.confirm_candidate_identity)
            or not payload.conflict_action and (payload.conflict_fingerprint or payload.conflict_target_ids)):
        raise HTTPException(status_code=422, detail="Een bronconflict vereist één afzonderlijke bevestigde beslissing.")
    if bool(payload.component_package) != (payload.conflict_action == "package") or (
            payload.component_package is not None and not payload.confirm_sale_packages):
        raise HTTPException(status_code=422, detail="Bevestig de barcode van één stuk en de verkoopverpakking.")
    if payload.sale_package is not None and (payload.conflict_action != "link" or not payload.confirm_sale_packages):
        raise HTTPException(status_code=422, detail="Bevestig de verkoopverpakking alleen bij Alsnog koppelen.")
    if not payload.confirm_evidence:
        raise HTTPException(status_code=422, detail="Bevestig eerst de gecontroleerde bronbewijzen.")
    if not payload.lines or len(payload.lines) > MAX_ENRICHMENT_APPROVAL or len(set(payload.lines)) != len(payload.lines):
        raise HTTPException(status_code=422, detail="Selecteer 1 tot 100 unieke goedkeurbare regels.")
    source_rows, enrichment, _ = _parse_import_file(payload.csv_text)
    if not enrichment:
        raise HTTPException(status_code=422, detail="Gebruik het versiegebonden verrijkingsbestand.")
    results = []
    try:
        with engine.begin() as conn:
            # Serialize external batches before the live projection, so two
            # imports cannot concurrently approve conflicting claims for a SKU.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 677))"),
                         {"key": "ed2-external-enrichment-approval"})
            preview = _preview_enrichment_rows(source_rows, _live_index(conn), conn)
            by_line = {item["line"]: item for item in preview["items"]}
            if payload.conflict_action:
                results.append(_resolve_enrichment_conflict(conn, payload=payload, row=by_line.get(payload.lines[0]), actor=actor))
            else:
                changed = []
                for line in payload.lines:
                    item = by_line.get(line)
                    if item is None or item["status"] not in {"klaar", "manual_candidate"}:
                        changed.append({
                            "line": line,
                            "article": item["article"] if item else "",
                            "reason": item["reason"] if item else "Voorstel ontbreekt in het actuele importoverzicht.",
                        })
                if changed:
                    # The existing preview is the sole decision authority. Return
                    # its exact row reasons without persisting any selected claim.
                    raise HTTPException(status_code=409, detail={
                        "code": "enrichment_selection_changed",
                        "message": "Een of meer gekozen voorstellen zijn niet meer goedkeurbaar. Geen enkel voorstel uit deze batch verwerkt.",
                        "rows": changed,
                    })
                selected = sorted((by_line[line] for line in payload.lines),
                                  key=lambda row: _key(row["retailer"], row["article"], row["article_number"]))
                # Candidate confirmation is deliberately not a bulk override:
                # the live preview must authorize precisely one numbered candidate.
                candidate_rows = [row for row in selected if row["status"] == "manual_candidate"]
                if candidate_rows or payload.confirm_candidate_identity:
                    if (len(selected) != 1 or len(candidate_rows) != 1
                            or not payload.confirm_candidate_identity or payload.confirm_numberless_identity):
                        raise ValueError("Selecteer één genummerde kandidaat en bevestig de gecontroleerde bron, productvariant en barcode expliciet. Niets opgeslagen.")
                if any(row["requires_numberless_confirmation"] for row in selected) and not payload.confirm_numberless_identity:
                    raise ValueError("Bevestig voor elk artikel zonder bonartikelnummer de exacte bonomschrijving, productvariant en barcode. Niets opgeslagen.")
                package_rows = [row for row in selected if row["sale_package"]["state"] == "explicit"]
                if package_rows and not payload.confirm_sale_packages:
                    raise ValueError("Bevestig ook de expliciet vermelde verkoopverpakkingen. Niets opgeslagen.")
                for row in selected:
                    source = resolve_external_article_identity(conn, row["receipt_item_id"])
                    identity = _key(source["retailer_code"], source["receipt_text"], source["external_article_code"])
                    if identity != _key(row["retailer"], row["article"], row["article_number"]):
                        raise ValueError(f"{row['article']} (regel {row['line']}): bonartikelidentiteit is intussen gewijzigd. Geen enkel voorstel uit deze batch verwerkt.")
                    proposal = row["external_proposal"]
                    result = materialize_saved_ed2_barcode(
                        conn, retailer_code=source["retailer_code"], receipt_text=source["receipt_text"],
                        external_article_code=source["external_article_code"], barcode=row["gtin"],
                        confirmed_by=actor.user_id, require_unlinked=True,
                        confirmed_product_name=proposal["Gevonden productnaam"],
                    )
                    if result["status"] != "confirmed":
                        raise ValueError(f"{row['article']} (regel {row['line']}): bonartikel is intussen bevestigd. Geen enkel voorstel uit deze batch verwerkt.")
                    if row["sale_package"]["state"] == "explicit":
                        confirm_catalog_sale_package(conn, product_id=result["global_product_id"], gtin=result["barcode"],
                            composition=SalePackageConfirmation(
                                units_per_pack=str(row["sale_package"]["units_per_pack"]),
                                amount_per_unit=row["sale_package"]["amount_per_unit"], unit=row["sale_package"]["unit"]),
                            actor_id=actor.user_id, source=proposal["Bron-URL"])
                    if row["status"] == "manual_candidate":
                        method = "manual_numbered_candidate_identity"
                        audit_reason = "Superuser heeft de externe kandidaat individueel bevestigd na handmatige controle van de bron, winkelartikelnummer, productvariant, verpakking en GTIN."
                    elif row["requires_numberless_confirmation"]:
                        method = "manual_numberless_identity"
                        audit_reason = "Superuser heeft voor het nummerloze bonartikel de winkel, exacte bonomschrijving, productvariant, externe bron en GTIN handmatig bevestigd."
                    else:
                        method = "exact_sku_evidence"
                        audit_reason = "Superuser heeft de externe bron, winkelartikelnummer en GTIN gecontroleerd."
                    write_authorization_audit(
                        conn, actor_user_id=actor.user_id, actor_type="platform_user",
                        action="catalog.ed2.external_enrichment.approved", object_type="ed2_manual_barcode",
                        object_id="|".join(identity),
                        old_value={"gtin": "", "global_product_id": ""},
                        new_value={"format": ENRICHMENT_FORMAT, "proof": proposal,
                                   "confirmation_method": method,
                                   "barcode": result["barcode"], "global_product_id": str(result["global_product_id"])},
                        reason=audit_reason,
                    )
                    results.append({"line": row["line"], "global_product_id": str(result["global_product_id"]),
                                    "catalog_product_created": result["catalog_product_created"]})
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    from app.services.article_recognition_background_worker import signal_receipt_committed
    if payload.conflict_action != "unlink":
        signal_receipt_committed()
    return {"saved": True, "processed": len(results), "items": results,
            "catalog_products_created": sum(int(item["catalog_product_created"]) + int(item.get("component_product_created", False)) for item in results),
            "household_changes": 0, "stock_changes": 0}

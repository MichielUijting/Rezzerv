from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from app.receipt_ingestion.package_label_extraction import PACKAGE_LABEL_RE, extract_package_from_label
from app.services.synonym_product_family_rules import normalized_package_quantity
from app.services.barcode_scope_service import classify_barcode_scope
from app.services.catalog_retailer_identity_keys import canonical_catalog_retailer
from app.services.lidl_product_lookup import name_compatible

from sqlalchemy import inspect, text

from app.db import engine
from app.services.external_product_identity_policy import (
    external_product_identity_compatibility,
    leading_private_label_marker,
)
from app.services.off_manual_search_proof import issue_manual_off_proof
from app.services.gtin_validation_service import is_valid_gtin
from app.services.purchase_import_store_identity import retailer_from_purchase_import_payload


SEARCH_A_LICIOUS_URL = os.getenv(
    "REZZERV_OFF_SEARCH_A_LICIOUS_BASE_URL",
    "https://search.openfoodfacts.org/search",
).strip()
LEGACY_CGI_URL = os.getenv(
    "REZZERV_OFF_SEARCH_BASE_URL",
    "https://world.openfoodfacts.org/cgi/search.pl",
).strip()
TIMEOUT_SECONDS = float(os.getenv("REZZERV_OFF_SEARCH_TIMEOUT_SECONDS", "8") or 8)

OFF_FIELDS = [
    "code",
    "product_name",
    "product_name_nl",
    "brands",
    "quantity",
    "categories",
    "categories_tags",
    "gpcCategoryCode",
    "countries",
    "countries_tags",
    "stores",
    "stores_tags",
    "selected_images",
    "image_front_small_url",
    "image_front_url",
    "image_small_url",
    "image_url",
]


class OffSearchError(ValueError):
    pass


class OffUnavailableError(OffSearchError):
    """OFF exact-GTIN lookup could not complete; do not claim no match."""
    pass


def _text(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(_text(item) for item in value if _text(item))
    return str(value or "").strip()


def _text_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        return [
            normalized
            for item in value
            if (normalized := _text(item))
        ]
    normalized = _text(value)
    return [normalized] if normalized else []


def _selected_front_image_url(product: dict[str, Any]) -> str:
    selected_images = product.get("selected_images")
    if not isinstance(selected_images, dict):
        return ""
    front = selected_images.get("front")
    if not isinstance(front, dict):
        return ""
    for size_key in ("display", "small", "thumb"):
        urls = front.get(size_key)
        if isinstance(urls, dict):
            for language_code in ("nl", "en"):
                value = _text(urls.get(language_code))
                if value:
                    return value
            for value in urls.values():
                normalized = _text(value)
                if normalized:
                    return normalized
        else:
            value = _text(urls)
            if value:
                return value
    return ""


def _off_image_url(product: dict[str, Any]) -> str:
    return _text(
        _selected_front_image_url(product)
        or product.get("image_front_small_url")
        or product.get("image_front_url")
        or product.get("image_small_url")
        or product.get("image_url")
    )


def lookup_off_product_by_gtin(gtin: Any) -> dict[str, Any]:
    """Zoek één Open Food Facts-product exact op GTIN zonder lokale mutatie."""
    normalized_gtin = "".join(
        character
        for character in _text(gtin)
        if character.isdigit()
    )

    if len(normalized_gtin) not in {8, 12, 13, 14}:
        return {
            "ok": False,
            "status": "invalid_gtin",
            "gtin": normalized_gtin,
            "product": None,
            "mutated": False,
        }

    # GS1 GTIN-14 with a leading zero encodes the same GTIN-13.
    # OFF can index that product under its 13-digit EAN. Never broaden
    # a lookup to unrelated codes or accept a different returned GTIN.
    off_lookup_gtin = (
        normalized_gtin[1:]
        if len(normalized_gtin) == 14 and normalized_gtin.startswith("0")
        else normalized_gtin
    )

    fields = ",".join(OFF_FIELDS)
    url = (
        "https://world.openfoodfacts.org/api/v2/product/"
        f"{urllib.parse.quote(off_lookup_gtin)}.json"
        f"?fields={urllib.parse.quote(fields)}"
    )
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Rezzerv/1.0 (product classification)",
        },
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=TIMEOUT_SECONDS,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # pragma: no cover - netwerkafhankelijk
        return {
            "ok": True,
            "status": "external_source_unavailable",
            "gtin": normalized_gtin,
            "product": None,
            "error": str(exc),
            "mutated": False,
        }

    product = payload.get("product")
    if (
        int(payload.get("status") or 0) != 1
        or not isinstance(product, dict)
    ):
        return {
            "ok": True,
            "status": "not_found",
            "gtin": normalized_gtin,
            "product": None,
            "mutated": False,
        }

    returned_gtin = _text(
        product.get("code")
        or product.get("id")
        or product.get("_id")
        or normalized_gtin
    )
    returned_gtin = "".join(
        character
        for character in returned_gtin
        if character.isdigit()
    )

    if returned_gtin != off_lookup_gtin:
        return {
            "ok": True,
            "status": "not_found",
            "gtin": normalized_gtin,
            "product": None,
            "mutated": False,
        }

    return {
        "ok": True,
        "status": "found",
        "gtin": off_lookup_gtin,
        "product": {
            "gtin": off_lookup_gtin,
            "product_name": _text(
                product.get("product_name_nl")
                or product.get("product_name")
            ),
            "brand": _text(product.get("brands")),
            "quantity": _text(product.get("quantity")),
            "category": _text(product.get("categories")),
            "categories": _text(product.get("categories")),
            "category_tags": _text_list(product.get("categories_tags")),
            "gpc_brick_code": _text(product.get("gpcCategoryCode")),
            "explicit_gpc_brick_code": _text(product.get("gpcCategoryCode")),
            "image_url": _off_image_url(product),
            "source": "open_food_facts",
        },
        "mutated": False,
    }


def _normalize(value: Any) -> str:
    normalized = _text(value).lower().replace(".", " ").replace("-", " ")
    normalized = re.sub(
        r"[^a-z0-9áéíóúàèìòùäëïöüâêîôûçñ\s]+",
        " ",
        normalized,
        flags=re.IGNORECASE,
    )
    return " ".join(normalized.split())


def _tokens(value: Any) -> set[str]:
    return {token for token in _normalize(value).split() if len(token) >= 3}


def _table_exists(conn, table_name: str) -> bool:
    return bool(inspect(conn).has_table(str(table_name)))


def _resolve_purchase_import_line(conn, source_id: str) -> dict[str, Any] | None:
    if not _table_exists(conn, "purchase_import_lines"):
        return None
    row = conn.execute(
        text(
            '''
            SELECT
                pil.id AS source_id,
                pil.article_name_raw AS receipt_line_text,
                pil.external_article_code AS external_article_code,
                pil.brand_raw AS brand,
                pil.quantity_raw AS quantity,
                pil.unit_raw AS unit,
                pib.raw_payload AS batch_raw_payload
            FROM purchase_import_lines pil
            LEFT JOIN purchase_import_batches pib ON pib.id = pil.batch_id
            WHERE pil.id = :source_id
            LIMIT 1
            '''
        ),
        {"source_id": source_id},
    ).mappings().first()
    if not row:
        return None

    retailer = retailer_from_purchase_import_payload(row.get("batch_raw_payload"))

    return {
        "receipt_item_type": "purchase_import_line",
        "receipt_item_source_id": source_id,
        "receipt_line_text": _text(row.get("receipt_line_text") or row.get("external_article_code")),
        "external_article_code": _text(row.get("external_article_code")),
        "retailer_code": retailer,
        "brand": _text(row.get("brand")),
        "quantity_label": " ".join(
            value for value in (_text(row.get("quantity")), _text(row.get("unit"))) if value
        ),
    }


def _resolve_receipt_line(conn, source_id: str) -> dict[str, Any] | None:
    if not _table_exists(conn, "receipt_lines"):
        return None
    row = conn.execute(
        text(
            '''
            SELECT
                rl.id AS source_id,
                COALESCE(NULLIF(rl.parsed_name, ''), rl.raw_text) AS receipt_line_text,
                COALESCE(CAST(rl.parsed_quantity AS TEXT), '') AS quantity,
                COALESCE(rl.parsed_unit, '') AS unit,
                COALESCE(r.store_name, '') AS retailer_code
            FROM receipt_lines rl
            LEFT JOIN receipts r ON r.id = rl.receipt_id
            WHERE rl.id = :source_id
            LIMIT 1
            '''
        ),
        {"source_id": source_id},
    ).mappings().first()
    if not row:
        return None
    return {
        "receipt_item_type": "receipt_line",
        "receipt_item_source_id": source_id,
        "receipt_line_text": _text(row.get("receipt_line_text")),
        "retailer_code": _text(row.get("retailer_code")),
        "brand": "",
        "quantity_label": " ".join(
            value for value in (_text(row.get("quantity")), _text(row.get("unit"))) if value
        ),
    }


def _resolve_receipt_table_line(conn, source_id: str) -> dict[str, Any] | None:
    if not _table_exists(conn, "receipt_table_lines") or not _table_exists(conn, "receipt_tables"):
        return None
    row = conn.execute(
        text(
            '''
            SELECT
                rtl.id AS source_id,
                rtl.external_article_code,
                COALESCE(NULLIF(rtl.corrected_raw_label, ''), NULLIF(rtl.normalized_label, ''), NULLIF(rtl.raw_label, ''), '') AS receipt_line_text,
                COALESCE(CAST(rtl.quantity AS TEXT), '') AS quantity,
                COALESCE(rtl.unit, '') AS unit,
                COALESCE(NULLIF(rt.store_chain, ''), rt.store_name, '') AS retailer_code
            FROM receipt_table_lines rtl
            JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
            WHERE rtl.id = :source_id
            LIMIT 1
            '''
        ),
        {"source_id": source_id},
    ).mappings().first()
    if not row:
        return None
    return {
        "receipt_item_type": "receipt_table_line",
        "receipt_item_source_id": source_id,
        "external_article_code": _text(row.get("external_article_code")),
        "receipt_line_text": _text(row.get("receipt_line_text")),
        "retailer_code": _text(row.get("retailer_code")),
        "brand": "",
        "quantity_label": " ".join(
            value for value in (_text(row.get("quantity")), _text(row.get("unit"))) if value
        ),
    }


def resolve_receipt_item(receipt_item_id: str) -> dict[str, Any]:
    normalized_id = _text(receipt_item_id)
    if ":" not in normalized_id:
        raise OffSearchError("Ongeldige receipt_item_id")

    prefix, source_id = normalized_id.split(":", 1)
    source_id = source_id.strip()
    if not source_id:
        raise OffSearchError("Ongeldige receipt_item_id")

    resolvers = {
        "purchase-import-line": _resolve_purchase_import_line,
        "receipt-line": _resolve_receipt_line,
        "receipt-table-line": _resolve_receipt_table_line,
    }
    resolver = resolvers.get(prefix)
    if resolver is None:
        raise OffSearchError("Onbekend receipt_item_type")

    with engine.begin() as conn:
        item = resolver(conn, source_id)

    if not item:
        raise OffSearchError("Bonartikel niet gevonden")

    item["receipt_item_id"] = normalized_id
    return item


def _strip_retailer_prefix(receipt_text: str, retailer_code: str) -> str:
    text_value = _text(receipt_text)
    retailer = _normalize(retailer_code)
    normalized_text = _normalize(text_value)
    if retailer and normalized_text.startswith(f"{retailer} "):
        parts = text_value.split(maxsplit=1)
        return parts[1].strip() if len(parts) == 2 else text_value
    return text_value


def _extract_products(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    candidates = (
        payload.get("products")
        or payload.get("items")
        or payload.get("results")
        or payload.get("documents")
        or payload.get("hits")
        or []
    )
    if isinstance(candidates, dict):
        candidates = candidates.get("hits") or candidates.get("items") or candidates.get("results") or []
    if not isinstance(candidates, list):
        return []

    products: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        source = item.get("_source") or item.get("source") or item.get("document") or item.get("data") or item
        if isinstance(source, dict):
            products.append(source)
    return products


def _query_search_a_licious(query: str, page_size: int) -> tuple[list[dict[str, Any]], str]:
    request_payload = {
        "q": query,
        "page_size": page_size,
        "page": 1,
        "fields": OFF_FIELDS,
        "langs": ["nl", "en"],
        "boost_phrase": True,
    }
    request = urllib.request.Request(
        SEARCH_A_LICIOUS_URL,
        data=json.dumps(request_payload).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Rezzerv OFF search v2",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return _extract_products(payload), "search_a_licious"


def _query_legacy_cgi(query: str, page_size: int) -> tuple[list[dict[str, Any]], str]:
    params = {
        "search_terms": query,
        "search_simple": "1",
        "action": "process",
        "json": "1",
        "page_size": str(page_size),
        "fields": ",".join(OFF_FIELDS),
    }
    url = f"{LEGACY_CGI_URL}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "Rezzerv OFF search v2"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return _extract_products(payload), "legacy_cgi"


def _query_off(
    query: str, page_size: int, *,
    relevant: Callable[[dict[str, Any]], bool] | None = None,
    combine: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    """Bounded shared provider traversal; raw hits alone are not usable proof."""
    products: list[dict[str, Any]] = []
    providers: list[str] = []
    errors: list[str] = []
    # At most two attempts per provider, no extra query variants or waits.
    for provider in (_query_search_a_licious, _query_legacy_cgi):
        for attempt in (1, 2):
            try:
                hits, provider_name = provider(query, page_size)
            except Exception as exc:
                errors.append(f"{provider.__name__} poging {attempt}: {exc}")
                continue
            providers.append(provider_name)
            products.extend(hits)
            if not combine and hits and (relevant is None or any(relevant(hit) for hit in hits)):
                return products, "+".join(providers)
            break
    if not providers:
        raise OffSearchError(
            "Open Food Facts is niet beschikbaar"
            + (f" ({'; '.join(errors)})" if errors else "")
        )
    return products, "+".join(providers)


def _query_off_manual_text(query: str, page_size: int) -> tuple[list[dict[str, Any]], str]:
    """Manual text search deliberately combines both full-text providers."""
    return _query_off(query, page_size, combine=True)


def _name_score(query: str, product_name: str) -> float:
    query_norm = _normalize(query)
    product_norm = _normalize(product_name)
    if not query_norm or not product_norm:
        return 0.0
    if query_norm == product_norm:
        return 1.0
    if query_norm in product_norm or product_norm in query_norm:
        return 0.9

    query_tokens = _tokens(query_norm)
    product_tokens = _tokens(product_norm)
    if not query_tokens or not product_tokens:
        return 0.0

    overlap = query_tokens & product_tokens
    if not overlap:
        return 0.0
    return len(overlap) / len(query_tokens)


def _manual_relevance_query(query: str, retailer_code: str) -> str:
    """Scheid de winkelnaam van de gevraagde artikelomschrijving."""
    normalized = _normalize(query)
    aliases = RETAILER_BRAND_ALIASES.get(_normalize(retailer_code), {_normalize(retailer_code)})
    for alias in sorted(aliases, key=len, reverse=True):
        normalized_alias = _normalize(alias)
        if normalized_alias:
            normalized = re.sub(
                r"(?<!\w)" + re.escape(normalized_alias) + r"(?!\w)",
                " ", normalized,
            )
    return " ".join(normalized.split())


def _package_signature(label: str) -> tuple | None:
    """Compare explicit package facts only; never purchase counts or prices."""
    if len(list(PACKAGE_LABEL_RE.finditer(label))) != 1:
        return None  # absent or ambiguous composition
    package = extract_package_from_label("product " + label)
    if not package:
        return None
    normalized = normalized_package_quantity({
        "size_value": package["package_quantity"],
        "size_unit": package["package_unit"],
    })
    if not normalized:
        return None
    return (package["package_count"], *normalized)


def _score_product(
    *,
    query: str,
    retailer_code: str,
    quantity_label: str,
    product: dict[str, Any],
) -> tuple[float, dict[str, float]]:
    product_name = _text(product.get("product_name_nl") or product.get("product_name"))
    name = _name_score(query, product_name)
    required_match = 1.0 if _contains_required_product_tokens(query, product_name) else 0.0

    if name <= 0 or required_match <= 0:
        return 0.0, {
            "name": round(name, 3),
            "required_product_match": required_match,
            "brand": 0.0,
            "quantity": 0.0,
            "market": 0.0,
            "completeness": 0.0,
        }

    brand = _retailer_brand_affinity(retailer_code, product)

    requested_quantity = _package_signature(quantity_label)
    product_quantity = _package_signature(_text(product.get("quantity")))
    quantity = float(bool(requested_quantity and product_quantity
                          and requested_quantity == product_quantity))

    country_tokens = _tokens(product.get("countries")) | _tokens(product.get("countries_tags"))
    market = 1.0 if {"netherlands", "nederland"} & country_tokens else 0.0
    completeness = 1.0 if _off_image_url(product) else 0.0

    score = round(
        min(
            1.0,
            name * 0.68
            + required_match * 0.12
            + brand * 0.10
            + quantity * 0.05
            + market * 0.03
            + completeness * 0.02,
        ),
        3,
    )
    return score, {
        "name": round(name, 3),
        "required_product_match": required_match,
        "brand": round(brand, 3),
        "quantity": round(quantity, 3),
        "market": round(market, 3),
        "completeness": round(completeness, 3),
    }


def _candidate_gtin_key(gtin: str) -> str | None:
    # Deferred import: barcode_identity_service already uses this OFF service.
    from app.services.barcode_identity_service import strict_receipt_gtin_key
    if not gtin.isascii() or set(gtin) == {"0"}:
        return None
    key = strict_receipt_gtin_key(gtin)
    if not key:
        return None
    # Restricted barcodes must not acquire scope-free equivalence.
    return key if classify_barcode_scope(gtin)["scope"] == "global_candidate" else gtin


def _normalize_result(
    *,
    query: str,
    retailer_code: str,
    quantity_label: str,
    product: dict[str, Any],
) -> dict[str, Any] | None:
    gtin = _text(product.get("code") or product.get("id") or product.get("_id"))
    product_name = _text(product.get("product_name_nl") or product.get("product_name"))
    if not gtin or not product_name:
        return None
    if not _candidate_gtin_key(gtin):
        return None

    score, breakdown = _score_product(
        query=query,
        retailer_code=retailer_code,
        quantity_label=quantity_label,
        product=product,
    )
    if breakdown["name"] <= 0:
        return None

    gpc_brick_code = _text(product.get("gpcCategoryCode"))
    if not re.fullmatch(r"\d{8}", gpc_brick_code):
        gpc_brick_code = ""

    return {
        "gtin": gtin,
        "product_name": product_name,
        "brand": _text(product.get("brands")),
        "quantity": _text(product.get("quantity")),
        "category": _text(product.get("categories")),
        "category_tags": _text_list(product.get("categories_tags")),
        "gpc_brick_code": gpc_brick_code,
        "explicit_gpc_brick_code": gpc_brick_code,
        "image_url": _off_image_url(product),
        "source_url": f"https://world.openfoodfacts.org/product/{urllib.parse.quote(gtin)}",
        "score": score,
        "score_breakdown": breakdown,
    }


AUTO_QUERY_STOPWORDS = {
    "jumbo", "ah", "albert", "heijn", "lidl", "plus", "aldi", "coop", "dirk",
    "deka", "dekamarkt", "hoogvliet", "spar", "vomar", "picnic",
    "rust", "vers", "verse", "bio", "biologisch", "mini", "groot", "klein",
    "pak", "zak", "doos", "fles", "blik", "pot", "stuks", "stuk",
}


@lru_cache(maxsize=1)
def _exact_receipt_search_hints() -> dict[tuple[str, str], str]:
    """Reuse the existing curated suggestions, never as identity evidence."""
    records = json.loads(Path(__file__).with_name("product_name_enrichment_rules.json").read_text(encoding="utf-8"))
    return {
        (retailer, _normalize(row["label"])): _normalize(row["suggested_product_name"])
        for row in records
        if row.get("match_type") == "exact_normalized_label"
        and row.get("source") == "curated_receipt_label_mapping"
        and row.get("confidence") == "high"
        for retailer in row.get("search_hint_retailers", [])
    }


def _curated_search_hint(item: dict[str, Any]) -> str:
    label = _normalize(item.get("receipt_line_text"))
    retailer = canonical_catalog_retailer(item.get("retailer_code"))
    hint = _exact_receipt_search_hints().get((retailer, label), "")
    return _manual_relevance_query(hint, retailer) if hint else ""


def _automatic_query_variants(item: dict[str, Any]) -> list[dict[str, Any]]:
    source_receipt_text = _text(item.get("receipt_line_text", ""))
    receipt_text = _strip_retailer_prefix(
        source_receipt_text,
        item.get("retailer_code", ""),
    )
    raw_tokens = [token for token in _normalize(receipt_text).split() if len(token) >= 3]
    core_tokens = [token for token in raw_tokens if token not in AUTO_QUERY_STOPWORDS]
    private_label_marker = leading_private_label_marker(
        retailer_code=canonical_catalog_retailer(item.get("retailer_code")),
        receipt_text=source_receipt_text,
    )

    variants: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(kind: str, query: str, weight: float, *, score_query: str = "",
            source_context: str = "") -> None:
        normalized = _normalize(query)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        variant = {"kind": kind, "query": normalized, "weight": weight}
        if score_query:
            variant["score_query"] = _normalize(score_query)
        if source_context:
            variant["source_context"] = source_context
        variants.append(variant)

    hint = _curated_search_hint(item)
    if hint:
        add("curated_phrase", hint, 1.2)
    if private_label_marker:
        add("private_label_phrase", source_receipt_text, 1.2)
    if len(core_tokens) >= 2:
        add("core_phrase", " ".join(core_tokens), 1.0)
    if len(raw_tokens) >= 2:
        add("clean_phrase", " ".join(raw_tokens), 0.9)
    if len(core_tokens) == 1:
        # The manual query "Achterham Lidl" returned exact product evidence that
        # an unqualified "Achterham" search may miss. Reuse this context while
        # evaluating product similarity on the core item name, NEVER on "Lidl".
        retailer = _normalize(item.get("retailer_code", ""))
        if retailer in RETAILER_BRAND_ALIASES:
            add("retailer_phrase", f"{core_tokens[0]} {retailer}", 0.90,
                score_query=core_tokens[0])
        add("single_core", core_tokens[0], 0.55)
    elif len(core_tokens) >= 2:
        # Broad queries still help discovery, but a bare matching fragment must
        # not become exact-name evidence for a multi-term receipt. Reuse the
        # existing package extractor and product-token rules to retain context.
        package = extract_package_from_label(receipt_text)
        context_label = package["article_label"] if package else receipt_text
        context = " ".join(sorted(token for token in _tokens(context_label) - AUTO_QUERY_STOPWORDS
                                  if not token.isdigit()))
        source_context = context if len(_required_product_tokens(context)) > 1 else ""
        for token in core_tokens:
            add("single_core", token, 0.35, source_context=source_context)

    return variants[:5]


PRODUCT_MODIFIER_TOKENS = {
    "halfvolle",
    "halfvol",
    "magere",
    "mager",
    "volle",
    "vol",
    "verse",
    "vers",
    "bio",
    "biologisch",
    "rust",
    "naturel",
    "original",
    "klassiek",
    "classic",
    "licht",
    "light",
}

RETAILER_BRAND_ALIASES = {
    "jumbo": {"jumbo"},
    "lidl": {"lidl", "milbona", "deluxe", "chef select", "favorina"},
    "albert heijn": {"albert heijn", "ah"},
    "ah": {"albert heijn", "ah"},
    "aldi": {"aldi", "milsani"},
    "plus": {"plus"},
}


def _required_product_tokens(query: str) -> set[str]:
    query_tokens = _tokens(query)
    required = {
        token
        for token in query_tokens
        if token not in PRODUCT_MODIFIER_TOKENS
    }
    return required or query_tokens


def _contains_required_product_tokens(query: str, product_name: str) -> bool:
    required = _required_product_tokens(query)
    product_tokens = _tokens(product_name)
    return bool(required) and required.issubset(product_tokens)


def _retailer_brand_affinity(retailer_code: str, product: dict[str, Any]) -> float:
    retailer = _normalize(retailer_code)
    if not retailer:
        return 0.0

    aliases = RETAILER_BRAND_ALIASES.get(retailer, {retailer})
    candidate_text = _normalize(
        " ".join(
            [
                _text(product.get("brands")),
                _text(product.get("stores")),
                _text(product.get("stores_tags")),
            ]
        )
    )
    candidate_tokens = _tokens(candidate_text)

    for alias in aliases:
        alias_tokens = _tokens(alias)
        if alias_tokens and alias_tokens.issubset(candidate_tokens):
            return 1.0
    return 0.0


def _automatic_candidate_is_acceptable(candidate: dict[str, Any]) -> bool:
    phrase_hits = int(candidate.get("phrase_hits") or 0)
    total_hits = int(candidate.get("query_hits") or 0)
    exact_single_hits = int(candidate.get("exact_single_hits") or 0)
    best_name_score = float(candidate.get("best_name_score") or 0)
    best_score = float(candidate.get("best_score") or 0)

    if phrase_hits >= 1 and best_name_score >= 0.80 and best_score >= 0.70:
        return True

    if total_hits >= 2 and best_name_score >= 0.70 and best_score >= 0.70:
        return True

    if exact_single_hits >= 1 and best_name_score >= 1.0 and best_score >= 0.80:
        return True

    return False


def _automatic_result(item, variant, product):
    result = _normalize_result(
        query=variant.get("score_query", variant["query"]),
        retailer_code=item.get("retailer_code", ""),
        quantity_label=_text(item.get("receipt_line_text")),
        product=product,
    )
    if result is None:
        return None, False
    # Exactness on one search fragment does not prove relevance to the other
    # product terms. Retain such hits for review, but measure the missing
    # context using the existing product-token rules (brand can corroborate).
    source_context = variant.get("source_context")
    if source_context and result["score_breakdown"]["name"] >= 1.0:
        required = _required_product_tokens(source_context)
        observed = _tokens(result["product_name"] + " " + result["brand"])
        result["source_context_coverage"] = len(required & observed) / len(required)
    # An explicit, comparable single-pack size is an identity constraint, not
    # merely a ranking bonus. Let the existing provider fallback continue if
    # the first service only returns the wrong size. Do not infer units from
    # purchase quantities or unitless numbers, or collapse multipacks.
    source_package = _package_signature(_text(item.get("receipt_line_text")))
    product_package = _package_signature(result["quantity"] or result["product_name"])
    if (source_package and product_package
            and source_package[0] == product_package[0] == 1
            and source_package[1] == product_package[1]
            and source_package[2] != product_package[2]):
        return None, True
    hint = _curated_search_hint(item)
    if hint and not name_compatible(hint, result["product_name"]):
        return None, True
    identity_check = external_product_identity_compatibility(
        retailer_code=canonical_catalog_retailer(item.get("retailer_code")),
        receipt_text=item.get("receipt_line_text", ""),
        candidate_brand=result.get("brand"),
        candidate_name=result.get("product_name"),
    )
    return (result, False) if identity_check.get("ok") else (None, True)


def _automatic_search(item: dict[str, Any], limit: int) -> tuple[str, str, list[dict[str, Any]], list[dict[str, Any]]]:
    variants = _automatic_query_variants(item)
    if not variants:
        raise OffSearchError("Geen automatische zoektekst beschikbaar")

    aggregate: dict[str, dict[str, Any]] = {}
    providers: list[str] = []
    diagnostics: list[dict[str, Any]] = []
    successful_queries = 0

    for variant in variants:
        query = variant["query"]

        evaluated = {}

        def evaluate(product):
            # Each hit is normalized/scored once, even during provider fallback.
            key = id(product)
            if key not in evaluated:
                evaluated[key] = _automatic_result(item, variant, product)
            return evaluated[key]

        def relevant(product):
            result, _ = evaluate(product)
            if not result or result.get("source_context_coverage", 1.0) < 1.0:
                return False
            name_score = result["score_breakdown"]["name"]
            if variant["kind"] == "single_core":
                return name_score >= 1.0 and result["score"] >= .80
            return name_score >= .80 and result["score"] >= .70

        try:
            products, provider = _query_off(query, max(limit * 3, 10), relevant=relevant)
            successful_queries += 1
        except OffSearchError as exc:
            diagnostics.append(
                {
                    "kind": variant["kind"],
                    "query": query,
                    "provider": "error",
                    "raw_count": 0,
                    "accepted_count": 0,
                    "error": str(exc),
                }
            )
            continue

        if provider and provider not in providers:
            providers.append(provider)

        identity_rejected_count = 0
        accepted_count = 0
        # Duplicate rows/codes from a provider or across providers count as
        # one hit per query, not as independent recognition evidence.
        best_for_query = {}
        for product in products:
            result, identity_rejected = evaluate(product)
            identity_rejected_count += int(identity_rejected)
            if result is None or result["score"] <= 0:
                continue
            gtin = _candidate_gtin_key(result["gtin"])
            if not gtin:
                continue
            current = best_for_query.get(gtin)
            if current is None or result["score"] > current["score"]:
                best_for_query[gtin] = result

        accepted_count = len(best_for_query)
        for gtin, result in best_for_query.items():
            entry = aggregate.setdefault(
                gtin,
                {
                    "result": result,
                    "query_hits": 0,
                    "phrase_hits": 0,
                    "exact_single_hits": 0,
                    "weighted_hits": 0.0,
                    "best_name_score": 0.0,
                    "best_score": 0.0,
                    "source_context_coverage": 0.0,
                    "matched_queries": [],
                },
            )

            entry["query_hits"] += 1
            if variant["kind"] in {"curated_phrase", "private_label_phrase", "core_phrase", "clean_phrase", "retailer_phrase"}:
                entry["phrase_hits"] += 1

            current_name_score = float(
                result.get("score_breakdown", {}).get("name") or 0
            )
            if variant["kind"] == "single_core" and current_name_score >= 1.0:
                entry["exact_single_hits"] += 1

            entry["weighted_hits"] += float(variant["weight"])
            entry["best_name_score"] = max(
                entry["best_name_score"],
                current_name_score,
            )
            entry["best_score"] = max(
                entry["best_score"],
                float(result.get("score") or 0),
            )
            entry["source_context_coverage"] = max(
                entry["source_context_coverage"], result.get("source_context_coverage", 1.0))
            entry["matched_queries"].append(query)

            current = entry["result"]
            if float(result.get("score") or 0) > float(current.get("score") or 0):
                entry["result"] = result

        diagnostics.append(
            {
                "kind": variant["kind"],
                "query": query,
                "provider": provider,
                "raw_count": len(products),
                "accepted_count": accepted_count,
                "identity_rejected_count": identity_rejected_count,
            }
        )

    ranked: list[dict[str, Any]] = []
    for entry in aggregate.values():
        if not _automatic_candidate_is_acceptable(entry):
            continue

        result = dict(entry["result"])
        result.pop("source_context_coverage", None)
        result["automatic_evidence"] = {
            "query_hits": entry["query_hits"],
            "phrase_hits": entry["phrase_hits"],
            "exact_single_hits": entry["exact_single_hits"],
            "weighted_hits": round(entry["weighted_hits"], 3),
            "best_name_score": round(entry["best_name_score"], 3),
            "source_context_coverage": round(entry["source_context_coverage"], 3),
            "matched_queries": entry["matched_queries"],
        }
        result["automatic_rank_score"] = round(
            (float(result.get("score") or 0) * 0.65
             + min(1.0, entry["weighted_hits"] / 1.5) * 0.20
             + min(1.0, entry["phrase_hits"]) * 0.15) * entry["source_context_coverage"],
            3,
        )
        result["confidence"] = (
            "high"
            if result["automatic_rank_score"] >= 0.85
            else "medium"
            if result["automatic_rank_score"] >= 0.70
            else "low"
        )
        ranked.append(result)

    ranked.sort(
        key=lambda row: (
            float(row.get("automatic_rank_score") or 0),
            float(row.get("score") or 0),
            row.get("product_name", "").lower(),
        ),
        reverse=True,
    )

    primary_query = variants[0]["query"]

    if successful_queries == 0:
        return primary_query, "unavailable", [], diagnostics

    provider_label = ",".join(providers) if providers else "none"
    return primary_query, provider_label, ranked[:limit], diagnostics


def search_off_candidates(payload: dict[str, Any]) -> dict[str, Any]:
    receipt_item_id = _text(payload.get("receipt_item_id"))
    mode = _text(payload.get("mode") or "manual").lower()
    if mode not in {"manual", "automatic"}:
        raise OffSearchError("mode moet manual of automatic zijn")

    item = resolve_receipt_item(receipt_item_id)
    return search_off_candidates_for_item(payload, item)


def search_off_candidates_for_item(payload: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """Internal entry point: item must already be resolved server-side."""
    receipt_item_id = item["receipt_item_id"]
    mode = _text(payload.get("mode") or "manual").lower()
    if mode not in {"manual", "automatic"}:
        raise OffSearchError("mode moet manual of automatic zijn")
    limit = max(1, min(int(payload.get("limit") or 10), 20))
    query_diagnostics: list[dict[str, Any]] = []

    if mode == "manual":
        query = _text(payload.get("query"))
        requested_gtin = _text(payload.get("gtin"))
        if requested_gtin:
            if query:
                raise OffSearchError("Zoek op tekst of barcode, niet op beide tegelijk")
            if not requested_gtin.isdigit() or not is_valid_gtin(requested_gtin):
                raise OffSearchError("Vul een geldige barcode (GTIN) in")
            lookup = lookup_off_product_by_gtin(requested_gtin)
            if lookup.get("status") == "external_source_unavailable":
                raise OffUnavailableError("Open Food Facts is tijdelijk niet bereikbaar. Probeer opnieuw.")
            product = lookup.get("product") or {}
            results = []
            if lookup.get("status") == "found" and _text(product.get("product_name")):
                identity_check = external_product_identity_compatibility(
                    retailer_code=canonical_catalog_retailer(item.get("retailer_code")),
                    receipt_text=item.get("receipt_line_text", ""),
                    candidate_brand=product.get("brand"),
                    candidate_name=product.get("product_name"),
                )
                candidate = {
                    "gtin": product["gtin"],
                    "product_name": product["product_name"],
                    "brand": product.get("brand", ""),
                    "quantity": product.get("quantity", ""),
                    "category": product.get("category", ""),
                    "category_tags": product.get("category_tags", []),
                    "explicit_gpc_brick_code": product.get("explicit_gpc_brick_code", ""),
                    "image_url": product.get("image_url", ""),
                    "score": _name_score(item.get("receipt_line_text", ""), product["product_name"]),
                    "identity_compatible": bool(identity_check.get("ok")),
                    "identity_conflict_reason": str(identity_check.get("reason") or ""),
                    "identity_conflict_message": str(identity_check.get("message") or ""),
                }
                candidate["selection_proof"] = issue_manual_off_proof(receipt_item_id, candidate)
                results.append(candidate)
            return {
                "search_id": str(uuid.uuid4()), "receipt_item_id": receipt_item_id,
                "query": requested_gtin, "mode": mode, "provider": "off_exact_gtin",
                "results": results, "result_count": len(results),
                "status": "found" if results else "no_results",
                "query_diagnostics": [], "mutated": False,
                "creates_global_product": False, "creates_household_article": False,
                "creates_inventory_event": False, "creates_external_candidate": False,
            }
        if not query:
            raise OffSearchError("query of gtin is verplicht bij handmatig zoeken")

        raw_products, provider = _query_off_manual_text(query, max(limit * 3, 10))
        relevance_query = _manual_relevance_query(query, item.get('retailer_code', ''))
        best_by_gtin: dict[str, dict[str, Any]] = {}
        for product in raw_products:
            result = _normalize_result(
                query=relevance_query,
                retailer_code=item.get("retailer_code", ""),
                quantity_label=_text(item.get("receipt_line_text")),
                product=product,
            )
            if result is None or float(result.get('score') or 0) <= 0:
                continue
            identity_check = external_product_identity_compatibility(
                retailer_code=canonical_catalog_retailer(item.get("retailer_code")),
                receipt_text=item.get("receipt_line_text", ""),
                candidate_brand=result.get("brand"),
                candidate_name=result.get("product_name"),
            )
            result["identity_compatible"] = bool(identity_check.get("ok"))
            result["identity_conflict_reason"] = str(identity_check.get("reason") or "")
            result["identity_conflict_message"] = str(identity_check.get("message") or "")
            key = _candidate_gtin_key(result["gtin"])
            if not key:
                continue
            existing = best_by_gtin.get(key)
            if existing is None or result["score"] > existing["score"]:
                best_by_gtin[key] = result

        results = sorted(
            best_by_gtin.values(),
            key=lambda row: (row["score"], row["product_name"].lower()),
            reverse=True,
        )[:limit]
        # The trusted search result itself is enough evidence for later confirmation;
        # avoid a second, fragile OFF network roundtrip for the same barcode.
        for result in results:
            result["selection_proof"] = issue_manual_off_proof(receipt_item_id, result)
    else:
        query, provider, results, query_diagnostics = _automatic_search(item, limit)

    return {
        "search_id": str(uuid.uuid4()),
        "receipt_item_id": receipt_item_id,
        "query": query,
        "mode": mode,
        "provider": provider,
        "results": results,
        "result_count": len(results),
        "status": "found" if results else "no_results",
        "query_diagnostics": query_diagnostics,
        "mutated": False,
        "creates_global_product": False,
        "creates_household_article": False,
        "creates_inventory_event": False,
        "creates_external_candidate": False,
    }

"""
Technical Design Reference:
- TD Section: TD-03 Receipt ingestion en parsers
- Module Role: Normalize AH, Jumbo and Lidl structured receipt observations
- Runtime Type: production
- Used By: StructuredRetailerReceiptScannerAdapter
- Depends On: CanonicalReceiptV1
- Reads Data: no
- Writes Data: no
- Status Authority: no
- Refactor Status: keep
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Iterable

from app.integrations.receipt_scanners.schemas.canonical_receipt_v1 import (
    CanonicalDocumentV1,
    CanonicalReceiptV1,
    IdentifiersV1,
    LineConfidenceV1,
    ProviderInfoV1,
    QualityV1,
    ReceiptBodyV1,
    ReceiptLineV1,
    StoreV1,
    TaxV1,
    TotalsV1,
    TransactionV1,
)
from app.integrations.retailer_receipts.contracts import JUMBO_SIGNED_MODEL_VERSION, RetailerReceiptEnvelope
from app.receipt_ingestion.line_classifier import receipt_financial_candidate_line_type
from app.receipt_ingestion.spaarzegels_terms import (
    is_jumbo_digital_value_label, matches_spaarzegels_value_label,
)
from app.receipt_ingestion.receipt_exclusion_rules import (
    matches_receipt_exclusion, normalize_exclusion_code, seed_receipt_exclusions,
)
from app.receipt_ingestion.receipt_line_semantics import AH_TOTAL_COMPONENT_LINE_TYPES
from app.receipt_ingestion.weight_detail import parse_weight_detail, confirmed_weight_continuation
from app.services.receipt_weight_party import COUNT_UNITS

_PROVIDER_NAMES = {
    "ah": "Albert Heijn",
    "jumbo": "Jumbo",
    "lidl": "Lidl",
    "picnic": "Picnic",
}

# Lidl's digital source sometimes puts the transaction tail in 'name'. The
# original line remains verbatim in raw_text; parsing this retailer-specific
# format must never remove product contents such as "500g" or "12%".
_LIDL_TRANSACTION_TAIL = re.compile(
    r"^(?P<name>.+?)\s+(?:(?P<count>\d{1,3})\s*[x×]\s*"
    r"(?P<unit>\d{1,5}[,.]\d{2})\s+)?"
    r"(?P<total>\d{1,6}[,.]\d{2})\s+(?P<tax>[ABC])$",
    re.IGNORECASE,
)


def clean_lidl_transaction_label(
    value: str, *, quantity: Decimal | None = None,
    unit_price: Decimal | None = None, line_total: Decimal | None = None,
) -> tuple[str, Decimal | None, Decimal | None, Decimal | None]:
    """Strip only a verified Lidl transaction suffix, preserving source facts."""
    raw = " ".join(str(value or "").split())
    match = _LIDL_TRANSACTION_TAIL.fullmatch(raw)
    if not match:
        return raw, None, None, None
    name = match.group("name").strip()
    if not name or not any(char.isalpha() for char in name):
        return raw, None, None, None
    total = Decimal(match.group("total").replace(",", "."))
    count = Decimal(match.group("count")) if match.group("count") else None
    unit = Decimal(match.group("unit").replace(",", ".")) if match.group("unit") else None
    if total <= 0 or (line_total is not None and abs(total - line_total) > Decimal("0.01")):
        return raw, None, None, None
    if count is not None:
        if count <= 0 or count > 100 or unit * count != total:
            return raw, None, None, None
        if quantity is not None and quantity != count:
            return raw, None, None, None
        if unit_price is not None and abs(unit_price - unit) > Decimal("0.01"):
            return raw, None, None, None
    elif unit_price is not None and abs(unit_price - total) > Decimal("0.01"):
        return raw, None, None, None
    return name, count, unit, total


def normalized_receipt_identity_label(store: str, value: str | None) -> str:
    """Technical source-name comparison only, not a Catalogus identity."""
    raw = " ".join(str(value or "").split())
    if store == "lidl":
        raw = clean_lidl_transaction_label(raw)[0]
    return " ".join(raw.split()).casefold()


_LINE_KEYS = ("items", "products", "lines", "entries", "receiptLines", "basketItems")
_WRAPPER_KEYS = ("receipt", "data", "ticket", "order")
_CONTEXT_KEYS = _WRAPPER_KEYS + ("transaction",)


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return None


def _nested_first(root: dict[str, Any], *keys: str) -> Any:
    candidates = [root]
    seen = {id(root)}
    cursor = 0
    while cursor < len(candidates):
        candidate = candidates[cursor]
        cursor += 1
        for wrapper in _CONTEXT_KEYS:
            nested = candidate.get(wrapper)
            if isinstance(nested, dict) and id(nested) not in seen:
                seen.add(id(nested))
                candidates.append(nested)
    for candidate in candidates:
        value = _first(candidate, *keys)
        if value not in (None, ""):
            return value
    return None


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    if isinstance(value, dict):
        value = _first(value, "amount", "value", "total", "price")
    if value in (None, ""):
        return None
    if isinstance(value, str):
        cleaned = value.strip().replace("€", "").replace("EUR", "").strip()
        if "," in cleaned and "." not in cleaned:
            cleaned = cleaned.replace(",", ".")
        value = cleaned
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _date_and_time(value: Any) -> tuple[date | None, time | None]:
    if value in (None, ""):
        return None, None
    text = str(value).strip()
    if not text:
        return None, None
    normalized = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        return dt.date(), dt.timetz().replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.date(), None
        except ValueError:
            continue
    return None, None


def _receipt_root(payload: dict[str, Any]) -> dict[str, Any]:
    current = payload
    for key in _WRAPPER_KEYS:
        nested = current.get(key)
        if isinstance(nested, dict) and nested:
            current = nested
    return current


def _line_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    roots = [payload, _receipt_root(payload)]
    for root in roots:
        for key in _LINE_KEYS:
            value = root.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _line_identity(item: dict[str, Any]) -> str | None:
    product = _mapping(_first(item, "product", "article", "item"))
    value = _first(item, "retailer_sku", "retailerSku", "sku", "articleNumber", "articleId")
    if value in (None, ""):
        value = _first(product, "sku", "articleNumber", "id")
    if value in (None, ""):
        return None
    normalized = str(value).strip()
    return normalized or None


def _merge_lidl_weight_continuations(raw_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse Lidl weight-detail rows into their preceding product line.

    Lidl's structured web receipt can expose one weighed purchase twice: first
    the priced article row and then a weight x unit-price detail row with the
    same article id.  The latter is metadata, not a second purchase component.
    Discounts rendered directly after that detail row also belong to the priced
    article. Require matching structured facts for explicit weight text so
    ordinary repeated products and conflicting details remain separate lines.
    """
    merged_lines: list[dict[str, Any]] = []
    for raw_item in raw_lines:
        item = dict(raw_item)
        if parse_weight_detail(_first(item, 'raw_text', 'rawText', 'text', 'label', 'name')):
            item['_inhuis_unresolved_weight_detail'] = True
        if not merged_lines:
            merged_lines.append(item)
            continue

        previous = merged_lines[-1]
        identity = _line_identity(item)
        previous_identity = _line_identity(previous)
        package_size = _first(item, "package_size", "packageSize")
        gross_amount = _decimal(_first(item, "gross_amount", "grossAmount", "originalAmount"))
        line_total = _decimal(_first(item, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice"))
        quantity = _decimal(_first(item, "quantity", "count", "qty", "units"))
        unit_price = _decimal(_first(item, "unit_price", "unitPrice", "currentUnitPrice", "pricePerUnit"))

        raw_detail = _first(item, 'raw_text', 'rawText', 'text', 'label', 'name')
        explicit_detail = parse_weight_detail(raw_detail)
        explicit_confirmed = False
        if explicit_detail:
            def evidence(entry):
                return {
                    'raw_label': _first(entry, 'raw_text', 'rawText', 'text', 'label', 'name'),
                    'external_article_code': _line_identity(entry),
                    'quantity': _first(entry, 'quantity', 'count', 'qty', 'units'),
                    'unit_price': _first(entry, 'unit_price', 'unitPrice', 'currentUnitPrice', 'pricePerUnit'),
                    'line_total': _first(entry, 'line_total', 'lineTotal', 'totalPrice', 'total', 'amount', 'finalPrice', 'grossAmount'),
                }
            if confirmed_weight_continuation(evidence(previous), evidence(item)):
                # The priced article already contains these facts. Never add the
                # duplicated amount/quantity again or combine independent buys.
                explicit_confirmed = True
            item['_inhuis_unresolved_weight_detail'] = True

        is_weight_detail = explicit_confirmed or (
            not explicit_detail
            and bool(identity)
            and identity == previous_identity
            and package_size not in (None, "")
            and gross_amount is None
            and (line_total is None or line_total == Decimal("0"))
            and quantity is not None
            and unit_price is not None
        )
        if not is_weight_detail:
            merged_lines.append(item)
            continue

        merged = dict(previous)
        for key in (
            "quantity", "count", "qty", "units",
            "unit", "unitOfMeasure", "uom",
            "unit_price", "unitPrice", "currentUnitPrice", "pricePerUnit",
            "package_size", "packageSize",
        ):
            if item.get(key) not in (None, ""):
                merged[key] = item[key]

        previous_discount = _decimal(_first(previous, "discount_amount", "discountAmount", "discount", "priceDiscount")) or Decimal("0")
        detail_discount = _decimal(_first(item, "discount_amount", "discountAmount", "discount", "priceDiscount")) or Decimal("0")
        total_discount = previous_discount + detail_discount
        if total_discount:
            priced_gross = _decimal(_first(previous, "gross_amount", "grossAmount", "originalAmount"))
            if priced_gross is None:
                priced_gross = _decimal(_first(previous, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice"))
            merged["discountAmount"] = format(total_discount, "f")
            if priced_gross is not None:
                merged["grossAmount"] = format(priced_gross, "f")
                merged["lineTotal"] = format(max(Decimal("0"), priced_gross - total_discount), "f")

        merged_lines[-1] = merged

    return merged_lines


def _ah_zero_article_code(value: Any) -> bool:
    # AH's zero is not a unique retailer product identity. Keep the original
    # value in the immutable envelope, never project it as a product SKU.
    return bool(re.fullmatch(r"0+", str(value if value is not None else "").strip()))


def _source_line_identity(item):
    product = _mapping(_first(item, "product", "article", "item"))
    code = _first(item, "retailer_sku", "retailerSku", "sku", "articleNumber", "articleId")
    if code in (None, ""):
        code = _first(product, "sku", "articleNumber", "id")
    source_code = _first(item, "codeInput", "productCode")
    if source_code in (None, ""):
        source_code = _first(product, "code")
    barcode = _first(item, "gtin", "ean", "barcode")
    if barcode in (None, ""):
        barcode = _first(product, "gtin", "ean", "barcode")
    if source_code not in (None, ""):
        identifier = str(source_code).strip()
        if barcode in (None, "") and identifier.isdigit() and len(identifier) in {8, 12, 13, 14}:
            barcode = identifier
        elif code in (None, ""):
            code = source_code
    return product, code, barcode


def _registered_zero_value_line(item, label, amount, *, provider, exclusion_rules, purchase_date):
    product, code, barcode = _source_line_identity(item)
    keys = ("line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice",
            "gross_amount", "grossAmount", "originalAmount", "unit_price",
            "unitPrice", "currentUnitPrice", "pricePerUnit", "discount_amount",
            "discountAmount", "discount", "priceDiscount", "deposit", "packageTax",
            "tax_amount", "taxAmount", "vatAmount")
    observations = [item.get(key) for key in keys] + [product.get("unitPrice"), product.get("price")]
    if any(v not in (None, "") and _decimal(v) != 0 for v in observations):
        return False
    codes = [item.get(key) for key in ("retailer_sku", "retailerSku", "sku", "articleNumber", "articleId")]
    codes += [product.get(key) for key in ("sku", "articleNumber", "id")]
    if any(v not in (None, "") and normalize_exclusion_code(v) != normalize_exclusion_code(code)
           for v in codes):
        return False
    return matches_receipt_exclusion(
        exclusion_rules, provider=provider, label=label, article_code=code,
        amount=_decimal(amount), barcode=barcode, purchase_date=purchase_date,
    )


def _ah_missing_code_line_type(item, label, amount, *, exclusion_rules, purchase_date):
    _, code, barcode = _source_line_identity(item)
    if not _ah_zero_article_code(code) or barcode not in (None, ""):
        return None
    if matches_spaarzegels_value_label(str(label or "")) and _decimal(amount) is not None:
        return "loyalty"
    if _decimal(amount) != 0:
        return None
    return "footer" if _registered_zero_value_line(
        item, label, amount, provider="ah", exclusion_rules=exclusion_rules,
        purchase_date=purchase_date,
    ) else "unknown"


def _line_type(item: dict[str, Any], *, provider: str = "", exclusion_rules=(), purchase_date=None) -> str:
    if item.get('_inhuis_unresolved_weight_detail'):
        return 'unknown'
    raw = str(_first(item, "line_type", "lineType", "type", "kind") or "").strip().lower()
    if provider == "jumbo" and raw == "unknown":
        return "unknown"
    # A retailer may mark every priced entry as a generic product. At this
    # source-normalization boundary, recognize explicit financial labels before
    # the business routing persists inventory_eligible. Financial components
    # remain in the receipt and its grand total.
    product = _mapping(_first(item, "product", "article", "item"))
    label = _first(item, "description", "name", "productName", "title", "label", "text")
    if label in (None, ""):
        label = _first(product, "description", "name", "title", "label")
    amount = _first(item, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice", "grossAmount")
    financial_type = receipt_financial_candidate_line_type(str(label or ""), has_amount=_decimal(amount) is not None)
    if financial_type == "deposit" and raw in {"", "product", "article", "item"}:
        return "deposit"
    if raw in {"discount", "korting", "promotion", "promo"}:
        return "discount"
    if raw in {"deposit", "statiegeld", "returnable_deposit"}:
        return "deposit"
    if raw in {"loyalty", "stamp", "stamps", "koopzegels", "spaarzegels"}:
        return "loyalty"
    if raw in {"payment", "betaling"}:
        return "payment"
    if raw == "fee":
        return "fee"
    if raw in {"tax", "vat", "btw"}:
        return "tax"
    if raw in {"total", "totaal", "subtotal", "subtotaal"}:
        return "total" if raw in {"total", "totaal"} else "subtotal"
    if provider == "jumbo" and raw in {"", "product", "article", "item"}:
        # The structured feed can label a monetary stamp purchase as a product.
        # Only the exact, numberless source vocabulary with a known amount
        # qualifies. A conflicting product identifier remains a product.
        _, code, barcode = _source_line_identity(item)
        if (is_jumbo_digital_value_label(label) and _decimal(amount) is not None
                and _decimal(amount) >= 0
                and not str(code or "").strip() and not str(barcode or "").strip()):
            return "loyalty"
    if provider == "ah" and raw in {"", "product", "article", "item"}:
        classified = _ah_missing_code_line_type(item, label, amount, exclusion_rules=exclusion_rules, purchase_date=purchase_date)
        if classified is not None:
            return classified
    if raw in {"", "product", "article", "item"} and _registered_zero_value_line(
        item, label, amount, provider=provider, exclusion_rules=exclusion_rules,
        purchase_date=purchase_date,
    ):
        return "footer"
    return "product"


def _ah_derived_count_unit_price(item, quantity, line_total):
    """Derive a per-purchased-unit line price, never a weight or shelf price.

    Use the original count, before any compatibility default. Do not invent a
    price for ambiguous line discounts, weighted goods, or a non-exact ratio.
    The immutable retailer envelope retains the original absent price.
    """
    if (quantity is None or not 0 < quantity <= 10000
            or quantity != quantity.to_integral_value()
            or line_total is None or line_total < 0
            or item.get("weight") is not None
            or str(_first(item, "unit", "unitOfMeasure", "uom") or "").strip().lower() not in COUNT_UNITS):
        return None
    discount = _first(item, "discount_amount", "discountAmount", "discount", "priceDiscount")
    if discount is not None and _decimal(discount) != 0:
        return None
    gross = _first(item, "gross_amount", "grossAmount", "originalAmount")
    if gross is not None and _decimal(gross) != line_total:
        return None
    try:
        # The persisted unit-price boundary supports four decimal places.
        price = (line_total / quantity).quantize(Decimal("0.0001"))
        return price if price * quantity == line_total else None
    except ArithmeticError:
        return None


def _ah_package_tax_is_included(component):
    """AH explicitly reports an INCLUDED SUP levy in this structured field."""
    return isinstance(component, dict) and str(component.get("name") or "").strip().upper() == "INCL.HEF.SUP"


def _normalize_line(item: dict[str, Any], index: int, *, provider: str = "", pdf_fallback: bool = False,
                    exclusion_rules=(), purchase_date=None) -> ReceiptLineV1:
    product = _mapping(_first(item, "product", "article", "item"))
    label = (
        _first(item, "description", "name", "productName", "title", "label", "text")
        or _first(product, "description", "name", "title", "label")
        or f"Artikel {index}"
    )
    original_label = str(label).strip()
    quantity = _decimal(_first(item, "quantity", "count", "qty", "units"))
    price_observation = _first(item, "unit_price", "unitPrice", "currentUnitPrice", "pricePerUnit")
    nested_price_observation = _first(product, "unitPrice", "price")
    unit_price = _decimal(price_observation)
    if unit_price is None:
        unit_price = _decimal(nested_price_observation)

    line_total = _decimal(_first(item, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice"))
    derived_ah_price = False
    if (provider == "ah" and not pdf_fallback and _line_type(item, provider=provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) == "product"
            and price_observation is None and nested_price_observation is None):
        unit_price = _ah_derived_count_unit_price(item, quantity, line_total)
        derived_ah_price = unit_price is not None
    if provider == "lidl":
        original = str(label).strip()
        clean, count, embedded_unit, embedded_total = clean_lidl_transaction_label(
            original, quantity=quantity, unit_price=unit_price, line_total=line_total,
        )
        if clean != original:
            label = clean
            if quantity is None and count is not None:
                quantity = count
            if unit_price is None:
                unit_price = embedded_unit if embedded_unit is not None else embedded_total
            if line_total is None:
                line_total = embedded_total
    if quantity is None and not pdf_fallback and not (provider == "ah" and _line_type(item, provider=provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) != "product"):
        # Legacy retailer API normalization has a documented 1-piece default.
        # An original PDF does not prove that default: retain an unknown
        # quantity instead of fabricating it, notably on financial rows.
        quantity = Decimal("1")
    if line_total is None and unit_price is not None and quantity is not None and provider != "ah":
        line_total = unit_price * quantity

    discount = _decimal(_first(item, "discount_amount", "discountAmount", "discount", "priceDiscount"))
    barcode = _first(item, "gtin", "ean", "barcode")
    if barcode in (None, ""):
        barcode = _first(product, "gtin", "ean", "barcode")
    retailer_sku = _first(item, "retailer_sku", "retailerSku", "sku", "articleNumber", "articleId")
    if retailer_sku in (None, ""):
        retailer_sku = _first(product, "sku", "articleNumber", "id")
    # A Lidl codeInput/productCode is not necessarily an EAN/GTIN. Keep
    # unverified codes as retailer SKUs, never as canonical barcodes.
    source_code = _first(item, "codeInput", "productCode")
    if source_code in (None, ""):
        source_code = _first(product, "code")
    if source_code not in (None, ""):
        identifier = str(source_code).strip()
        is_gtin_shape = identifier.isdigit() and len(identifier) in {8, 12, 13, 14}
        if barcode in (None, "") and is_gtin_shape:
            barcode = identifier
        elif retailer_sku in (None, ""):
            retailer_sku = identifier

    if provider == "ah" and _ah_zero_article_code(retailer_sku):
        retailer_sku = None

    identifiers = None
    if barcode not in (None, "") or retailer_sku not in (None, ""):
        barcode_text = str(barcode).strip() if barcode not in (None, "") else None
        gtin = barcode_text if barcode_text and barcode_text.isdigit() and len(barcode_text) in {8, 12, 13, 14} else None
        identifiers = IdentifiersV1(
            gtin=gtin,
            barcode=barcode_text,
            retailer_sku=str(retailer_sku).strip() if retailer_sku not in (None, "") else None,
        )

    raw_text = str(_first(item, "raw_text", "rawText") or original_label).strip()
    tax_rate = _decimal(_first(item, "tax_rate", "taxRate", "vatRate", "taxPercentage"))
    tax_amount = _decimal(_first(item, "tax_amount", "taxAmount", "vatAmount"))
    tax = TaxV1(rate=tax_rate, amount=tax_amount) if tax_rate is not None or tax_amount is not None else None
    gross_amount = _decimal(_first(item, "gross_amount", "grossAmount", "originalAmount"))

    return ReceiptLineV1(
        line_number=index,
        line_type=_line_type(item, provider=provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date),
        raw_text=raw_text or f"Artikel {index}",
        description=str(label).strip(),
        quantity=quantity,
        unit=str(_first(item, "unit", "unitOfMeasure", "uom") or "").strip() or None,
        unit_price=unit_price,
        gross_amount=gross_amount,
        discount_amount=discount,
        line_total=line_total,
        identifiers=identifiers,
        tax=tax,
        confidence=LineConfidenceV1(
            description=1.0,
            quantity=1.0,
            # A calculated price is not an explicit scanner price observation.
            unit_price=1.0 if unit_price is not None and not derived_ah_price else None,
            line_total=1.0 if line_total is not None else None,
            identifier=1.0 if identifiers is not None else None,
        ),
    )


def _store(payload: dict[str, Any], provider: str) -> StoreV1:
    root = _receipt_root(payload)
    store = _mapping(_first(root, "store", "shop", "branch", "location"))
    branch_name = _first(store, "name", "branchName", "description")
    if not branch_name:
        branch_name = _nested_first(payload, "storeName", "branchName", "shopName")
    return StoreV1(
        name=_PROVIDER_NAMES[provider],
        branch_name=str(branch_name).strip() if branch_name not in (None, "") else None,
        address=str(_first(store, "address", "street", "addressLine") or "").strip() or None,
        postal_code=str(_first(store, "postalCode", "postcode", "zip") or "").strip() or None,
        city=str(_first(store, "city", "town") or "").strip() or None,
        country_code=str(_first(store, "countryCode", "country") or "NL").strip().upper()[:2],
        retailer_code=provider,
        confidence=1.0,
    )


def _total(payload: dict[str, Any], lines: Iterable[ReceiptLineV1]) -> Decimal:
    value = _nested_first(
        payload,
        "grand_total", "grandTotal", "totalAmount", "totalPrice", "total", "amountPaid", "finalAmount",
    )
    total = _decimal(value)
    if total is not None:
        return total
    line_values = [line.line_total for line in lines if line.line_total is not None and line.line_type in {"product", "deposit"}]
    if line_values:
        return sum(line_values, Decimal("0"))
    raise ValueError("Digitale kassabon bevat geen bruikbaar totaalbedrag")


def normalize_retailer_receipt(
    envelope: RetailerReceiptEnvelope,
    *,
    scan_id: str,
    document_sha256: str,
    original_ah_pdf: bytes | None = None,
    exclusion_rules=None,
    discount_aliases=None,
    discount_evidence=None,
) -> CanonicalReceiptV1:
    payload = envelope.receipt
    # The supported browser/native Jumbo contract has explicitly signed line
    # amounts and separate positive discount metadata. Do not infer this
    # convention for older, differently shaped provider envelopes.
    jumbo_signed_source = envelope.provider == "jumbo" and all(
        key in payload for key in ("transactionId", "purchaseDateTime", "items")
    )
    jumbo_source_valid = False
    if jumbo_signed_source:
        from app.services.jumbo_receipt_validation import validate_jumbo_receipt_for_import
        try:
            validate_jumbo_receipt_for_import(envelope)
            jumbo_source_valid = True
        except (ValueError, TypeError, ArithmeticError):
            # Import/staging already fail closed. Direct canonical replay must
            # also never turn an invalid signed envelope into an approved bon.
            pass
    exclusion_rules = seed_receipt_exclusions() if exclusion_rules is None else tuple(exclusion_rules)
    purchase_value = _nested_first(
        payload,
        "purchaseAt", "purchaseDateTime", "transactionDateTime", "dateTime",
        "createdAt", "transactionDate", "purchaseDate", "date",
    )
    purchase_date, purchase_time = _date_and_time(purchase_value)
    raw_lines = _line_candidates(payload)
    pdf_fallback = envelope.provider == "ah" and payload.get("_ah_pdf_fallback_source") == "authenticated_original_pdf_v1"
    if pdf_fallback:
        # Another observation of the SAME authenticated external receipt.
        if raw_lines or not isinstance(payload.get("_ah_pdf_fallback_lines"), list):
            raise ValueError("AH-PDF-terugval heeft conflicterende bronregels")
        raw_lines = payload["_ah_pdf_fallback_lines"]
    if not raw_lines:
        raise ValueError("Digitale kassabon bevat geen artikelregels")
    if envelope.provider == "lidl":
        raw_lines = _merge_lidl_weight_continuations(raw_lines)
    # Other source providers must also fail closed for an isolated detail.
    raw_lines = [dict(item) for item in raw_lines]
    for item in raw_lines:
        if parse_weight_detail(_first(item, 'raw_text', 'rawText', 'text', 'label', 'name', 'description', 'productName', 'title')):
            item['_inhuis_unresolved_weight_detail'] = True
    ah_missing_product_fields = 0
    ah_financial_conflicts = []
    ah_nested_deposit_total = Decimal("0")
    if envelope.provider == "ah":
        for item in raw_lines:
            if _line_type(item, provider=envelope.provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) == "product" and (
                not str(_first(item, "description", "name", "productName", "title", "label", "text")
                        or _first(_mapping(_first(item, "product", "article", "item")), "description", "name", "title", "label") or "").strip()
                or _decimal(_first(item, "quantity", "count", "qty", "units")) is None
            ):
                ah_missing_product_fields += 1
        # Separate representations of the same financial component are not
        # additive. Compare aggregates rather than guessing line identities.
        if not pdf_fallback:
            for key, label, kind in (("deposit", "Statiegeld", "deposit"),
                                     ("packageTax", "Verpakkingsheffing", "fee")):
                components = []
                for item in raw_lines:
                    if _line_type(item, provider=envelope.provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) != "product" or item.get(key) is None:
                        continue
                    amount = _decimal(item[key])
                    if amount is None:
                        ah_financial_conflicts.append(key)
                    elif key == "packageTax" and _ah_package_tax_is_included(item[key]):
                        # The structured source explicitly says INCLUDED. Keep
                        # the original per-product metadata in the retained
                        # envelope; do not create a second payable fee row.
                        continue
                    elif amount != 0:
                        components.append(amount)
                if key == "deposit" and components and all(amount > 0 for amount in components):
                    ah_nested_deposit_total = sum(components, Decimal("0"))
                explicit = [item for item in raw_lines if _line_type(item, provider=envelope.provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) == kind]
                if components and explicit:
                    amounts = [_decimal(_first(item, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice"))
                               for item in explicit]
                    if any(amount is None for amount in amounts) or sum(components) != sum(amounts):
                        ah_financial_conflicts.append(key)
                    # Preserve explicit rows; never duplicate ambiguous money.
                elif components:
                    raw_lines.extend({"name": label, "lineType": kind, "lineTotal": amount}
                                     for amount in components)
        # A structured refund is a settlement observation, not an additive
        # charge or purchased stamp. Retain the reported amount separately,
        # without inventing a quantity or duplicating existing payment rows.
        refund_amount = _decimal(_mapping(payload.get("returnPayment")).get("amount"))
        if (not pdf_fallback and refund_amount is not None and refund_amount != 0
                and not any(_line_type(item, provider=envelope.provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) == "payment" for item in raw_lines)):
            raw_lines.append({"name": "Retourbetaling", "lineType": "payment",
                              "lineTotal": refund_amount})
        stamps = _mapping(payload.get("stamps"))
        stamp_amount = _decimal(stamps.get("amount"))
        explicit_stamps = [item for item in raw_lines if _line_type(item, provider=envelope.provider, exclusion_rules=exclusion_rules, purchase_date=purchase_date) == "loyalty"]
        if stamps.get("amount") is not None and stamp_amount is None:
            ah_financial_conflicts.append("stamps")
        if stamp_amount is not None and explicit_stamps:
            amounts = [_decimal(_first(item, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice"))
                       for item in explicit_stamps]
            if any(amount is None for amount in amounts) or sum(amounts) != stamp_amount:
                ah_financial_conflicts.append("stamps")
        elif stamp_amount is not None and stamp_amount != 0:
            count = _decimal(stamps.get("quantity"))
            raw_lines.append({"name": "Koopzegels", "lineType": "loyalty",
                              "quantity": count, "lineTotal": stamp_amount,
                              "unitPrice": stamp_amount / count if count and count > 0 else None})
    lines = [
        _normalize_line(item, index, provider=envelope.provider, pdf_fallback=pdf_fallback,
                        exclusion_rules=exclusion_rules, purchase_date=purchase_date)
        for index, item in enumerate(raw_lines, start=1)
    ]
    grand_total = _total(payload, lines)

    explicit_time = _nested_first(payload, "purchaseTime", "transactionTime", "time")
    if purchase_time is None and explicit_time not in (None, ""):
        try:
            purchase_time = time.fromisoformat(str(explicit_time).strip())
        except ValueError:
            purchase_time = None

    currency = str(_nested_first(payload, "currency", "currencyCode") or "EUR").strip().upper()
    if len(currency) != 3:
        currency = "EUR"

    discount_total = _decimal(_nested_first(payload, "discountTotal", "totalDiscount", "discount"))
    if discount_total is None:
        discounts = [line.discount_amount for line in lines if line.discount_amount is not None]
        discount_total = sum(discounts, Decimal("0")) if discounts else None
    subtotal = _decimal(_nested_first(payload, "subtotal", "subTotal"))
    deposit_total = _decimal(_nested_first(payload, "depositTotal", "totalDeposit"))
    if deposit_total is None:
        deposits = [
            line.line_total
            for line in lines
            if line.line_type == "deposit" and line.line_total is not None
        ]
        deposit_total = sum(deposits, Decimal("0")) if deposits else None
    tax_total = _decimal(_nested_first(payload, "taxTotal", "vatTotal", "totalTax"))
    receipt_number = _nested_first(payload, "receiptNumber", "receiptNo", "transactionId", "id")
    store = _store(payload, envelope.provider)

    missing_line_totals = sum(1 for line in lines if line.line_total is None)
    warnings: list[dict[str, Any]] = []
    if jumbo_signed_source:
        source_items = payload.get("items")
        # A normalization which changes the validated source facts cannot
        # inherit its financial proof (e.g. ambiguous extra wrapper or types).
        canonical_agrees = (
            jumbo_source_valid and isinstance(source_items, list)
            and len(lines) == len(source_items)
            and grand_total == _decimal(payload.get("grandTotal"))
            and discount_total == _decimal(payload.get("discountTotal"))
            and deposit_total == _decimal(payload.get("depositTotal"))
            and all((line.line_type == item["lineType"]
                     # The old browser contract sends digital stamp charges as
                     # products. Only the same server normalizer may refine
                     # that role, while all original amounts remain exact.
                     or (item["lineType"] == "product" and line.line_type == "loyalty"
                         and _line_type(item, provider="jumbo") == "loyalty"))
                    and line.quantity == _decimal(item["quantity"])
                    and line.unit_price == _decimal(item["unitPrice"])
                    and line.line_total == _decimal(item["lineTotal"])
                    and line.discount_amount in (None, Decimal(0))
                    for line, item in zip(lines, source_items))
        )
        if not canonical_agrees:
            warnings.append({"code": "JUMBO_SIGNED_SOURCE_REVIEW_REQUIRED",
                             "message": "De getekende bronbedragen zijn niet volledig bevestigd."})
    if envelope.provider == "jumbo":
        unresolved = sum(line.line_type == "unknown" for line in lines)
        if unresolved:
            warnings.append({"code": "JUMBO_UNRESOLVED_NEGATIVE_LINE", "count": unresolved,
                             "message": "Negatieve Jumbo-bonregels waarvan de bronsoort nog niet is bevestigd."})
    if ah_missing_product_fields:
        warnings.append({"code": "AH_PRODUCT_FIELDS_MISSING", "count": ah_missing_product_fields,
                         "message": "AH-artikelnaam of hoeveelheid ontbreekt in de bron."})
    if any(item.get('_inhuis_unresolved_weight_detail') for item in raw_lines):
        warnings.append({'code': 'UNRESOLVED_WEIGHT_DETAIL', 'message': 'Een gewichtsregel kon niet veilig aan het artikel worden gekoppeld.'})
    if missing_line_totals:
        warnings.append({
            "code": "MISSING_LINE_TOTAL",
            "count": missing_line_totals,
            "message": "Niet alle digitale bonregels bevatten een regelbedrag.",
        })

    if envelope.provider == "lidl":
        # The Lidl web/native bridge sends net lineTotal and positive discount
        # observations (both line and receipt aggregate). They are not charges.
        # Fail closed on conflicting discount evidence, rather than trying
        # alternate sums until one happens to match.
        tolerance = Decimal("0.01")
        line_discounts = [line.discount_amount for line in lines if line.discount_amount is not None]
        observed_discount = sum(line_discounts, Decimal("0"))
        explicit_total = _decimal(_nested_first(
            payload, "grand_total", "grandTotal", "totalAmount", "totalPrice",
            "total", "amountPaid", "finalAmount",
        ))
        if (any(amount < 0 for amount in line_discounts)
                or (discount_total is not None and
                    (discount_total < 0 or abs(discount_total - observed_discount) > tolerance))
                or (observed_discount != 0 and (
                    explicit_total is None
                    or any(line.line_type == "discount" for line in lines)
                    or any(line.discount_amount is not None and line.discount_amount > 0
                           and line.gross_amount is not None and line.line_total is not None
                           and abs(line.gross_amount - line.discount_amount - line.line_total) > tolerance
                           for line in lines)))):
            warnings.append({
                "code": "LIDL_DISCOUNT_RECONCILIATION_REQUIRED",
                "message": "Lidl-kortingsgegevens zijn niet eenduidig aangesloten.",
            })

    if envelope.provider == "picnic":
        # Mathematical agreement within an order is not proof of what was
        # delivered, invoiced or credited. Keep canonical quality reviewable
        # until independently verified final Picnic invoice evidence exists.
        warnings.append({
            "code": "PICNIC_FINAL_INVOICE_NOT_VERIFIED",
            "message": "Picnic-bestelling is nog niet vergeleken met de definitieve factuur.",
        })

    # AH discounts may be exposed separately from the product amounts. Both
    # gross and already-discounted product totals are accepted; a discrepancy
    # is reviewable rather than silently changing financial or stock lines.
    if pdf_fallback:
        warnings.append({
            "code": "AH_PDF_FALLBACK_REVIEW_REQUIRED",
            "message": "Artikelregels uit de originele AH-PDF vereisen controle.",
        })
    stamp_redemption = None
    if envelope.provider == "ah":
        # Only the receipt-bound original payment block can distinguish stamp
        # tender with change from an actual article return.
        refund = payload.get("returnPayment")
        if refund is not None:
            refund_amount = _decimal(_mapping(refund).get("amount"))
            if (not pdf_fallback and refund_amount is not None and refund_amount > 0
                    and currency == "EUR" and purchase_date is not None
                    and not payload.get("giftCards") and not payload.get("change")
                    and _decimal(_nested_first(payload, "grand_total", "grandTotal",
                            "totalAmount", "totalPrice", "total", "amountPaid", "finalAmount")) == grand_total
                    and any(line.line_type == "product" for line in lines)
                    and all(line.quantity is not None and line.quantity > 0
                            and line.unit_price is not None and line.unit_price >= 0
                            and line.line_total is not None and line.line_total >= 0
                            for line in lines if line.line_type == "product")
                    and len([line for line in lines if line.line_type == "payment"]) == 1
                    and any(line.line_type == "payment" and line.raw_text == "Retourbetaling"
                            and line.line_total == refund_amount for line in lines)):
                from app.receipt_ingestion.profiles.ah.savings import verified_stamp_settlement
                stamp_redemption = verified_stamp_settlement(
                    original_ah_pdf, expected_sha256=payload.get("_ah_pdf_sha256"),
                    total=grand_total, refund=refund_amount)
            if (refund_amount is None or refund_amount != 0) and stamp_redemption is None:
                warnings.append({
                    "code": "AH_RETURN_PAYMENT_REVIEW_REQUIRED",
                    "message": "AH-retourbetaling vereist controle van de oorspronkelijke aankoop.",
                })
    if envelope.provider == "ah" and any(
        _ah_missing_code_line_type(
            item,
            _first(item, "description", "name", "productName", "title", "label", "text")
            or _first(_mapping(_first(item, "product", "article", "item")), "description", "name", "title", "label"),
            _first(item, "line_total", "lineTotal", "totalPrice", "total", "amount", "finalPrice", "grossAmount"),
            exclusion_rules=exclusion_rules, purchase_date=purchase_date,
        ) == "unknown" and _line_type(item, provider="ah", exclusion_rules=exclusion_rules, purchase_date=purchase_date) == "unknown"
        for item in raw_lines
    ):
        warnings.append({
            "code": "AH_ZERO_CODE_PRODUCT_UNVERIFIED",
            "message": "AH-regel zonder bewezen productidentiteit vereist controle.",
        })
    if envelope.provider == "ah" and ah_financial_conflicts:
        warnings.append({"code": "AH_TOTAL_RECONCILIATION_REQUIRED",
                         "message": "AH bevat conflicterende financiële broncomponenten."})
    if envelope.provider == "ah" and not missing_line_totals:
        detail_total = _decimal(payload.get("total"))
        if detail_total is not None and abs(detail_total - grand_total) > Decimal("0.01"):
            warnings.append({"code": "AH_TOTAL_SOURCE_CONFLICT", "message": "AH-bondetails en bonoverzicht verschillen."})
        product_total = sum(
            (line.line_total for line in lines
             if line.line_type in AH_TOTAL_COMPONENT_LINE_TYPES and line.line_total is not None),
            Decimal("0"),
        )
        # The discount header, detail list and explicit discount rows may be
        # alternate observations of the same amount, not independent charges.
        tolerance = Decimal("0.01")
        detail_rows = payload.get("discounts")
        detail_amounts = ([_decimal(row.get("amount")) if isinstance(row, dict) else None
                           for row in detail_rows] if isinstance(detail_rows, list) else [])
        explicit_amounts = [line.line_total for line in lines if line.line_type == "discount"]
        observed_discounts = []
        invalid_discount = False
        for amounts in (detail_amounts, explicit_amounts):
            if amounts:
                if any(amount is None for amount in amounts):
                    invalid_discount = True
                else:
                    # Mixed signs can denote reversals; do not assume abs per row.
                    observed_discounts.append(abs(sum(amounts)))
        if discount_total is not None:
            observed_discounts.append(abs(discount_total))
        if observed_discounts and max(observed_discounts) - min(observed_discounts) > tolerance:
            invalid_discount = True
        applied_discount = observed_discounts[-1] if observed_discounts else Decimal("0")
        if discount_total is None and observed_discounts and not invalid_discount:
            discount_total = applied_discount

        # Explicit subtotal evidence constrains the gross/net interpretation.
        # Without it, an exact gross calculation can still be checked against
        # the stated discount, but an unexplained already-net amount requires review.
        source_subtotal = _decimal(_mapping(payload.get("subtotalProducts")).get("amount"))
        physical_total = sum((line.line_total for line in lines if line.line_type == "product"), Decimal("0"))
        gross_matches = abs(product_total - applied_discount - grand_total) <= tolerance
        net_matches = abs(product_total - grand_total) <= tolerance
        if source_subtotal is not None:
            # AH's structured gross subtotal can include separately reported
            # positive product deposits. Admit that convention only when the
            # retained product metadata and canonical deposit rows agree.
            # The grand-total and discount checks remain independently required.
            subtotal_matches = abs(physical_total - source_subtotal) <= tolerance
            if ah_nested_deposit_total > 0 and not ah_financial_conflicts:
                canonical_deposit_total = sum(
                    (line.line_total for line in lines if line.line_type == "deposit"),
                    Decimal("0"),
                )
                if canonical_deposit_total == ah_nested_deposit_total:
                    subtotal_matches = subtotal_matches or (
                        abs(physical_total + canonical_deposit_total - source_subtotal) <= tolerance
                    )
            gross_matches = gross_matches and subtotal_matches
            net_matches = net_matches and abs(physical_total + applied_discount - source_subtotal) <= tolerance
        elif applied_discount:
            net_matches = False
        if invalid_discount or not (gross_matches or net_matches):
            warnings.append({
                "code": "AH_TOTAL_RECONCILIATION_REQUIRED",
                "message": "Artikelregels, kortingen en AH-bontotaal sluiten niet op elkaar aan.",
            })

        # Allocate against gross charges only. Existing net-price and payment
        # conventions are intentionally not reinterpreted here. The original
        # API detail list and verified PDF are independent evidence.
        if (not warnings and not pdf_fallback and gross_matches and applied_discount > 0
                and product_total - applied_discount == grand_total
                and all(line.line_type in AH_TOTAL_COMPONENT_LINE_TYPES
                        or line.line_total in (None, Decimal(0)) for line in lines)):
            from app.receipt_ingestion.parsing.discount_helpers import allocate_verified_ah_item_discounts
            allocated = allocate_verified_ah_item_discounts(
                lines, detail_rows, decimal_value=_decimal, original_pdf=original_ah_pdf,
                expected_sha256=payload.get("_ah_pdf_sha256"), grand_total=grand_total,
                total_discount=applied_discount, aliases=discount_aliases,
                independent_evidence=discount_evidence)
            if allocated:
                lines = [line.model_copy(update={"discount_amount": allocated[i]})
                         if i in allocated else line for i, line in enumerate(lines)]
                # Persist only the unallocated remainder at receipt level.
                # Zero is explicit, never None (which would restore an old header).
                discount_total = -applied_discount - sum(allocated.values(), Decimal(0))

    # The settlement is a payment, never an additional purchase or stamp
    # acquisition. Do not admit it when any other source warning survives.
    if stamp_redemption is not None and not warnings:
        lines.append(ReceiptLineV1(
            line_number=len(lines) + 1, line_type="payment",
            raw_text="Koopzegels verzilverd", description="Koopzegels verzilverd",
            line_total=stamp_redemption,
        ))

    quality_score = 1.0 if missing_line_totals == 0 else max(0.7, 1.0 - (missing_line_totals / max(1, len(lines))))
    return CanonicalReceiptV1(
        scan_id=scan_id,
        provider=ProviderInfoV1(
            code=f"retailer-{envelope.provider}",
            result_id=envelope.external_receipt_id,
            model_version=JUMBO_SIGNED_MODEL_VERSION if jumbo_signed_source else "retailer-receipt-v1",
        ),
        status="completed",
        document=CanonicalDocumentV1(
            sha256=document_sha256,
            mime_type="application/vnd.inhuis.retailer-receipt+json",
            page_count=1,
        ),
        receipt=ReceiptBodyV1(
            store=store,
            transaction=TransactionV1(
                purchase_date=purchase_date,
                purchase_time=purchase_time,
                receipt_number=str(receipt_number).strip() if receipt_number not in (None, "") else envelope.external_receipt_id,
                currency=currency,
                confidence=1.0 if purchase_date is not None else 0.8,
            ),
            totals=TotalsV1(
                subtotal=subtotal,
                discount_total=discount_total,
                deposit_total=deposit_total,
                tax_total=tax_total,
                grand_total=grand_total,
                paid_total=_decimal(_nested_first(payload, "paidTotal", "amountPaid")),
                confidence=1.0,
            ),
            lines=lines,
            warnings=warnings,
        ),
        quality=QualityV1(
            overall_confidence=quality_score,
            requires_review=bool(warnings),
        ),
        processed_at=datetime.now(timezone.utc),
    )

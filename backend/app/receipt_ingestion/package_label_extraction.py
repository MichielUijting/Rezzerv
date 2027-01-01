"""Generic package extraction for receipt product labels.

This module contains no product-name, brand or retailer knowledge. It recognizes
common package-content patterns while keeping an already detected purchase
quantity authoritative. Package composition is returned as metadata so callers
can persist or expose it without overloading the purchase quantity.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.package_content_service import find_sale_package_measure, parse_sale_package

def _article_label_without_match(text: str, match: re.Match[str]) -> str:
    return re.sub(r'\s+', ' ', (text[:match.start()] + ' ' + text[match.end():])).strip(' .:-')


def extract_package_from_label(label: str | None) -> dict[str, Any] | None:
    """Extract generic package content/composition from a product label."""
    text = re.sub(r'\s+', ' ', str(label or '')).strip()
    if not text:
        return None

    match = find_sale_package_measure(text, embedded=True)
    if not match:
        return None
    package = parse_sale_package(match.group(0))
    # Receipt extraction only recognizes net mass/volume as before; count
    # labels are not stripped from a product name.
    if not package or package.unit not in {"kg", "g", "ml", "cl", "l"}:
        return None
    quantity = float(package.amount_per_unit or package.total)
    # This is a legacy source hint, not confirmed central composition.
    pack_count = package.units_per_pack or 1
    if pack_count > 9999:
        return None
    unit = package.unit

    article_label = _article_label_without_match(text, match)
    if len(article_label) < 2 or not re.search(r'[A-Za-zÀ-ÖØ-öø-ÿ]', article_label):
        return None

    return {
        'article_label': article_label,
        'package_count': pack_count,
        'package_quantity': quantity,
        'package_unit': unit,
        'package_text': match.group(0),
    }


def apply_package_extraction_to_candidate(
    label: str | None,
    quantity: Any = None,
    unit: str | None = None,
) -> tuple[str | None, Any, str | None, dict[str, Any] | None]:
    """Normalize package text without overwriting an established purchase count.

    Backward compatibility is retained for labels where no purchase quantity was
    detected: package quantity/unit remain the candidate quantity/unit. When a
    purchase quantity already exists (for example ``2 x Pasta 500g``), that
    purchase quantity remains authoritative and package content is available in
    metadata instead of replacing it.
    """
    label_value = re.sub(r'\s+', ' ', str(label or '')).strip()
    existing_unit = str(unit or '').strip() or None
    package = extract_package_from_label(label_value)
    if not package:
        return label_value or None, quantity, existing_unit, None

    if quantity not in (None, ''):
        return package['article_label'], quantity, existing_unit, package
    if existing_unit:
        return package['article_label'], quantity, existing_unit, package
    # A package label describes the content of one purchased sales unit. Do not
    # overload purchase quantity with 500 g / 1 l / 250 ml.
    return package['article_label'], 1, 'stuk', package

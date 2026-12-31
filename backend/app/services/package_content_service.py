"""Read-only sale-package facts and exact content conversion.

A package is not a purchase count or a product identity. A stored Catalogus
size is a total, not evidence of its internal composition. Source text remains
a hint: this module cannot confirm a GTIN, product or conversion relationship.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
import re
from typing import Any

# One dimension and base-unit scale; consumers retain their own evidence gates.
UNIT_MEASURES = {
    "g": ("mass", Decimal("1")), "kg": ("mass", Decimal("1000")),
    "mg": ("mass", Decimal("0.001")), "ml": ("volume", Decimal("1")),
    "cl": ("volume", Decimal("10")), "dl": ("volume", Decimal("100")),
    "l": ("volume", Decimal("1000")), "liter": ("volume", Decimal("1000")),
    "stuk": ("count", Decimal("1")), "stuks": ("count", Decimal("1")),
    "st": ("count", Decimal("1")),
}
CONTENT_LABEL = re.compile(
    r"(?<![\w.+-])(?:(?P<count>\d+)\s*[x×]\s*)?"
    r"(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>ml|cl|dl|l|kg|g|mg|stuks?|st)\b",
    re.I,
)
COUNT_LABEL = re.compile(
    r"(?P<count>\d+)\s*(?:-\s*pack|pack|fles(?:sen)?|blikjes?|flesjes?)", re.I
)


def positive_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value).strip())
        return amount if amount.is_finite() and amount > 0 else None
    except (DecimalException, TypeError, ValueError):
        return None


def _multiply(amount: Decimal, multiplier: Decimal) -> Decimal | None:
    try:
        # Multiplication does not depend on floating point or default precision.
        with localcontext() as ctx:
            ctx.prec = max(28, len(amount.as_tuple().digits) + len(multiplier.as_tuple().digits))
            result = amount * multiplier
        return result if result.is_finite() and result > 0 else None
    except DecimalException:
        return None


def normalized_total(value: Any, unit: Any) -> tuple[str, Decimal] | None:
    measure = UNIT_MEASURES.get(str(unit or "").strip().lower())
    amount = positive_decimal(value)
    if not measure or amount is None:
        return None
    normalized = _multiply(amount, measure[1])
    return (measure[0], normalized) if normalized is not None else None


@dataclass(frozen=True)
class PackageComposition:
    # None means unknown, not one. For a legacy total we cannot infer the count.
    units_per_pack: int | None
    amount_per_unit: Decimal | None
    unit: str | None
    total: Decimal | None

    def normalized(self) -> tuple[str, Decimal] | None:
        return normalized_total(self.total, self.unit)


def explicit_catalog_total(value: Any, unit: Any) -> PackageComposition | None:
    """Read the legacy Size as a total, with unknown constituent count."""
    amount = positive_decimal(value)
    unit = str(unit or "").strip().lower()
    if amount is None or normalized_total(amount, unit) is None:
        return None
    return PackageComposition(None, None, unit, amount)


def parse_sale_package(label: Any, *, embedded: bool = False) -> PackageComposition | None:
    """Interpret one unambiguous explicit label; never infer a purchase amount.

    '6 x 330 ml' has count and per-unit content; '330 ml' only proves total.
    '6-pack' or '6 flessen' has a count but no proved net total. Multiple
    alternative sizes must be reviewed rather than resolved by picking one.
    """
    raw = str(label or "").strip()
    if not raw:
        return None
    match = CONTENT_LABEL.fullmatch(raw) if not embedded else None
    if embedded:
        matches = list(CONTENT_LABEL.finditer(raw))
        if len(matches) != 1:
            return None
        match = matches[0]
    if match:
        # Avoid treating a trailing loose package count as a second equivalent
        # measurement. A title like 330 ml 6-pack needs source review.
        remainder = (raw[:match.start()] + " " + raw[match.end():]).strip()
        if embedded and (COUNT_LABEL.search(remainder) or re.search(r"\d+\s*[x×]", remainder, re.I)):
            return None
        amount = positive_decimal(match["amount"].replace(",", "."))
        count = positive_decimal(match["count"]) if match["count"] else None
        if amount is None or (match["count"] and (count is None or len(match["count"]) > 9)):
            return None
        unit = match["unit"].lower()
        if count is None:
            # An explicitly stated whole number of pieces is composition evidence;
            # a mass/volume total alone never tells us the constituent count.
            if UNIT_MEASURES[unit][0] == "count" and amount == amount.to_integral_value() and amount <= 999999999:
                return PackageComposition(int(amount), Decimal(1), unit, amount)
            return explicit_catalog_total(amount, unit)
        total = _multiply(amount, count)
        if total is None or normalized_total(total, unit) is None:
            return None
        return PackageComposition(int(count), amount, unit, total)
    if not embedded:
        count_match = COUNT_LABEL.fullmatch(raw)
        if count_match:
            count = positive_decimal(count_match["count"])
            if count is not None and len(count_match["count"]) <= 9:
                return PackageComposition(int(count), None, None, None)
    return None

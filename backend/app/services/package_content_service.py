"""Read-only sale-package facts and exact content conversion.

A package is not a purchase count or a product identity. A stored Catalogus
size is a total, not evidence of its internal composition. Source text remains
a hint: this module cannot confirm a GTIN, product or conversion relationship.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
import re
import math
from typing import Any

# One dimension and base-unit scale; consumers retain their own evidence gates.
UNIT_MEASURES = {
    "g": ("mass", Decimal("1")), "kg": ("mass", Decimal("1000")),
    "mg": ("mass", Decimal("0.001")), "gr": ("mass", Decimal("1")), "gram": ("mass", Decimal("1")), "ml": ("volume", Decimal("1")),
    "cl": ("volume", Decimal("10")), "dl": ("volume", Decimal("100")),
    "l": ("volume", Decimal("1000")), "liter": ("volume", Decimal("1000")),
    "stuk": ("count", Decimal("1")), "stuks": ("count", Decimal("1")),
    "st": ("count", Decimal("1")),
}
CONTENT_LABEL = re.compile(
    r"(?<![\w.+-])(?:(?P<count>\d+)\s*[x×]\s*)?"
    r"(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>liter|gram|ml|cl|dl|l|kg|mg|gr|g|stuks?|st)\b",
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


def canonical_unit(value: Any) -> str:
    unit = str(value or "").strip().lower()
    return {"gr": "g", "gram": "g", "liter": "l", "st": "stuk", "stuks": "stuk"}.get(unit, unit)


def find_sale_package_measure(raw: str, *, embedded: bool = False) -> re.Match | None:
    if not embedded:
        return CONTENT_LABEL.fullmatch(raw)
    matches = list(CONTENT_LABEL.finditer(raw))
    if len(matches) != 1:
        return None
    match = matches[0]
    remainder = raw[:match.start()] + " " + raw[match.end():]
    if COUNT_LABEL.search(remainder) or re.search(r"\d+\s*[x×]", remainder, re.I):
        return None
    return match


def profile_total(total: tuple[str, Decimal] | None) -> tuple[float, str] | None:
    if total is None:
        return None
    dimension, amount = total
    unit, scale = {"mass": ("kg", Decimal(1000)), "volume": ("l", Decimal(1000)), "count": ("stuk", Decimal(1))}[dimension]
    try:
        quantity = float(amount / scale)
    except (DecimalException, OverflowError):
        return None
    return (quantity, unit) if math.isfinite(quantity) and quantity > 0 else None


def confirmed_composition(count: Any, per_unit: Any, unit: Any) -> PackageComposition | None:
    """Explicit, finite complete sales-unit composition; never infer or round."""
    count = positive_decimal(count)
    amount = positive_decimal(str(per_unit or "").replace(",", "."))
    unit = canonical_unit(unit)
    if (count is None or count != count.to_integral_value() or count > 999999999
            or amount is None or unit not in UNIT_MEASURES):
        return None
    total = _multiply(amount, count)
    if total is None or normalized_total(total, unit) is None:
        return None
    # Bound to a practical exact decimal range before persisting Catalogus size.
    if total > Decimal("999999999") or total < Decimal("0.000001") or total.normalize().as_tuple().exponent < -6:
        return None
    if UNIT_MEASURES[unit][0] == "count" and amount != amount.to_integral_value():
        return None
    return PackageComposition(int(count), amount, unit, total)


def package_summary(package: PackageComposition | None, state: str) -> dict:
    def decimal_text(value):
        return format(value, "f") if value is not None else None
    return {"state": state, "units_per_pack": package.units_per_pack if package else None,
            "amount_per_unit": decimal_text(package.amount_per_unit) if package else None,
            "unit": package.unit if package else None,
            "total": decimal_text(package.total) if package else None}


def parse_sale_package(label: Any, *, embedded: bool = False) -> PackageComposition | None:
    """Interpret one unambiguous explicit label; never infer a purchase amount.

    '6 x 330 ml' has count and per-unit content; '330 ml' only proves total.
    '6-pack' or '6 flessen' has a count but no proved net total. Multiple
    alternative sizes must be reviewed rather than resolved by picking one.
    """
    raw = str(label or "").strip()
    if not raw:
        return None
    match = find_sale_package_measure(raw, embedded=embedded)
    if match:
        amount = positive_decimal(match["amount"].replace(",", "."))
        count = positive_decimal(match["count"]) if match["count"] else None
        if amount is None or (match["count"] and (count is None or len(match["count"]) > 9)):
            return None
        unit = canonical_unit(match["unit"])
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

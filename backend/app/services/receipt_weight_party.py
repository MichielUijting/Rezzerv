"""Pure receipt weight-party classification; no runtime or database imports."""
from decimal import Decimal, InvalidOperation
import re

WEIGHT_UNITS = frozenset({"kg", "kilogram", "kilograms", "g", "gram", "grams"})
_WEIGHT_LABEL = re.compile(r"^([0-9]+(?:[.,][0-9]+)?)\s*(kg|g|gram|kilogram)$")


def is_weight_party(quantity_raw, unit_raw) -> bool:
    """A positive explicit mass, or matching fractional mass label, is one party."""
    if isinstance(quantity_raw, bool):
        return False
    try:
        amount = Decimal(str(quantity_raw))
    except (InvalidOperation, ValueError, TypeError):
        return False
    if not amount.is_finite() or not 0 < amount <= 10000:
        return False
    unit = str(unit_raw or "").strip().lower()
    if unit in WEIGHT_UNITS:
        return True
    match = _WEIGHT_LABEL.fullmatch(unit)
    return bool(match and amount != amount.to_integral_value()
                and amount == Decimal(match.group(1).replace(",", ".")))


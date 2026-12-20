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
        amount = Decimal(str(quantity_raw).replace(',', '.'))
    except (InvalidOperation, ValueError, TypeError):
        return False
    if not amount.is_finite() or not 0 < amount <= 10000:
        return False
    unit = str(unit_raw or "").strip().lower()
    if unit in WEIGHT_UNITS:
        return True
    match = _WEIGHT_LABEL.fullmatch(unit)
    return bool(match and amount == Decimal(match.group(1).replace(",", ".")))



# Only explicit physical purchase units count. Retailer descriptions such as
# "500 g" may describe ONE fixed package, not 500 purchased units.
COUNT_UNITS = frozenset({
    "", "stuk", "stuks", "st", "pcs", "piece", "pieces",
    "pak", "pakken", "verpakking", "verpakkingen", "blik", "blikken",
    "pot", "potten", "fles", "flessen", "zak", "zakken",
    "doos", "dozen", "rol", "rollen", "tube", "tubes", "bus", "bussen",
    "bak", "bakje", "bakjes", "tray", "trays", "set", "sets",
})
VOLUME_UNITS = frozenset({
    "ml", "milliliter", "milliliters", "cl", "dl",
    "l", "liter", "liters",
})
PACKAGE_SIZE_LABEL = re.compile(
    r"^(?:[0-9]+(?:[.,][0-9]+)?)\s*(?:kg|g|gram|l|liter|ml|cl|dl|st|stuk|stuks)$"
)
MULTIPACK_DESCRIPTION = re.compile(
    r"^[0-9]+\s*(?:st|stuk|stuks|x)\s*[0-9]+(?:[.,][0-9]+)?\s*(?:ml|cl|dl|l|liter|g|kg)$"
)

# Source unit-size descriptions such as '24 cm', '4 rol', '80x30 cm',
# '4 x 1.5 L' prove an integral number of purchased packages, not an
# arbitrary conversion of the descriptive dimensions into stock units.
SOURCE_PACKAGE_DESCRIPTION = re.compile(r"^[0-9][0-9a-z .,x×/%+_-]{0,63}$")
UNTRUSTED_DESCRIPTION_WORDS = frozenset({
    "onbekend", "unknown", "nvt", "korting", "retour", "statiegeld", "totaal",
})


def _source_package_descriptor(unit: str) -> bool:
    return bool(SOURCE_PACKAGE_DESCRIPTION.fullmatch(unit)
                and any(char.isalpha() for char in unit)
                and not any(word in unit for word in UNTRUSTED_DESCRIPTION_WORDS))


def stock_units_for_receipt(quantity_raw, unit_raw, *, historical=False,
                            digital_receipt=False) -> int | None:
    """One shared physical-unit decision for current and historical receipts.

    None means no proven count. No fallback to one package is permitted for
    missing, negative, fractional-piece or unknown source quantities.
    """
    if is_weight_party(quantity_raw, unit_raw):
        return 1
    if isinstance(quantity_raw, bool) or quantity_raw is None or str(quantity_raw).strip() == "":
        return None
    try:
        amount = Decimal(str(quantity_raw).replace(',', '.'))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not amount.is_finite() or amount <= 0 or amount > 10000:
        return None
    unit = str(unit_raw or "").strip().lower()
    if unit in WEIGHT_UNITS:
        return None  # Invalid mass may never fall back to a package count.
    if historical:
        valid_count_unit = unit in (COUNT_UNITS - {""})
        # A digital retailer can supply a multi-pack description separately
        # from the purchased quantity (Lidl's "4 x 1.5 l"). Historical
        # bootstrap and replay must accept the existing explicit grammar too.
        # The inner pack size never multiplies the number purchased.
        valid_digital_package = digital_receipt and (
            not unit or (len(unit) <= 32 and (
                PACKAGE_SIZE_LABEL.fullmatch(unit)
                or MULTIPACK_DESCRIPTION.fullmatch(unit)
            ))
        )
        if not (valid_count_unit or valid_digital_package):
            return None
    elif unit in VOLUME_UNITS:
        # Existing live contract: volume is a package, not a stock volume.
        return 1
    elif not (unit in COUNT_UNITS or PACKAGE_SIZE_LABEL.fullmatch(unit)
              or MULTIPACK_DESCRIPTION.fullmatch(unit)
              or _source_package_descriptor(unit)):
        return None
    if amount != amount.to_integral_value():
        return None
    return int(amount)


def original_weight_label(quantity_raw, unit_raw) -> str | None:
    """Source mass shown as ORIGINAL purchase weight, never remaining stock."""
    if not is_weight_party(quantity_raw, unit_raw):
        return None
    amount = Decimal(str(quantity_raw).replace(',', '.'))
    value = format(amount, "f").rstrip("0").rstrip(".") if "." in format(amount, "f") else format(amount, "f")
    unit = str(unit_raw or "").strip().lower()
    if unit in WEIGHT_UNITS:
        return f"{value} {unit}"
    # A source label like '0.122 kg' is itself independently verified.
    return unit


def source_mass_description(quantity_raw, unit_raw) -> str | None:
    """A source mass descriptor for a one-item line, not proven loose weight.

    This separately exposes e.g. Lidl '1,224 kg' without treating a fixed
    package label as a variable-weight party. No stock arithmetic uses it.
    """
    if original_weight_label(quantity_raw, unit_raw) is not None:
        return None
    try:
        quantity = Decimal(str(quantity_raw).replace(",", "."))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if quantity != 1:
        return None
    unit = str(unit_raw or "").strip().lower()
    match = _WEIGHT_LABEL.fullmatch(unit)
    if not match:
        return None
    described_mass = Decimal(match.group(1).replace(",", "."))
    if not described_mass.is_finite() or described_mass <= 0:
        return None
    if described_mass == described_mass.to_integral_value():
        return None  # Standard one-kilogram package is not purchase-mass proof.
    return unit

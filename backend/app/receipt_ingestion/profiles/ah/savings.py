"""
Technical Design Reference:
- TD Section: TD-03 Receipt ingestion en parsers
- Module Role: Receipt source parsing and data extraction
- Runtime Type: production
- Used By: see docs/technical/PYTHON-MODULE-CATALOG.md
- Depends On: see generated inventory
- Reads Data: see generated inventory
- Writes Data: see generated inventory
- Status Authority: no
- Refactor Status: classify
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal

from app.integrations.retailer_receipts.source_document_evidence import MAX_SOURCE_DOCUMENT_BYTES
from app.receipt_ingestion.service_parts.text_extraction import _extract_pdf_text


def explicit_stamp_settlement(text: str, *, total: Decimal, refund: Decimal) -> Decimal | None:
    """Recognize only the explicit, exclusive AH stamp tender and PIN change.

    A stamp purchase elsewhere on the receipt is not a payment observation.
    Match the complete four-line settlement block and the preceding receipt
    total, not a keyword or an amount inferred by adding two API fields.
    """
    lines = [" ".join(line.upper().split()) for line in text.splitlines() if line.strip()]
    paid = [i for i, line in enumerate(lines) if line == "BETAALD MET:"]
    returned = [i for i, line in enumerate(lines) if line == "TERUG:"]
    if len(paid) != 1 or len(returned) != 1:
        return None
    i = paid[0]
    if returned[0] != i + 2 or i + 3 >= len(lines):
        return None
    amount = r"([0-9]{1,6},[0-9]{2})"
    tender = re.fullmatch(r"KOOPZEGELS " + amount, lines[i + 1])
    change = re.fullmatch(r"RETOUR PIN " + amount, lines[i + 3])
    totals = [m for line in lines[:i] if (m := re.fullmatch(r"TOTAAL " + amount, line))]
    if not tender or not change or len(totals) != 1:
        return None
    # Another tender/refund row makes the settlement ambiguous.
    if i + 4 < len(lines) and not re.match(r"^(?:POI:|KLANTTICKET\b)", lines[i + 4]):
        return None
    def money(match):
        return Decimal(match.group(1).replace(",", "."))
    redeemed = money(tender)
    if total <= 0 or refund <= 0 or money(totals[0]) != total or money(change) != refund:
        return None
    return redeemed if redeemed == total + refund else None


def verified_stamp_settlement(pdf: bytes | None, *, expected_sha256: str | None,
                              total: Decimal, refund: Decimal) -> Decimal | None:
    """Use only the original document bytes bound to the AH source digest."""
    if (not pdf or len(pdf) > MAX_SOURCE_DOCUMENT_BYTES
            or not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF")
            or hashlib.sha256(pdf).hexdigest() != expected_sha256):
        return None
    return explicit_stamp_settlement(_extract_pdf_text(pdf), total=total, refund=refund)

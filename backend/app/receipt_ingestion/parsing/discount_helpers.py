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

import re
import unicodedata
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from app.receipt_ingestion.amounts import (
    amount_to_float as _amount_to_float,
    parse_decimal as _parse_decimal,
)


def _strip_accents(value: str | None) -> str:
    return ''.join(ch for ch in unicodedata.normalize('NFKD', str(value or '')) if not unicodedata.combining(ch))


def _normalize_discount_match_text(value: str | None) -> str:
    normalized = _strip_accents(value).lower()
    normalized = re.sub(r'(?i)\b(bonus|bbox|actie|korting|prijsvoordeel|uw voordeel|lidl plus|plus korting|deal)\b', ' ', normalized)
    normalized = re.sub(r'[^a-z0-9]+', ' ', normalized)
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    return normalized


def _extract_discount_entries(lines: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    amount_pattern = re.compile(r'(-?\d{1,6}(?:[\.,]\d{2}))')
    for index, raw_line in enumerate(lines):
        normalized = re.sub(r'\s+', ' ', str(raw_line or '')).strip()
        if len(normalized) < 2:
            continue
        lowered = normalized.lower()
        discount_signal = lowered.startswith(('bonus ', 'bbox ', 'korting ', 'actie ')) or any(token in lowered for token in (' korting', 'uw voordeel', 'prijsvoordeel', 'lidl plus', 'plus geeft meer voordeel'))
        if not discount_signal:
            continue
        if any(marker in lowered for marker in ('uw voordeel', 'totaal prijsvoordeel', 'totaal korting', 'bonus box premium')):
            continue
        matches = amount_pattern.findall(normalized)
        if not matches:
            continue
        amount = _parse_decimal(matches[-1])
        if amount is None:
            continue
        if amount > 0:
            amount = -amount
        if amount >= 0:
            continue
        label = amount_pattern.sub('', normalized).strip(' -')
        normalized_label = _normalize_discount_match_text(label or normalized)
        entries.append({
            'raw_label': label or normalized,
            'normalized_label': normalized_label,
            'amount': amount.quantize(Decimal('0.01')),
            'source_index': index,
            'is_generic_discount': normalized_label == '',
        })
    return entries


def _discount_match_score(discount_label: str | None, line_label: str | None) -> int:
    discount_normalized = _normalize_discount_match_text(discount_label)
    line_normalized = _normalize_discount_match_text(line_label)
    if not discount_normalized or not line_normalized:
        return 0
    discount_compact = discount_normalized.replace(' ', '')
    line_compact = line_normalized.replace(' ', '')
    score = 0
    if len(line_compact) >= 4 and line_compact in discount_compact:
        score += 100 + len(line_compact)
    if len(discount_compact) >= 4 and discount_compact in line_compact:
        score += 70 + len(discount_compact)
    line_tokens = [token for token in line_normalized.split() if len(token) >= 3]
    discount_tokens = [token for token in discount_normalized.split() if len(token) >= 3]
    for token in line_tokens:
        if token in discount_tokens:
            score += 30 + len(token)
        elif token in discount_compact:
            score += 18 + len(token)
    if line_tokens and discount_tokens and line_tokens[0] == discount_tokens[0]:
        score += 26 + len(line_tokens[0])
    common_prefix = 0
    for left, right in zip(discount_compact, line_compact):
        if left != right:
            break
        common_prefix += 1
    if common_prefix >= 4:
        score += 12 + common_prefix
    ratio = SequenceMatcher(None, discount_compact, line_compact).ratio()
    score += int(round(ratio * 20))
    return score


def _apply_discount_entries(lines: list[dict[str, Any]], discount_entries: list[dict[str, Any]]) -> Decimal | None:
    if not lines or not discount_entries:
        return None if not discount_entries else sum((entry['amount'] for entry in discount_entries), Decimal('0.00')).quantize(Decimal('0.01'))

    def attach_discount(target_index: int, amount: Decimal) -> None:
        current = _parse_decimal(str(lines[target_index].get('discount_amount'))) or Decimal('0.00')
        lines[target_index]['discount_amount'] = _amount_to_float((current + amount).quantize(Decimal('0.01')))

    def find_nearest_preceding_line_index(entry_source_index: int, *, max_distance: int | None = None) -> int | None:
        fallback_index = None
        fallback_source_index = -1
        for index, line in enumerate(lines):
            line_source_index = line.get('source_index')
            if line_source_index is None:
                continue
            if line_source_index > entry_source_index:
                continue
            if max_distance is not None and (entry_source_index - line_source_index) > max_distance:
                continue
            if line_source_index >= fallback_source_index:
                fallback_index = index
                fallback_source_index = line_source_index
        return fallback_index

    total_discount = Decimal('0.00')
    for entry in discount_entries:
        amount = entry['amount']
        total_discount += amount
        best_index = None
        best_score = 0
        second_best = 0
        for index, line in enumerate(lines):
            score = _discount_match_score(entry.get('normalized_label') or entry.get('raw_label'), line.get('normalized_label') or line.get('raw_label'))
            if score > best_score:
                second_best = best_score
                best_score = score
                best_index = index
            elif score > second_best:
                second_best = score

        if best_index is not None and best_score >= 20 and best_score != second_best:
            attach_discount(best_index, amount)
            continue

        entry_source_index = entry.get('source_index')
        if entry_source_index is None:
            continue

        if entry.get('is_generic_discount'):
            nearby_index = find_nearest_preceding_line_index(int(entry_source_index), max_distance=2)
            if nearby_index is not None:
                attach_discount(nearby_index, amount)
            continue

        fallback_index = find_nearest_preceding_line_index(int(entry_source_index))
        if fallback_index is not None:
            attach_discount(fallback_index, amount)
    return total_discount.quantize(Decimal('0.01')) if total_discount != Decimal('0.00') else None


def _is_validated_savings_action_line(line: dict[str, Any]) -> bool:
    """Return True for value lines already validated by the savings/action parser.

    This is intentionally narrow. It does not make generic loyalty text a product:
    only lines produced by _extract_savings_action_lines with append_branch
    savings_action_line are allowed to pass the final non-product label filter.
    """
    if not isinstance(line, dict):
        return False
    producer_trace = line.get('producer_trace') or {}
    if not isinstance(producer_trace, dict):
        return False
    return (
        producer_trace.get('function_name') == '_extract_savings_action_lines'
        and producer_trace.get('append_branch') == 'savings_action_line'
    )


def _receipt_discount_name_key(value) -> str:
    """A receipt-local comparison, never an article or Catalogus identity."""
    return re.sub(r"[^a-z0-9]", "", _strip_accents(str(value or "")).lower())


def receipt_discount_alias_label(value) -> str:
    """Preserve meaningful punctuation and digits in durable evidence keys."""
    return " ".join(str(value or "").casefold().split())


def _receipt_discount_product_key(line):
    sku = str(line.identifiers.retailer_sku or "").strip() if line.identifiers else ""
    label = receipt_discount_alias_label(line.raw_text)
    if not sku or len(sku) > 80 or not label or len(label) > 240:
        return None
    return sku, label


def _receipt_discount_name_score(product, discount) -> int:
    """Conservative receipt-local tiers; never a Catalogus identity decision."""
    a, b = _receipt_discount_name_key(product), _receipt_discount_name_key(discount)
    if not a or not b:
        return 0
    if a == b:
        return 100
    # Incompatible numeric variants must not be made equal by a fuzzy score.
    na, nb = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if na and nb and na != nb:
        return 0
    if min(len(a), len(b)) >= 4 and (a in b or b in a):
        return 75
    # Common compact descriptions: e.g. HALF VOLLE MELK -> HV MELK.
    tokens_a = re.findall(r"[a-z0-9]+", _strip_accents(product).lower())
    tokens_b = re.findall(r"[a-z0-9]+", _strip_accents(discount).lower())
    def initial_forms(tokens):
        # Only consecutive words, retaining all other tokens and at least one
        # substantial unabridged word. Do not equate arbitrary subsequences.
        for start in range(len(tokens)):
            for end in range(start + 2, min(len(tokens), start + 4) + 1):
                rest = tokens[:start] + tokens[end:]
                if (any(len(t) >= 4 and t.isalpha() for t in rest)
                        and all(t.isalpha() for t in tokens[start:end])):
                    yield "".join(tokens[:start] + ["".join(t[0] for t in tokens[start:end])] + tokens[end:])
    if a in initial_forms(tokens_b) or b in initial_forms(tokens_a):
        return 70
    # Exact meaningful word contained in a compact promotion description.
    # A shared brand alone is never sufficient when several products compete.
    if (any(len(t) >= 5 and t.isalpha() and t in b for t in tokens_a)
            or any(len(t) >= 5 and t.isalpha() and t in a for t in tokens_b)):
        return 65
    if SequenceMatcher(None, a, b, autojunk=False).find_longest_match(
            0, len(a), 0, len(b)).size >= 6:
        return 55
    return 0


def _rank_receipt_discount_targets(lines, targets, entries, kind, aliases):
    """Mutual unique best; resolve stronger edges before weaker edges.

    Equal scores never get an ordering-based tie break. An unmatched offer is
    retained in the receipt remainder. No inference solely from leftover rows.
    """
    from collections import Counter
    if len(targets) == 1 and len(entries) == 1:
        return [(targets[0], 0, True)]
    scores = {}
    for offer_index, (label, amount) in enumerate(entries):
        remembered = aliases.get((kind, receipt_discount_alias_label(label)))
        for index in targets:
            line = lines[index]
            if line.line_total is None or amount > line.line_total:
                continue
            score = _receipt_discount_name_score(line.raw_text, label)
            if remembered and _receipt_discount_product_key(line) == remembered:
                score = max(score, 90)
            if score:
                scores[(index, offer_index)] = score
    chosen = []
    remaining_targets, remaining_offers = set(targets), set(range(len(entries)))
    # Exact names dominate learned mappings, then compact containment,
    # abbreviation, token and contiguous-text evidence. We require mutual
    # uniqueness against all still-available competing edges at that tier.
    for tier in (100, 90, 75, 70, 65, 55):
        edges = [(i, j) for (i, j), score in scores.items()
                 if score == tier and i in remaining_targets and j in remaining_offers]
        by_target = Counter(i for i, _ in edges)
        by_offer = Counter(j for _, j in edges)
        # A tie at a stronger level is unresolved, not license to make a
        # weaker assignment to either participant.
        blocked_targets = {i for i, j in edges if by_target[i] > 1 or by_offer[j] > 1}
        blocked_offers = {j for i, j in edges if by_target[i] > 1 or by_offer[j] > 1}
        for i, j in edges:
            if i not in blocked_targets and j not in blocked_offers:
                chosen.append((i, j, False))
                remaining_targets.remove(i)
                remaining_offers.remove(j)
        remaining_targets.difference_update(blocked_targets)
        remaining_offers.difference_update(blocked_offers)
    return chosen


def _ah_discount_pdf_evidence(text, lines, *, grand_total, total_discount):
    """Read only the explicit product-marker and offer sections of an AH PDF.

    Return candidate sets per offer type. Unknown layout or conflicting
    observations return no evidence; never infer a product from price alone.
    """
    from collections import Counter

    rows = [" ".join(row.upper().split()) for row in text.splitlines() if row.strip()]
    headers = [i for i, row in enumerate(rows) if row == "AANTAL OMSCHRIJVING PRIJS BEDRAG"]
    if len(headers) != 1:
        return None
    start = headers[0] + 1
    money = r"\d{1,6}[,.]\d{2}"
    subtotal = re.compile(r"(?:\d+\s+)?SUBTOTAAL\s+" + money)
    boundaries = [i for i in range(start, len(rows)) if subtotal.fullmatch(rows[i])]
    if not boundaries:
        return None
    end = boundaries[0]
    savings = [i for i in range(end + 1, len(rows))
               if re.fullmatch(r"(?:UW|JOUW) VOORDEEL\s+" + money, rows[i])]
    if not savings:
        return None
    savings_index = savings[0]
    total_matches = [re.fullmatch(r"TOTAAL\s+(" + money + r")", row)
                     for row in rows[savings_index+1:]]
    totals = [m for m in total_matches if m]
    def amount(value):
        return Decimal(value.replace(",", "."))
    if len(totals) != 1 or amount(totals[0].group(1)) != grand_total:
        return None
    if amount(rows[savings_index].split()[-1]) != total_discount:
        return None
    marker_rows = {"BONUS": [], "BBOX": []}
    marked = re.compile(r"(?P<count>\d{1,4})\s+(?P<label>.+?)\s+"
                        r"(?:(?P<unit>" + money + r")\s+)?(?P<gross>" + money + r")\s+(?P<marker>BB|B)")
    for row in rows[start:end]:
        if not re.search(r"\s(?:B|BB)$", row):
            continue
        match = marked.fullmatch(row)
        if not match:
            return None
        count, gross = Decimal(match["count"]), amount(match["gross"])
        if count <= 0 or gross <= 0 or (match["unit"] and amount(match["unit"]) * count != gross):
            return None
        key = _receipt_discount_name_key(match["label"])
        candidates = [i for i, line in enumerate(lines) if line.line_type == "product"
                      and _receipt_discount_name_key(line.raw_text) == key
                      and line.quantity == count and line.line_total == gross]
        kind = "BBOX" if match["marker"] == "BB" else "BONUS"
        marker_rows[kind].append(candidates[0] if len(candidates) == 1 else None)

    offers = {"BONUS": [], "BBOX": []}
    all_offers = Counter()
    offer_re = re.compile(r"(?P<kind>BBOX|BONUS|KRAS)\s+(?P<label>.+?)\s+-(?P<amount>" + money + r")")
    for row in rows[end+1:savings_index]:
        match = offer_re.fullmatch(row)
        if not match:
            # Unknown offer layout is not evidence for a one-to-one mapping.
            return None
        label, value = match["label"], amount(match["amount"])
        if not _receipt_discount_name_key(label) or value <= 0:
            return None
        all_offers[(_receipt_discount_name_key(label), value)] += 1
        if match["kind"] in offers:
            offers[match["kind"]].append((label, value))
    if sum((value * count for (_, value), count in all_offers.items()), Decimal(0)) != total_discount:
        return None
    return marker_rows, offers, all_offers


def allocate_verified_ah_item_discounts(lines, detail_rows, *, decimal_value, original_pdf,
                                       expected_sha256, grand_total, total_discount,
                                       aliases=None, independent_evidence=None):
    """Allocate only individually proven discounts; retain unresolved remainder.

    The canonical AH source has already reconciled gross charges. PDF B/BB
    markers are used only when the original document is bound to the source
    digest, the offer multiset agrees with the structured API and the visible
    receipt and savings totals agree. No product identities or prices are
    fabricated. The result uses signed discounts against gross line totals.
    """
    import hashlib
    from collections import Counter
    from app.integrations.retailer_receipts.source_document_evidence import MAX_SOURCE_DOCUMENT_BYTES
    from app.receipt_ingestion.service_parts.text_extraction import _extract_pdf_text

    if (not isinstance(detail_rows, list) or not detail_rows or len(detail_rows) > 2000
            or not original_pdf or len(original_pdf) > MAX_SOURCE_DOCUMENT_BYTES
            or not original_pdf.startswith(b"%PDF-") or not original_pdf.rstrip().endswith(b"%%EOF")
            or hashlib.sha256(original_pdf).hexdigest() != expected_sha256
            or any(line.discount_amount not in (None, Decimal(0)) for line in lines)
            or any(line.line_type == "discount" for line in lines)):
        return {}
    detail = Counter()
    for row in detail_rows:
        if not isinstance(row, dict):
            return {}
        label = _receipt_discount_name_key(row.get("name"))
        value = decimal_value(row.get("amount"))
        if not label or value is None or value >= 0:
            return {}
        detail[(label, -value)] += 1
    if sum((value * count for (_, value), count in detail.items()), Decimal(0)) != total_discount:
        return {}
    try:
        evidence = _ah_discount_pdf_evidence(_extract_pdf_text(original_pdf), lines,
                                            grand_total=grand_total, total_discount=total_discount)
    except (ValueError, TypeError, ArithmeticError, OSError):
        return {}
    if evidence is None:
        return {}
    markers, offers, pdf_detail = evidence
    if pdf_detail != detail:
        return {}
    allocated = {}
    for kind in ("BBOX", "BONUS"):
        targets, entries = markers[kind], offers[kind]
        if (not entries or len(entries) != len(targets) or None in targets
                or len(set(targets)) != len(targets)):
            continue
        for index, offer_index, independent in _rank_receipt_discount_targets(
                lines, targets, entries, kind, aliases or {}):
            label, value = entries[offer_index]
            line = lines[index]
            if (index in allocated or line.line_total is None
                    or line.quantity is None or line.quantity <= 0 or value > line.line_total):
                continue
            allocated[index] = -value
            # Only one marked item + one offer is independent of name scoring.
            # Never learn from a fuzzy or previously remembered association.
            identity = _receipt_discount_product_key(line)
            offer_key = receipt_discount_alias_label(label)
            if independent and identity and independent_evidence is not None and len(offer_key) <= 240:
                independent_evidence.append((kind, offer_key, *identity))
    return allocated

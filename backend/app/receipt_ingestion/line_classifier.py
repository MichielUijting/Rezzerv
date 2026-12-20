"""
Technical Design Reference:
- TD Section: TD-03 Receipt ingestion en parsers
- Module Role: Receipt source parsing and data extraction
- Runtime Type: production
- Used By: see docs/technical/PYTHON-MODULE-CATALOG.md
- Depends On: see generated inventory
- Reads Data: see generated inventory
- Writes Data: no
- Status Authority: no
- Refactor Status: classify
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.receipt_ingestion.profiles.aldi import is_aldi_context, is_aldi_non_product_line
from app.receipt_ingestion.spaarzegels_terms import (
    contains_spaarzegels_metadata_token,
    contains_spaarzegels_priced_token,
    matches_spaarzegels_value_label,
    spaarzegels_metadata_tokens,
)

BLOCKING_CLASSIFICATIONS = {'ignore', 'metadata', 'footer_payment_tax'}
FOOTER_TOKENS = ('btw', 'vat', 'totaal', 'subtotaal', 'betaal', 'bankpas', 'pin', 'terminal', 'transactie')
DUTCH_DAY_TOKENS = ('maandag', 'dinsdag', 'woensdag', 'woernsdag', 'donderdag', 'vrijdag', 'zaterdag', 'zondag')
ARTICLE_CLASSIFICATIONS = {'product_candidate'}
NON_ARTICLE_CLASSIFICATIONS = {'ignore', 'metadata', 'footer_payment_tax'}
SUPPORTING_ARTICLE_CLASSIFICATIONS = {'amount_detail', 'continuation'}
LegacyLineCheck = Callable[[str], bool]

GENERIC_PAYMENT_TOKENS = (
    'te betalen', 'totaal te betalen', 'betaald', 'betaling', 'kaartbetaling',
    'pin', 'pinnen', 'bankpas', 'maestro', 'visa', 'mastercard', 'v pay', 'v-pay',
    'contactloos', 'contactless', 'contactiess', 'tontactless', 'contant', 'wisselgeld',
    'terminal', 'transactie', 'transactienr', 'autorisatie', 'akkoord', 'merchant',
    'kopie kaarthouder', 'klantticket',
)
GENERIC_TOTAL_TOKENS = (
    'totaal', 'subtotaal', 'sub totaal', 'bedrag euro', 'bedrag = euro',
    'total', 'subtotal', 'incl. btw', 'incl btw', 'totaal incl',
)
GENERIC_TAX_TOKENS = (
    'btw', 'vat', 'biw', 'bedrag excl', 'bedr.excl', 'btw-bedrag',
    'netto', 'bruto', 'excl.', 'excl ', 'incl.', 'incl ',
)
GENERIC_PRICE_REDUCTION_TOKENS = (
    'in prijs verlaagd', 'prijs verlaagd', 'prijsverlaging', 'afgeprijsd',
    'reduced price', 'price reduction',
)
GENERIC_DISCOUNT_TOKENS = (
    'korting', 'bonus', 'actie', 'prijsvoordeel', 'jouw voordeel', 'uw voordeel',
    'lidl plus korting', 'totaal korting', 'coupon', 'voucher', 'gratis',
) + GENERIC_PRICE_REDUCTION_TOKENS
GENERIC_METADATA_TOKENS = (
    'openingstijd', 'openingstijden', 'ma-vr', 'ma tm', 'ma t/m', 'periode',
    'filiaal', 'kassa', 'kassabon', 'bonnr', 'bon nr', 'bonnummer', 'referentie',
    'www.', 'http', 'kvk', 'iban', 'tel:', 'telefoon', 'servicebalie', 'klantenservice',
    'bedankt', 'welkom', 'tot ziens', 'bezoek ook', 'voorwaarden',
)
GENERIC_DEPOSIT_TOKENS = (
    'statiegeld retour', 'retour statiegeld', 'emballage retour', 'fust retour',
    'statiegeld', 'emballage', 'fust', 'st.geld',
)
GENERIC_SHIPPING_TOKENS = (
    'verzendkosten', 'verzend kosten', 'bezorgkosten', 'bezorg kosten',
    'shipping fee', 'delivery fee',
)
GENERIC_NON_INVENTORY_CHARGE_TOKENS = GENERIC_DEPOSIT_TOKENS + GENERIC_SHIPPING_TOKENS
GENERIC_SUPPORTING_AMOUNT_DETAIL_TOKENS = (
    'prijs per kg',
    'prijs/kg',
    'prijs per stuk',
)
PRICED_DISCOUNT_ARTICLE_TOKENS = (
    'korting', 'bonus', 'actie', 'prijsvoordeel', 'jouw voordeel', 'uw voordeel',
    'lidl plus korting', 'totaal korting',
)


def _default_false(_: str) -> bool:
    return False


def _normalize_store(value: str | None) -> str:
    return ''.join(ch.lower() for ch in str(value or '') if ch.isalnum())


def _has_amount(value: str) -> bool:
    return bool(re.search(r'(?<!\d)-?\d+[\.,]\d{2}(?!\d)', value))


def _normalize_ocr_total_token(value: str | None) -> str:
    token = str(value or '').strip().lower().strip(' .:-;')
    token = (
        token
        .replace('0', 'o')
        .replace('1', 'l')
        .replace('i', 'l')
        .replace('|', 'l')
        .replace('!', 'l')
    )
    return re.sub(r'[^a-z0-9]+', '', token)


def _looks_like_fuzzy_total_label(value: str | None) -> bool:
    candidate = re.sub(r'\s+', ' ', str(value or '')).strip(' .:-;')
    if not candidate:
        return False
    normalized = _normalize_ocr_total_token(candidate.split()[0])
    if normalized in {'totaal', 'totall', 'totaai', 'lotaal', 'lotall', 'lotaai'}:
        return True
    return bool(re.fullmatch(r'(?:t|l)otaal[a-z0-9]{1,20}', normalized))


def _is_summary_discount_line(lowered: str) -> bool:
    compact = re.sub(r'[^a-z0-9]+', '', str(lowered or '').lower())
    return 'totalekortingis' in compact or 'detotalekortingis' in compact


def _is_value_line_label_without_amount(lowered: str) -> bool:
    return matches_spaarzegels_value_label(lowered)


def _token_match(lowered: str, tokens: tuple[str, ...]) -> str | None:
    for token in tokens:
        token_value = str(token or '').strip().lower()
        if not token_value:
            continue
        # Retailer abbreviations may be punctuation-delimited (ger.st.geld),
        # but must never match a longer product word such as st.geldvrij.
        if token_value == 'st.geld':
            if re.search(r'(?<![a-z0-9])st\.\s*geld(?![a-z0-9])', lowered):
                return token
            continue
        if re.fullmatch(r'[a-z0-9]+', token_value):
            if re.search(rf'(?<![a-z0-9]){re.escape(token_value)}(?![a-z0-9])', lowered):
                return token
            continue
        if token_value in lowered:
            return token
    return None


def receipt_financial_candidate_line_type(
    line: str,
    *,
    has_amount: bool = True,
) -> str | None:
    """Return the canonical type for a priced non-inventory receipt component.

    This function belongs to the ingestion classifier layer: receipt text may be
    inspected here, but downstream business semantics must consume only the
    canonical ``line_type`` produced from this decision.

    A label without a parsed amount is never promoted to a financial candidate;
    this keeps headers, explanatory text, totals and payment metadata out of the
    persisted logical receipt lines.
    """
    if not has_amount:
        return None
    lowered = re.sub(r'\s+', ' ', str(line or '')).strip().lower()
    if not lowered:
        return None
    if _token_match(lowered, GENERIC_DEPOSIT_TOKENS):
        return 'deposit'
    if _token_match(lowered, GENERIC_SHIPPING_TOKENS):
        return 'shipping'
    if _token_match(lowered, GENERIC_PRICE_REDUCTION_TOKENS):
        return 'discount'
    return None


def _priced_article_value_token(lowered: str) -> str | None:
    if not _has_amount(lowered):
        return None
    if _is_summary_discount_line(lowered):
        return None
    if _looks_like_fuzzy_total_label(lowered):
        return None
    if _token_match(lowered, GENERIC_PAYMENT_TOKENS):
        return None
    if _token_match(lowered, GENERIC_TAX_TOKENS):
        return None
    if _token_match(lowered, GENERIC_NON_INVENTORY_CHARGE_TOKENS):
        return None
    return contains_spaarzegels_priced_token(lowered) or _token_match(lowered, PRICED_DISCOUNT_ARTICLE_TOKENS)


def _footer_or_metadata(lowered: str) -> str:
    if any(token in lowered for token in FOOTER_TOKENS) or _looks_like_fuzzy_total_label(lowered):
        return 'footer_payment_tax'
    return 'metadata'


def _decision(classification: str, rule: str, matched: str | None = None, *, stage: str = 'generic') -> dict[str, Any]:
    return {'classification': classification, 'stage': stage, 'rule': rule, 'matched': matched}


def _generic_non_article_trace(line: str) -> dict[str, Any] | None:
    normalized = re.sub(r'\s+', ' ', str(line or '')).strip()
    if not normalized:
        return _decision('ignore', 'EMPTY_OR_WHITESPACE_LINE')
    lowered = normalized.lower()
    upper = normalized.upper().replace(',', '.')
    financial_line_type = receipt_financial_candidate_line_type(
        normalized,
        has_amount=_has_amount(lowered),
    )
    if financial_line_type is not None:
        if financial_line_type == 'deposit':
            matched = _token_match(lowered, GENERIC_DEPOSIT_TOKENS)
        elif financial_line_type == 'shipping':
            matched = _token_match(lowered, GENERIC_SHIPPING_TOKENS)
        else:
            matched = _token_match(lowered, GENERIC_PRICE_REDUCTION_TOKENS)
        return _decision(
            'product_candidate',
            'GENERIC_PRICED_FINANCIAL_COMPONENT',
            matched,
        )
    supporting_amount_token = _token_match(lowered, GENERIC_SUPPORTING_AMOUNT_DETAIL_TOKENS)
    if supporting_amount_token:
        suffix = lowered.split(supporting_amount_token, 1)[1].strip(" :-\t")
        if not suffix or not any(ch.isalpha() for ch in suffix):
            return _decision('amount_detail', 'GENERIC_SUPPORTING_AMOUNT_DETAIL_TOKEN', supporting_amount_token)
    if _is_value_line_label_without_amount(lowered):
        return _decision('product_candidate', 'GENERIC_VALUE_LINE_LABEL_FROM_SAVINGS_ACTION', normalized)
    if re.fullmatch(r'(?:ZA|ZO|ZON)\s+\d{1,2}\.\d{2}', upper):
        return _decision('metadata', 'GENERIC_REGEX_SHORT_DAY_TIME', normalized)
    if re.fullmatch(r'\d{1,2}:\d{2}(?::\d{2})?', lowered):
        return _decision('metadata', 'GENERIC_REGEX_STANDALONE_TIME', normalized)
    if re.fullmatch(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}.*', lowered):
        return _decision('metadata', 'GENERIC_REGEX_DATE_PREFIX', normalized)
    if re.search(r'\d{1,2}[/-]\d{1,2}[/-]\d{4}', normalized):
        return _decision('metadata', 'GENERIC_REGEX_DATE_ANYWHERE', normalized)
    if any(day in lowered for day in DUTCH_DAY_TOKENS) and ('t/m' in lowered or ' tot ' in lowered):
        return _decision('metadata', 'GENERIC_DUTCH_DAY_RANGE', _token_match(lowered, DUTCH_DAY_TOKENS))
    if re.match(r'^[A-Z]\s+\d{1,2}[,.]\d{2}%\b', normalized.upper()):
        return _decision('footer_payment_tax', 'GENERIC_REGEX_VAT_CODE_PERCENT', normalized)
    if re.fullmatch(r'(?:[a-z]\s*)?\d{1,2}[,.]\d{2}\s*%.*', lowered):
        return _decision('footer_payment_tax', 'GENERIC_REGEX_PERCENT_LINE', normalized)
    if re.fullmatch(r'\d{1,4}[.]\d{2}', normalized) or re.fullmatch(r'\d{1,4},\d{2}', normalized):
        return _decision('footer_payment_tax', 'GENERIC_REGEX_STANDALONE_AMOUNT', normalized)
    if _looks_like_fuzzy_total_label(normalized):
        return _decision('footer_payment_tax', 'GENERIC_FUZZY_TOTAL_LABEL', normalized)
    if _is_summary_discount_line(lowered):
        return _decision('footer_payment_tax', 'GENERIC_SUMMARY_DISCOUNT_LINE', normalized)
    for tokens, classification, rule in (
        (GENERIC_PAYMENT_TOKENS, 'footer_payment_tax', 'GENERIC_PAYMENT_TOKENS'),
        (GENERIC_TAX_TOKENS, 'footer_payment_tax', 'GENERIC_TAX_TOKENS'),
        (GENERIC_NON_INVENTORY_CHARGE_TOKENS, 'footer_payment_tax', 'GENERIC_NON_INVENTORY_CHARGE_TOKENS'),
    ):
        token = _token_match(lowered, tokens)
        if token:
            return _decision(classification, rule, token)
    token = _priced_article_value_token(lowered)
    if token:
        return _decision('product_candidate', 'GENERIC_PRICED_DISCOUNT_OR_SPAARZEGELS_LINE', token)
    for tokens, classification, rule in (
        (GENERIC_TOTAL_TOKENS, 'footer_payment_tax', 'GENERIC_TOTAL_TOKENS'),
        (GENERIC_DISCOUNT_TOKENS, 'footer_payment_tax', 'GENERIC_DISCOUNT_TOKENS'),
        (spaarzegels_metadata_tokens(), 'metadata', 'GENERIC_SPAARZEGELS_TERMS'),
    ):
        token = _token_match(lowered, tokens)
        if token:
            return _decision(classification, rule, token)
    token = _token_match(lowered, GENERIC_METADATA_TOKENS)
    if token and not _has_amount(lowered):
        return _decision('metadata', 'GENERIC_METADATA_TOKENS_NO_AMOUNT', token)
    return None


def _generic_non_article_classification(line: str) -> str | None:
    decision = _generic_non_article_trace(line)
    return str(decision.get('classification')) if decision else None


def _store_specific_non_article_trace(line: str, store_name: str | None = None, filename: str | None = None) -> dict[str, Any] | None:
    normalized = re.sub(r'\s+', ' ', str(line or '')).strip()
    if not normalized:
        return _decision('ignore', 'EMPTY_OR_WHITESPACE_LINE', stage='store_specific')
    lowered = normalized.lower()
    store_key = _normalize_store(store_name) or _normalize_store(filename)
    if _is_value_line_label_without_amount(lowered):
        return _decision('product_candidate', 'STORE_VALUE_LINE_LABEL_FROM_SAVINGS_ACTION', normalized, stage='store_specific')
    common_payment_footer_tokens = (
        'te betalen', 'totaal', 'subtotaal', 'totaal incl', 'btw', 'vat',
        'pin', 'bankpas', 'maestro', 'visa', 'mastercard', 'contactloos',
        'contactless', 'contactiess', 'tontactless', 'terminal', 'transactie',
        'transactienr', 'betaling', 'betaald', 'wisselgeld', 'kasbon', 'bonnr',
        'bon nr', 'bonnummer', 'referentie',
    )
    token = _token_match(lowered, common_payment_footer_tokens)
    if token:
        return _decision(_footer_or_metadata(lowered), 'STORE_COMMON_PAYMENT_FOOTER_TOKENS', token, stage='store_specific')
    if _looks_like_fuzzy_total_label(normalized):
        return _decision('footer_payment_tax', 'STORE_FUZZY_TOTAL_LABEL', normalized, stage='store_specific')
    if _is_summary_discount_line(lowered):
        return _decision('footer_payment_tax', 'STORE_SUMMARY_DISCOUNT_LINE', normalized, stage='store_specific')
    if re.fullmatch(r'(?:[a-z]\s*)?\d{1,2}[,.]\d{2}\s*%.*', lowered):
        return _decision('footer_payment_tax', 'STORE_REGEX_PERCENT_LINE', normalized, stage='store_specific')
    if re.fullmatch(r'\d{1,2}:\d{2}(?::\d{2})?', lowered):
        return _decision('metadata', 'STORE_REGEX_STANDALONE_TIME', normalized, stage='store_specific')
    if re.fullmatch(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}.*', lowered):
        return _decision('metadata', 'STORE_REGEX_DATE_PREFIX', normalized, stage='store_specific')
    if is_aldi_context(store_name, filename) or 'aldi' in store_key:
        if is_aldi_non_product_line(normalized):
            return _decision('metadata', 'ALDI_FRAME_NON_PRODUCT_LINE', normalized, stage='store_specific')
        token = _token_match(lowered, ('statiegeld retour', 'emballage retour', 'retour statiegeld', 'saldo', 'kaart', 'autoriseert', 'autorisatie'))
        if token:
            return _decision('footer_payment_tax', 'ALDI_NON_ARTICLE_TOKENS', token, stage='store_specific')
        token = _token_match(lowered, ('aldi', 'aldi markt', 'filiaal', 'welkom', 'klantbon', 'kassabon', 'uw voordeel', 'bedankt', 'tot ziens', 'www.', 'kvk', 'iban', 'tel'))
        if token:
            return _decision('metadata', 'ALDI_METADATA_TOKENS', token, stage='store_specific')
    if 'plus' in store_key:
        if _is_summary_discount_line(lowered):
            return _decision('footer_payment_tax', 'PLUS_SUMMARY_DISCOUNT_LINE', normalized, stage='store_specific')
        if _looks_like_fuzzy_total_label(normalized):
            return _decision('footer_payment_tax', 'PLUS_FUZZY_TOTAL_LABEL', normalized, stage='store_specific')
        token = _priced_article_value_token(lowered)
        if token:
            return _decision('product_candidate', 'PLUS_PRICED_DISCOUNT_OR_SPAARZEGELS_LINE', token, stage='store_specific')
        token = contains_spaarzegels_metadata_token(lowered)
        if token:
            return _decision('metadata', 'PLUS_SPAARZEGELS_TERMS', token, stage='store_specific')
        token = _token_match(lowered, ('plus', 'bedankt', 'welkom', 'filiaal', 'kassabon', 'www.', 'kvk', 'iban', 'tel', 'servicebalie', 'klantenservice'))
        if token and not re.search(r'\d+[,.]\d{2}', lowered):
            return _decision('metadata', 'PLUS_METADATA_TOKENS_NO_AMOUNT', token, stage='store_specific')
    return None


def _store_specific_non_article_classification(line: str, store_name: str | None = None, filename: str | None = None) -> str | None:
    decision = _store_specific_non_article_trace(line, store_name=store_name, filename=filename)
    return str(decision.get('classification')) if decision else None


def _non_article_reason(classification: str | None, line: str) -> str:
    normalized = re.sub(r'\s+', ' ', str(line or '')).strip()
    lowered = normalized.lower()
    if classification == 'footer_payment_tax':
        if _looks_like_fuzzy_total_label(normalized) or any(token in lowered for token in ('totaal', 'subtotaal')):
            return 'total_or_subtotal_line'
        if any(token in lowered for token in ('btw', 'vat', 'biw', 'netto', 'bruto')):
            return 'vat_line'
        if any(token in lowered for token in ('betaal', 'bankpas', 'pin', 'terminal', 'transactie', 'maestro', 'visa', 'mastercard', 'contactless', 'contactloos')):
            return 'payment_line'
        if _token_match(lowered, GENERIC_NON_INVENTORY_CHARGE_TOKENS):
            return 'non_inventory_charge_or_deposit_line'
        if _is_summary_discount_line(lowered) or any(token in lowered for token in ('korting', 'bonus', 'actie', 'prijsvoordeel', 'voordeel', 'coupon')):
            return 'discount_or_promotion_line'
        if re.fullmatch(r'\d{1,4}[.,]\d{2}', normalized):
            return 'standalone_amount_line'
        return 'footer_payment_tax_line'
    if classification == 'metadata':
        if re.search(r'\d{1,2}[/-]\d{1,2}[/-]\d{4}', normalized):
            return 'date_or_time_metadata'
        if any(day in lowered for day in DUTCH_DAY_TOKENS):
            return 'date_or_period_metadata'
        if contains_spaarzegels_metadata_token(lowered):
            return 'spaarzegels_metadata'
        return 'receipt_metadata'
    if classification == 'ignore':
        return 'noise_or_unclassified_line'
    if classification == 'amount_detail':
        return 'supporting_amount_detail_not_standalone_article'
    if classification == 'continuation':
        return 'label_continuation_needs_article_context'
    return 'unknown_classification'


def trace_receipt_text_line_classification(
    line: str,
    *,
    store_name: str | None = None,
    filename: str | None = None,
    detail_only_re: re.Pattern | None = None,
    qty_first_re: re.Pattern | None = None,
    label_first_re: re.Pattern | None = None,
    should_skip_receipt_line: LegacyLineCheck | None = None,
    looks_like_non_product_receipt_label: LegacyLineCheck | None = None,
    looks_like_item_label_only: LegacyLineCheck | None = None,
) -> dict[str, Any]:
    normalized = re.sub(r'\s+', ' ', str(line or '')).strip()
    if len(normalized) < 2:
        return _decision('ignore', 'TOO_SHORT_LINE', normalized, stage='precheck')
    generic_non_article = _generic_non_article_trace(normalized)
    if generic_non_article is not None:
        return generic_non_article
    store_specific = _store_specific_non_article_trace(normalized, store_name=store_name, filename=filename)
    if store_specific is not None:
        return store_specific
    lowered = normalized.lower()
    should_skip = should_skip_receipt_line or _default_false
    if should_skip(normalized):
        return _decision(_footer_or_metadata(lowered), 'LEGACY_SHOULD_SKIP_RECEIPT_LINE', normalized, stage='legacy_callback')
    looks_non_product = looks_like_non_product_receipt_label or _default_false
    if looks_non_product(normalized):
        return _decision(_footer_or_metadata(lowered), 'LEGACY_LOOKS_LIKE_NON_PRODUCT_LABEL', normalized, stage='legacy_callback')
    if detail_only_re is not None and detail_only_re.match(normalized):
        return _decision('amount_detail', 'DETAIL_ONLY_RE', normalized, stage='parser_regex')
    if qty_first_re is not None and qty_first_re.match(normalized):
        return _decision('product_candidate', 'QTY_FIRST_RE', normalized, stage='parser_regex')
    if label_first_re is not None and label_first_re.match(normalized):
        return _decision('product_candidate', 'LABEL_FIRST_RE', normalized, stage='parser_regex')
    looks_item_label = looks_like_item_label_only or _default_false
    if looks_item_label(normalized):
        return _decision('continuation', 'LEGACY_LOOKS_LIKE_ITEM_LABEL_ONLY', normalized, stage='legacy_callback')
    return _decision('ignore', 'NO_RULE_MATCHED', normalized, stage='fallback')


def classify_receipt_text_line(
    line: str,
    *,
    store_name: str | None = None,
    filename: str | None = None,
    detail_only_re: re.Pattern | None = None,
    qty_first_re: re.Pattern | None = None,
    label_first_re: re.Pattern | None = None,
    should_skip_receipt_line: LegacyLineCheck | None = None,
    looks_like_non_product_receipt_label: LegacyLineCheck | None = None,
    looks_like_item_label_only: LegacyLineCheck | None = None,
) -> str:
    decision = trace_receipt_text_line_classification(
        line,
        store_name=store_name,
        filename=filename,
        detail_only_re=detail_only_re,
        qty_first_re=qty_first_re,
        label_first_re=label_first_re,
        should_skip_receipt_line=should_skip_receipt_line,
        looks_like_non_product_receipt_label=looks_like_non_product_receipt_label,
        looks_like_item_label_only=looks_like_item_label_only,
    )
    return str(decision.get('classification') or 'ignore')


def diagnose_article_line_classification(
    line: str,
    *,
    store_name: str | None = None,
    filename: str | None = None,
    detail_only_re: re.Pattern | None = None,
    qty_first_re: re.Pattern | None = None,
    label_first_re: re.Pattern | None = None,
    should_skip_receipt_line: LegacyLineCheck | None = None,
    looks_like_non_product_receipt_label: LegacyLineCheck | None = None,
    looks_like_item_label_only: LegacyLineCheck | None = None,
    extra_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized = re.sub(r'\s+', ' ', str(line or '')).strip()
    trace = trace_receipt_text_line_classification(
        normalized,
        store_name=store_name,
        filename=filename,
        detail_only_re=detail_only_re,
        qty_first_re=qty_first_re,
        label_first_re=label_first_re,
        should_skip_receipt_line=should_skip_receipt_line,
        looks_like_non_product_receipt_label=looks_like_non_product_receipt_label,
        looks_like_item_label_only=looks_like_item_label_only,
    )
    classification = str(trace.get('classification') or 'ignore')
    if classification in ARTICLE_CLASSIFICATIONS:
        article_decision = 'ARTIKEL_MET_PRIJS'
        reason = 'matched_article_with_price_pattern'
        include_in_article_sum = True
    elif classification in SUPPORTING_ARTICLE_CLASSIFICATIONS:
        article_decision = 'ONDERSTEUNENDE_ARTIKELINFO'
        reason = _non_article_reason(classification, normalized)
        include_in_article_sum = False
    else:
        article_decision = 'GEEN_ARTIKEL'
        reason = _non_article_reason(classification, normalized)
        include_in_article_sum = False
    return {
        'raw_line': line,
        'normalized_line': normalized,
        'store_name': store_name,
        'filename': filename,
        'classification': classification,
        'article_decision': article_decision,
        'include_in_article_sum': include_in_article_sum,
        'reason': reason,
        'rule': trace.get('rule'),
        'stage': trace.get('stage'),
        'matched': trace.get('matched'),
        'trace': trace,
        'extra_context': dict(extra_context or {}),
    }


def classification_allows_append(classification: str | None) -> bool:
    return str(classification or '') in (ARTICLE_CLASSIFICATIONS | {'continuation'})

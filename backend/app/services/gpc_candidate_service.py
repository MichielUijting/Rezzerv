from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
import re
from typing import Any, Iterable

from app.services.product_taxonomy_store import (
    classify_product_intent_from_taxonomy,
    contains_taxonomy_term,
    get_taxonomy_metadata_for_intent,
    load_gpc_candidate_strategy,
    load_gpc_candidate_terms,
    load_product_variant_terms,
    load_taxonomy_rules,
    normalize_taxonomy_text,
)


_GENERIC_TOKENS = {
    "albert", "heijn", "ah", "jumbo", "lidl", "plus", "aldi",
    "product", "artikel", "food", "foods", "voedingsmiddelen",
    "organic", "biologisch", "bio", "the", "and", "with", "voor",
    "van", "met", "zonder", "een", "het", "de", "en",
}

_SEMANTIC_GPC_DESCRIPTOR_TOKENS = {
    "prepared",
    "processed", "ongebrand", "ongebrande", "gebrand", "gebrande",
    "gezouten", "ongezouten", "rauw", "rauwe", "raw", "roasted", "unroasted",
    "salted", "unsalted", "bereid", "bereide", "bewerkt", "bewerkte",
    "onbewerkt", "onverwerkt", "perishable", "frozen", "shelf", "stable",
    "beperkt", "houdbaar", "houdbare", "diepvries",
}

_COMPOUND_SUFFIXES = (
    "blokjes", "blokje", "blokken", "blok",
    "reepjes", "reepje", "repen", "reep",
    "stukjes", "stukje", "stukken", "stuk",
    "plakjes", "plakje", "plakken", "plak",
    "schijfjes", "schijfje", "schijven", "schijf",
    "snippers", "snipper",
)


def _semantic_anchor_tokens(signal_tokens: Iterable[str]) -> set[str]:
    return {
        token
        for token in signal_tokens
        if token not in _SEMANTIC_GPC_DESCRIPTOR_TOKENS
    }

_FIELD_WEIGHTS = {
    "product_name": 1.45,
    "category": 1.30,
    "external_product_name": 1.35,
    "external_category": 1.30,
    "external_categories": 1.15,
    "external_category_tags": 1.50,
    "external_search_text": 1.10,
    "taxonomy_canonical_name": 1.55,
    "taxonomy_product_type": 1.50,
    "taxonomy_category": 1.05,
    "taxonomy_synonym": 1.15,
    "taxonomy_gpc_candidate_term": 0.55,
    "taxonomy_gpc_variant_candidate_term": 1.35,
}

_SEMANTIC_GPC_SIGNAL_SOURCES = {
    "taxonomy_gpc_candidate_term",
    "taxonomy_gpc_variant_candidate_term",
}

_EXTERNAL_TAXONOMY_SIGNAL_SOURCES = {
    "external_category_tags",
}

# OFF ancestor categories describe a large food collection, not a product.
# "plant based food" must never supply the anchor "plant" for garden plants.
_BROAD_FOOD_CATEGORY_PHRASES = (
    'plant based foods and beverages', 'plant based food and beverage',
    'plant based foods', 'plant based food', 'foods and beverages',
    'food and beverage', 'plantaardige voedingsmiddelen', 'plantaardige voeding',
)
_CATEGORY_CONTEXT_SOURCES = {
    'category', 'external_category', 'external_categories',
    'external_category_tags', 'external_search_text',
}

_ANCHOR_REQUIRED_SIGNAL_SOURCES = (
    _SEMANTIC_GPC_SIGNAL_SOURCES | _EXTERNAL_TAXONOMY_SIGNAL_SOURCES
)

_DUTCH_HIERARCHY_WEIGHTS = {
    "brick_description_nl": 1.00,
    "class_description_nl": 0.72,
    "family_description_nl": 0.42,
    "segment_description_nl": 0.18,
}

_ENGLISH_HIERARCHY_WEIGHTS = {
    "brick_description_en": 0.95,
    "class_description_en": 0.68,
    "family_description_en": 0.40,
    "segment_description_en": 0.16,
}


def _compound_stems(value: str) -> list[str]:
    """Return generic Dutch compound stems without translating product meaning."""
    normalized = normalize_taxonomy_text(value)
    stems: list[str] = []
    seen: set[str] = set()
    for token in normalized.split():
        for suffix in sorted(_COMPOUND_SUFFIXES, key=len, reverse=True):
            if not token.endswith(suffix):
                continue
            stem = token[:-len(suffix)]
            if len(stem) < 4 or stem in seen:
                break
            seen.add(stem)
            stems.append(stem)
            break
    return stems


def _singularize_external_taxonomy_token(token: str) -> str:
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith(("ches", "shes", "sses", "xes", "zes", "oes")):
        return token[:-2]
    if len(token) > 4 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def _external_taxonomy_tag_variants(value: str) -> list[str]:
    raw = " ".join(str(value or "").strip().split())
    if ":" in raw:
        prefix, remainder = raw.split(":", 1)
        if 2 <= len(prefix) <= 3 and prefix.isalpha():
            raw = remainder
    normalized = normalize_taxonomy_text(raw)
    if not normalized:
        return []
    variants = [normalized]
    singular = " ".join(
        _singularize_external_taxonomy_token(token)
        for token in normalized.split()
    )
    if singular and singular != normalized:
        variants.append(singular)
    return variants


def _flatten_text(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        result: list[str] = []
        for item in value:
            result.extend(_flatten_text(item))
        return result
    normalized = " ".join(str(value or "").strip().split())
    return [normalized] if normalized else []


def _meaningful_tokens(value: str) -> list[str]:
    normalized = normalize_taxonomy_text(value)
    tokens: list[str] = []
    for token in normalized.split():
        if len(token) < 3 or token in _GENERIC_TOKENS or token.isdigit():
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens


def _append_signal(
    signals: list[dict[str, Any]],
    seen: set[str],
    text_value: str,
    *,
    source: str,
    weight: float,
) -> None:
    normalized = normalize_taxonomy_text(text_value)
    if source in _CATEGORY_CONTEXT_SOURCES:
        for phrase in _BROAD_FOOD_CATEGORY_PHRASES:
            normalized = re.sub(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', ' ', normalized)
        normalized = ' '.join(normalized.split())
    if not normalized or normalized in seen:
        return
    tokens = _meaningful_tokens(normalized)
    if not tokens:
        return
    seen.add(normalized)
    signals.append({
        "text": text_value,
        "normalized": normalized,
        "tokens": tokens,
        "source": source,
        "weight": float(weight),
    })


def _add_signal(
    signals: list[dict[str, Any]],
    seen: set[str],
    value: Any,
    *,
    source: str,
    weight: float,
) -> None:
    for text_value in _flatten_text(value):
        if source in _EXTERNAL_TAXONOMY_SIGNAL_SOURCES:
            for variant in _external_taxonomy_tag_variants(text_value):
                _append_signal(signals, seen, variant, source=source, weight=weight)
            continue
        _append_signal(signals, seen, text_value, source=source, weight=weight)
        if source in _SEMANTIC_GPC_SIGNAL_SOURCES:
            continue
        for stem in _compound_stems(text_value):
            _append_signal(
                signals,
                seen,
                stem,
                source="compound_stem",
                weight=float(weight) * 0.92,
            )


def build_product_signals(metadata: dict[str, Any]) -> dict[str, Any]:
    """Build reusable product signals from canonical product and external metadata.

    Existing product-taxonomy synonyms and generic compound stems are reused.
    Candidate ranking prefers the official Dutch GPC translations. Existing
    semantic GPC terms and English official descriptions are fallback evidence.
    No Brickcode allowlist is used: every official GPC row remains eligible.
    """

    signals: list[dict[str, Any]] = []
    seen: set[str] = set()

    for field in (
        "product_name",
        "category",
        "external_product_name",
        "external_category",
        "external_categories",
        "external_category_tags",
        "external_search_text",
    ):
        _add_signal(
            signals,
            seen,
            metadata.get(field),
            source=field,
            weight=_FIELD_WEIGHTS[field],
        )

    intent_source = " ".join(
        _flatten_text(metadata.get("product_name"))
        + _flatten_text(metadata.get("category"))
        + _flatten_text(metadata.get("external_product_name"))
        + _flatten_text(metadata.get("external_category"))
        + _flatten_text(metadata.get("external_categories"))
        + _flatten_text(metadata.get("external_category_tags"))
        + _flatten_text(metadata.get("external_search_text"))
    )
    requested_intent = str(metadata.get("product_intent") or "").strip()
    intent_key = requested_intent if requested_intent and load_gpc_candidate_strategy(requested_intent) else ""
    if not intent_key:
        intent_key = classify_product_intent_from_taxonomy(intent_source)
    taxonomy_metadata = get_taxonomy_metadata_for_intent(intent_key)

    if intent_key:
        for field in ("canonical_name", "product_type", "category"):
            source = f"taxonomy_{field}"
            _add_signal(
                signals,
                seen,
                taxonomy_metadata.get(field),
                source=source,
                weight=_FIELD_WEIGHTS[source],
            )

        normalized_intent_source = normalize_taxonomy_text(intent_source)
        for variant_rule in load_product_variant_terms(intent_key):
            normalized_variant = str(variant_rule.get("normalized_variant_term") or "")
            if not contains_taxonomy_term(normalized_intent_source, normalized_variant):
                continue
            for candidate_term in variant_rule.get("gpc_candidate_terms") or ():
                _add_signal(
                    signals,
                    seen,
                    candidate_term,
                    source="taxonomy_gpc_variant_candidate_term",
                    weight=_FIELD_WEIGHTS["taxonomy_gpc_variant_candidate_term"],
                )

        for candidate_term in load_gpc_candidate_terms(intent_key):
            _add_signal(
                signals,
                seen,
                candidate_term,
                source="taxonomy_gpc_candidate_term",
                weight=_FIELD_WEIGHTS["taxonomy_gpc_candidate_term"],
            )

        synonym_count = 0
        for rule in load_taxonomy_rules():
            if str(rule.get("intent_key") or "") != intent_key:
                continue
            _add_signal(
                signals,
                seen,
                rule.get("normalized_term"),
                source="taxonomy_synonym",
                weight=_FIELD_WEIGHTS["taxonomy_synonym"],
            )
            synonym_count += 1
            if synonym_count >= 16:
                break

    signals.sort(key=lambda row: (-float(row["weight"]), -len(row["tokens"]), row["normalized"]))
    return {
        "intent_key": intent_key,
        "taxonomy": taxonomy_metadata,
        "signals": signals[:28],
    }


def _candidate_haystacks(candidate: dict[str, Any], normalize_label=normalize_taxonomy_text) -> dict[str, str]:
    result: dict[str, str] = {}
    is_dutch_reference = str(candidate.get("reference_source") or "").strip() == "gs1_gpc_nl"
    for level in ("brick", "class", "family", "segment"):
        display_field = f"{level}_description"
        nl_field = f"{level}_description_nl"
        en_field = f"{level}_description_en"
        display_value = normalize_label(str(candidate.get(display_field) or ""))
        nl_value = normalize_label(str(candidate.get(nl_field) or ""))
        en_value = normalize_label(str(candidate.get(en_field) or ""))
        # De canonieke gebruikerszichtbare referentie levert Nederlandse
        # labels in de generieke description-velden. Alleen wanneer een
        # expliciete Engelse variant aanwezig is, mag die als interne
        # fallback-evidence worden gebruikt.
        if not nl_value and display_value and is_dutch_reference:
            nl_value = display_value
        if not en_value and display_value and not nl_value:
            en_value = display_value
        result[nl_field] = nl_value
        result[en_field] = en_value
    return result


class PreparedGpcCandidates:
    """Request-scoped index of the exact evidence the existing scorer requires.

    It excludes only candidates with no matching semantic anchor at any
    hierarchy level. Full scoring, weights, tie-breaking and confidence remain
    in the existing ranker. Nothing is retained across catalogue requests.
    """

    def __init__(self, candidates: Iterable[dict[str, Any]]):
        self.rows: list[tuple[dict[str, Any], dict[str, str]]] = []
        self._tokens: dict[str, frozenset[str]] = {}
        self._by_token: dict[str, set[int]] = {}
        self._anchor_cache: dict[str, frozenset[int]] = {}
        normalize_label = lru_cache(maxsize=8192)(normalize_taxonomy_text)
        for raw in candidates:
            candidate = dict(raw)
            if not str(candidate.get("brick_code") or "").strip():
                continue
            haystacks = _candidate_haystacks(candidate, normalize_label)
            index = len(self.rows)
            self.rows.append((candidate, haystacks))
            for label in set(haystacks.values()):
                if label:
                    for token in self.token_set(label):
                        self._by_token.setdefault(token, set()).add(index)

    def token_set(self, text: str) -> frozenset[str]:
        if text not in self._tokens:
            self._tokens[text] = frozenset(_meaningful_tokens(text))
        return self._tokens[text]

    def _anchor_matches(self, anchor: str) -> frozenset[int]:
        if anchor not in self._anchor_cache:
            matches = set(self._by_token.get(anchor, ()))
            if len(anchor) >= 5:
                for token, indexes in self._by_token.items():
                    if len(token) >= 5 and (anchor in token or token in anchor):
                        matches.update(indexes)
            if len(self._anchor_cache) >= 256:
                self._anchor_cache.clear()
            self._anchor_cache[anchor] = frozenset(matches)
        return self._anchor_cache[anchor]

    def matching_rows(self, signals: list[dict[str, Any]]) -> Iterable[tuple[dict[str, Any], dict[str, str]]]:
        anchors = _semantic_anchor_tokens(
            token for signal in signals for token in (signal.get("tokens") or ())
        )
        indexes: set[int] = set()
        for anchor in anchors:
            indexes.update(self._anchor_matches(anchor))
        # Preserve source order for otherwise identical sort keys.
        return (self.rows[index] for index in sorted(indexes))


def prepare_gpc_candidates(candidates: Iterable[dict[str, Any]]) -> PreparedGpcCandidates:
    return PreparedGpcCandidates(candidates)


def _location_score(
    signal_text: str,
    signal_tokens: tuple[str, ...],
    requires_exact_anchor: bool,
    haystack: str,
    token_set,
) -> float:
    # Pure comparison of product evidence against an official hierarchy label.
    # Many Bricks share the same Class, Family and Segment descriptions.
    if not haystack:
        return 0.0
    haystack_tokens = token_set(haystack)
    signal_token_set = set(signal_tokens)
    # Processing words and spelling similarity alone are not product evidence.
    anchors = _semantic_anchor_tokens(signal_tokens)
    if not anchors or not any(
        anchor == token or (len(anchor) >= 5 and len(token) >= 5 and (anchor in token or token in anchor))
        for anchor in anchors for token in haystack_tokens
    ):
        return 0.0
    if requires_exact_anchor and not (anchors & haystack_tokens):
        return 0.0
    location_score = 0.0
    if signal_text and signal_text == haystack:
        location_score += 7.0
    elif signal_text and signal_text in haystack:
        location_score += 5.0
    overlap = len(signal_token_set & haystack_tokens)
    if signal_tokens and overlap:
        location_score += 3.0 * (overlap / len(signal_token_set))
    elif signal_tokens and haystack_tokens:
        partial_overlap = 0
        for signal_token in signal_token_set:
            if len(signal_token) < 5:
                continue
            if any(len(haystack_token) >= 5 and (signal_token in haystack_token or haystack_token in signal_token) for haystack_token in haystack_tokens):
                partial_overlap += 1
        if partial_overlap:
            location_score += 1.8 * (partial_overlap / len(signal_token_set))
    if len(signal_text) >= 5 and len(haystack) >= 5:
        fuzzy = SequenceMatcher(None, signal_text, haystack).ratio()
        if fuzzy >= 0.66:
            location_score += (fuzzy - 0.60) * 3.0
    return location_score


def _signal_match(signal: dict[str, Any], haystacks: dict[str, str], hierarchy_weights: dict[str, float], score_location) -> tuple[float, str]:
    signal_text = str(signal.get("normalized") or "")
    signal_tokens = tuple(signal.get("tokens") or ())
    signal_weight = float(signal.get("weight") or 1.0)
    requires_exact_anchor = str(signal.get("source") or "") in _ANCHOR_REQUIRED_SIGNAL_SOURCES
    best_score = 0.0
    best_field = ""
    for field, hierarchy_weight in hierarchy_weights.items():
        haystack = haystacks.get(field) or ""
        if not haystack:
            continue
        location_score = score_location(signal_text, signal_tokens, requires_exact_anchor, haystack)
        weighted = location_score * hierarchy_weight * signal_weight
        if weighted > best_score:
            best_score = weighted
            best_field = field
    return best_score, best_field


def _score_candidate(signals: list[dict[str, Any]], haystacks: dict[str, str], hierarchy_weights: dict[str, float], score_location) -> tuple[float, list[tuple[float, str, str, str]]]:
    total = 0.0
    evidence: list[tuple[float, str, str, str]] = []
    matched: set[tuple[str, str]] = set()
    for signal in signals:
        score, field = _signal_match(signal, haystacks, hierarchy_weights, score_location)
        if score <= 0:
            continue
        total += score
        key = (str(signal.get("normalized") or ""), field)
        if key in matched:
            continue
        matched.add(key)
        evidence.append((score, str(signal.get("text") or ""), field, str(signal.get("source") or "")))
    evidence.sort(key=lambda item: (-item[0], item[1]))
    return total, evidence[:4]


def _confidence_label(value: float) -> str:
    if value >= 0.78:
        return "hoog"
    if value >= 0.58:
        return "redelijk"
    return "laag"


def rank_gpc_candidates(candidates: Iterable[dict[str, Any]] | PreparedGpcCandidates, signal_bundle: dict[str, Any], *, limit: int = 5) -> list[dict[str, Any]]:
    """Rank all official GPC rows, preferring official Dutch translations."""
    signals = list(signal_bundle.get("signals") or [])
    if not signals:
        return []
    direct_signals = [signal for signal in signals if str(signal.get("source") or "") not in _SEMANTIC_GPC_SIGNAL_SOURCES]
    prepared = candidates if isinstance(candidates, PreparedGpcCandidates) else prepare_gpc_candidates(candidates)

    @lru_cache(maxsize=65536)
    def score_location(signal_text, signal_tokens, requires_exact_anchor, haystack):
        return _location_score(signal_text, signal_tokens, requires_exact_anchor, haystack, prepared.token_set)

    scored: list[dict[str, Any]] = []
    for raw_candidate, haystacks in prepared.matching_rows(signals):
        candidate = dict(raw_candidate)
        dutch_total, dutch_evidence = _score_candidate(direct_signals, haystacks, _DUTCH_HIERARCHY_WEIGHTS, score_location)
        if dutch_total >= 0.85:
            candidate["_tier"], candidate["_basis"], candidate["_score"], candidate["_evidence"] = 0, "dutch_gpc_translation", dutch_total, dutch_evidence
        else:
            # Fallback cannot outrank a Dutch match for this Brick.
            fallback_total, fallback_evidence = _score_candidate(signals, haystacks, _ENGLISH_HIERARCHY_WEIGHTS, score_location)
            if not fallback_total >= 0.85:
                continue
            candidate["_tier"], candidate["_basis"], candidate["_score"], candidate["_evidence"] = 1, "semantic_or_english_fallback", fallback_total, fallback_evidence
        scored.append(candidate)
    if not scored:
        return []
    scored.sort(key=lambda row: (int(row["_tier"]), -float(row["_score"]), str(row.get("brick_code") or "")))
    selected = scored[:max(1, min(int(limit), 5))]
    top_by_tier: dict[int, float] = {}
    for row in selected:
        tier = int(row["_tier"])
        top_by_tier[tier] = max(top_by_tier.get(tier, 0.01), float(row["_score"]))
    result: list[dict[str, Any]] = []
    for candidate in selected:
        tier = int(candidate.pop("_tier"))
        basis = str(candidate.pop("_basis"))
        raw_score = float(candidate.pop("_score"))
        evidence = list(candidate.pop("_evidence"))
        relative = max(0.0, min(1.0, raw_score / max(top_by_tier.get(tier, 0.01), 0.01)))
        absolute = min(0.91, 0.34 + min(0.57, raw_score * 0.032))
        confidence = round(max(0.30, min(0.94, absolute * (0.70 + (0.30 * relative)))), 3)
        matched_terms: list[str] = []
        matched_levels: list[str] = []
        semantic_terms: list[str] = []
        external_taxonomy_terms: list[str] = []
        for _, term, field, source in evidence:
            term = " ".join(str(term or "").split())
            if term and term not in matched_terms:
                matched_terms.append(term)
            if source in _SEMANTIC_GPC_SIGNAL_SOURCES and term and term not in semantic_terms:
                semantic_terms.append(term)
            if source in _EXTERNAL_TAXONOMY_SIGNAL_SOURCES and term and term not in external_taxonomy_terms:
                external_taxonomy_terms.append(term)
            level = field.replace("_description_nl", "").replace("_description_en", "").replace("_description", "")
            if level and level not in matched_levels:
                matched_levels.append(level)
        reason_terms = ", ".join(matched_terms[:3])
        reason_levels = ", ".join(matched_levels[:2])
        if basis == "dutch_gpc_translation":
            reason = "Nederlandse GPC-overeenkomst" + (f": {reason_terms}" if reason_terms else "") + (f" ({reason_levels})" if reason_levels else "")
        elif external_taxonomy_terms:
            reason = "OFF-categorieovereenkomst: " + ", ".join(external_taxonomy_terms[:2])
        elif semantic_terms:
            reason = "Semantische GPC-overeenkomst via producttype: " + ", ".join(semantic_terms[:2])
        elif reason_terms:
            reason = f"Overeenkomst met productgegevens: {reason_terms}" + (f" ({reason_levels})" if reason_levels else "")
        else:
            reason = "Overeenkomst met officiële Engelse GPC-hiërarchie"
        candidate.update({
            "suggestion_source": "gpc_candidate_engine",
            "suggestion_match_basis": basis,
            "suggestion_reason": reason,
            "confidence": confidence,
            "confidence_label": _confidence_label(confidence),
            "match_strength_percent": int(round(confidence * 100)),
            "matched_terms": matched_terms[:4],
            "intent_key": str(signal_bundle.get("intent_key") or ""),
        })
        result.append(candidate)
    return result

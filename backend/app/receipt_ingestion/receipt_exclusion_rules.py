"""Exact source-level exclusion rules for zero-value non-stock promotions.

Runtime callers supply a snapshot of the central register. The bundled
legacy vocabulary is a seed for standalone normalization, not a live fallback.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re

from app.receipt_ingestion.spaarzegels_terms import load_spaarzegels_terms


def normalize_exclusion_label(value: str) -> str:
    return " ".join(str(value or "").lower().split())


def normalize_exclusion_code(value) -> str:
    code = str(value if value is not None else "").strip()
    return "0" if re.fullmatch(r"0+", code) else code


@dataclass(frozen=True)
class ReceiptExclusionRule:
    provider: str
    label: str
    article_code: str
    amount: Decimal = Decimal("0")
    valid_from: date | None = None
    valid_until: date | None = None
    active: bool = True

    def applies_on(self, purchase_date: date | None) -> bool:
        if not self.active:
            return False
        if purchase_date is None:
            return self.valid_from is None and self.valid_until is None
        return ((self.valid_from is None or purchase_date >= self.valid_from)
                and (self.valid_until is None or purchase_date <= self.valid_until))


def seed_receipt_exclusions() -> tuple[ReceiptExclusionRule, ...]:
    return tuple(ReceiptExclusionRule("ah", label, "0")
                 for label in load_spaarzegels_terms()["ah_zero_value_campaign_labels"])


def matches_receipt_exclusion(rules, *, provider, label, article_code, amount,
                              barcode, purchase_date) -> bool:
    if amount != Decimal("0") or barcode not in (None, ""):
        return False
    label = normalize_exclusion_label(label)
    code = normalize_exclusion_code(article_code)
    if not label or not code:
        return False
    return any(rule.provider == provider and rule.label == label and rule.article_code == code
               and rule.amount == amount and rule.applies_on(purchase_date) for rule in rules)

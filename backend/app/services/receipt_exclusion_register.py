"""Central persistent exclusion decisions, with append-only audit history."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import text

from app.receipt_ingestion.receipt_exclusion_rules import (
    ReceiptExclusionRule, normalize_exclusion_code, normalize_exclusion_label,
)


class ExclusionConflict(ValueError):
    pass


class ExclusionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["ah", "jumbo", "lidl", "picnic"]
    label: str = Field(min_length=1, max_length=240)
    article_code: str = Field(min_length=1, max_length=80)
    amount: Decimal = Decimal("0")
    reason: str = Field(min_length=1, max_length=500)
    valid_from: date | None = None
    valid_until: date | None = None
    active: StrictBool = True
    expected_version: int = Field(default=0, ge=0, strict=True)

    @field_validator("label")
    @classmethod
    def clean_label(cls, value):
        value = normalize_exclusion_label(value)
        if not value:
            raise ValueError("Exacte bonnaam is verplicht.")
        return value

    @field_validator("article_code")
    @classmethod
    def clean_code(cls, value):
        value = normalize_exclusion_code(value)
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", value):
            raise ValueError("Exact winkelartikelnummer is verplicht.")
        return value

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value):
        if not value.strip():
            raise ValueError("Reden is verplicht.")
        return value.strip()

    @model_validator(mode="after")
    def validate_conditions(self):
        if self.amount != Decimal("0"):
            raise ValueError("Alleen exact 0,00 is ondersteund; betaalde regels blijven ongewijzigd.")
        if self.valid_from and self.valid_until and self.valid_from > self.valid_until:
            raise ValueError("Einddatum ligt vóór begindatum.")
        return self


def current_exclusion_rows(conn):
    return [dict(row) for row in conn.execute(text("""
        SELECT r.* FROM receipt_exclusion_rule_versions r
        WHERE r.version = (SELECT MAX(h.version) FROM receipt_exclusion_rule_versions h
                           WHERE h.rule_id=r.rule_id)
        ORDER BY r.provider, r.label, r.article_code, r.rule_id
    """)).mappings().all()]


def read_receipt_exclusions(conn) -> tuple[ReceiptExclusionRule, ...]:
    def as_date(value):
        return date.fromisoformat(value) if isinstance(value, str) else value
    return tuple(ReceiptExclusionRule(
        provider=row["provider"], label=row["label"], article_code=row["article_code"],
        amount=Decimal(str(row["amount"])), active=bool(row["active"]),
        valid_from=as_date(row["valid_from"]), valid_until=as_date(row["valid_until"]),
    ) for row in current_exclusion_rows(conn) if row["active"])


def exclusion_history(conn, rule_id):
    return [dict(row) for row in conn.execute(text("""
        SELECT * FROM receipt_exclusion_rule_versions WHERE rule_id=:id ORDER BY version DESC
    """), {"id": rule_id}).mappings().all()]


def save_exclusion(conn, decision: ExclusionDecision, *, actor_id: str, rule_id=None):
    if not str(actor_id or "").strip():
        raise ValueError("Verantwoordelijke Superuser ontbreekt.")
    if conn.dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('receipt_exclusion_rule_versions'))"))
    current = current_exclusion_rows(conn)
    previous = next((row for row in current if row["rule_id"] == rule_id), None)
    if rule_id is None:
        if decision.expected_version != 0:
            raise ExclusionConflict("Ongeldige versie voor nieuwe regel.")
        rule_id = str(uuid4())
    elif previous is None or previous["version"] != decision.expected_version:
        raise ExclusionConflict("Regel gewijzigd of verdwenen; laad het register opnieuw.")
    if decision.active and any(
        row["active"] and row["rule_id"] != rule_id
        and (row["provider"], row["label"], row["article_code"])
        == (decision.provider, decision.label, decision.article_code)
        for row in current
    ):
        raise ExclusionConflict("Er is al een actieve regel met deze winkel, bonnaam en artikelcode.")
    params = decision.model_dump(exclude={"expected_version"})
    params["amount"] = 0
    params.update(id=rule_id, version=decision.expected_version + 1, actor=str(actor_id))
    conn.execute(text("""
        INSERT INTO receipt_exclusion_rule_versions
            (rule_id,version,provider,label,article_code,amount,reason,
             valid_from,valid_until,active,changed_by)
        VALUES (:id,:version,:provider,:label,:article_code,:amount,:reason,
                :valid_from,:valid_until,:active,:actor)
    """), params)
    return exclusion_history(conn, rule_id)[0]

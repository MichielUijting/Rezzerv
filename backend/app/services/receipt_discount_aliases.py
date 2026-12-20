"""Household-scoped promotion evidence; never a Catalogus/stock identity."""
from collections import defaultdict
from sqlalchemy import text


def read_discount_aliases(conn, *, household_id, provider, exclude_receipt_id=None):
    if not household_id or str(household_id) == "0" or provider != "ah":
        return {}
    rows = conn.execute(text("""
        SELECT e.kind,e.offer_label,e.article_code,e.article_label,
               e.source_digest,e.external_receipt_id
        FROM receipt_discount_alias_evidence e
        JOIN receipt_tables rt ON rt.id=e.source_receipt_id AND rt.household_id=e.household_id
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=e.household_id
        JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=e.household_id
        WHERE e.household_id=:owner AND e.provider=:provider
          AND (:excluded='' OR e.source_receipt_id<>:excluded)
          AND rs.type='retailer_api' AND rs.source_path=e.provider
          AND rr.sha256_hash=e.source_digest AND rr.duplicate_of_raw_receipt_id IS NULL
          AND rr.deleted_at IS NULL AND rt.deleted_at IS NULL
          AND COALESCE(rt.workflow_state,'active')='active'
          AND NOT COALESCE(rt.totals_overridden,FALSE)
        LIMIT 20001
    """), {"owner": household_id, "provider": provider,
           "excluded": str(exclude_receipt_id or "")}).mappings().all()
    if len(rows) > 20000:
        return {}
    groups = defaultdict(list)
    for row in rows:
        groups[(row["kind"], row["offer_label"])].append(row)
    result = {}
    for key, evidence in groups.items():
        targets = {(row["article_code"], row["article_label"]) for row in evidence}
        # Two separate external receipts and byte digests; any contradiction
        # prevents learned allocation, even if the majority agrees.
        if (len(targets) == 1 and len({row["external_receipt_id"] for row in evidence}) >= 2
                and len({row["source_digest"] for row in evidence}) >= 2):
            result[key] = next(iter(targets))
    return result


def record_discount_evidence(conn, *, household_id, provider, receipt_id, source_digest,
                             external_id, observations):
    if not household_id or str(household_id) == "0" or provider != "ah":
        return
    for kind, offer, code, label in observations:
        # Called only by the verified receipt repair transaction. The INSERT
        # repeats ownership and exact original source binding, not user input.
        conn.execute(text("""
            INSERT INTO receipt_discount_alias_evidence
                (household_id,provider,kind,offer_label,source_receipt_id,source_digest,
                 external_receipt_id,article_code,article_label)
            SELECT rt.household_id,rs.source_path,:kind,:offer,rt.id,rr.sha256_hash,:external,:code,:label
            FROM receipt_tables rt
            JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
            JOIN receipt_sources rs ON rs.id=rr.source_id AND rs.household_id=rt.household_id
            WHERE rt.id=:receipt AND rt.household_id=:owner AND rr.sha256_hash=:digest
              AND rs.type='retailer_api' AND rs.source_path=:provider
              AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
              AND rr.duplicate_of_raw_receipt_id IS NULL
              AND COALESCE(rt.workflow_state,'active')='active'
            ON CONFLICT (household_id,provider,kind,offer_label,source_receipt_id) DO NOTHING
        """), {"owner": household_id, "provider": provider, "receipt": receipt_id,
               "digest": source_digest, "external": external_id, "kind": kind,
               "offer": offer, "code": code, "label": label})

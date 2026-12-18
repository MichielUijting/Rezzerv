"""Isolated PostgreSQL proof for metadata-only Jumbo receipt status reassessment."""
from copy import copy
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import os
from uuid import uuid4

import pytest

from app.integrations.retailer_receipts import RetailerReceiptEnvelope, RETAILER_RECEIPT_MIME, normalize_retailer_receipt
from app.integrations.receipt_scanners.normalizer import canonical_to_receipt_parse_result
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.services.retailer_import_quality import build_import_quality
from app.maintenance.repair_jumbo_financial_status import apply_plan, configured_receipt_storage_root, plan


def _id():
    return str(uuid4())


def _seed(conn, root, owner, *, provider="jumbo", unknown=False, current=False, tamper=False):
    from sqlalchemy import text
    rid, raw_id, source_id = _id(), _id(), _id()
    day = date.today() if current else date.today() - timedelta(days=10)
    envelope = RetailerReceiptEnvelope(provider="jumbo", external_receipt_id=rid, receipt={
        "transactionId": rid, "purchaseDateTime": f"{day}T12:30:00",
        "grandTotal": 3.75, "discountTotal": 0 if unknown else 1.25, "depositTotal": 0,
        "items": [
            {"description":"TEST PRODUCT","quantity":1,"unitPrice":5,"lineTotal":5,"lineType":"product"},
            {"description":"TEST KREDIET","quantity":1,"unitPrice":-1.25,"lineTotal":-1.25,
             "lineType":"unknown" if unknown else "discount"},
        ],
    })
    raw = envelope.stable_json_bytes()
    h = sha256(raw).hexdigest()
    parsed = canonical_to_receipt_parse_result(normalize_retailer_receipt(
        envelope, scan_id="synthetic-pg", document_sha256=h, exclusion_rules=()))
    old = copy(parsed)
    old.parser_diagnostics = {k:v for k,v in parsed.parser_diagnostics.items()
                              if k not in {"jumbo_signed_amounts_source","jumbo_financial_review"}}
    original = build_import_quality(old, "jumbo")
    assert original["parser_status"] == "review_needed"
    path = root / (raw_id + ".json")
    path.write_bytes(raw + (b" " if tamper else b""))
    existing = conn.execute(text("""
        SELECT id FROM receipt_sources WHERE household_id=:owner
        AND type='retailer_api' AND source_path=:provider
    """), {"owner":owner,"provider":provider}).scalar_one_or_none()
    if existing is None:
        conn.execute(text("""INSERT INTO receipt_sources
            (id,household_id,type,source_path,label,is_active)
            VALUES (:id,:owner,'retailer_api',:provider,:label,TRUE)
        """), {"id":source_id,"owner":owner,"provider":provider,"label":provider})
    else:
        source_id = str(existing)
    conn.execute(text("""INSERT INTO raw_receipts
        (id,household_id,source_id,original_filename,mime_type,storage_path,sha256_hash,raw_status)
        VALUES (:id,:owner,:source,:name,:mime,:path,:hash,'imported')
    """), {"id":raw_id,"owner":owner,"source":source_id,"name":path.name,
           "mime":RETAILER_RECEIPT_MIME,"path":str(path),"hash":h})
    conn.execute(text("""INSERT INTO receipt_tables
        (id,raw_receipt_id,household_id,store_name,purchase_at,purchase_at_source,
         total_amount,discount_total,currency,parse_status,line_count,logical_receipt_key,
         workflow_state,retailer_import_quality_json)
        VALUES (:id,:raw,:owner,'Jumbo',:purchased,'detected',:total,:discount,'EUR',
                'review_needed',:count,:key,'active',:quality)
    """), {"id":rid,"raw":raw_id,"owner":owner,"purchased":datetime.combine(day,datetime.min.time()),
           "total":parsed.total_amount,"discount":parsed.discount_total,"count":len(parsed.lines),
           "key":_id(),"quality":json.dumps(original)})
    for index,line in enumerate(parsed.lines):
        role=derive_receipt_line_semantics(line)
        conn.execute(text("""INSERT INTO receipt_table_lines
            (id,receipt_table_id,line_index,logical_line_key,raw_label,normalized_label,
             quantity,unit,unit_price,line_total,discount_amount,article_match_status,is_validated,
             line_role,inventory_eligible)
            VALUES (:id,:rid,:idx,:key,:raw_label,:label,:qty,:unit,:unit_price,:total,:discount,
                   'unmatched',FALSE,:role,:eligible)
        """), {"id":_id(),"rid":rid,"idx":index,"key":_id(),"raw_label":line["raw_label"],
               "label":line["normalized_label"],"qty":line["quantity"],"unit":line["unit"],
               "unit_price":line["unit_price"],"total":line["line_total"],"discount":line["discount_amount"],
               "role":role["line_role"],"eligible":int(role["inventory_eligible"])})
    return rid


def test_repair_uses_regular_receipt_volume_not_retailer_volume(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.delenv("RECEIPT_STORAGE_ROOT", raising=False)
    monkeypatch.setenv("RETAILER_RECEIPT_STORAGE_ROOT", str(tmp_path / "retailer-receipts" / "raw"))
    assert configured_receipt_storage_root() == Path("/app/data/receipts/raw")
    regular = tmp_path / "receipts" / "raw"
    monkeypatch.setenv("RECEIPT_STORAGE_ROOT", str(regular))
    assert configured_receipt_storage_root() == regular


@pytest.mark.skipif(os.getenv("INHUIS_JUMBO_STATUS_REPAIR_PG_CI") != "1",
                    reason="explicit isolated migrated PostgreSQL CI only")
def test_historical_jumbo_status_repair_only_updates_proven_parser_status(tmp_path, monkeypatch):
    from sqlalchemy import text
    from app.db import engine
    from app.services.receipt_historical_import_policy import activate_cutover_for_new_onboarding
    assert engine.dialect.name == "postgresql"
    regular = tmp_path / "receipts" / "raw"
    retailer = tmp_path / "retailer-receipts" / "raw"
    regular.mkdir(parents=True)
    retailer.mkdir(parents=True)
    monkeypatch.setenv("RECEIPT_STORAGE_ROOT", str(regular))
    monkeypatch.setenv("RETAILER_RECEIPT_STORAGE_ROOT", str(retailer))
    root = configured_receipt_storage_root()
    with engine.connect() as conn:
        transaction=conn.begin()
        try:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            home, foreign = _id(), _id()
            for owner in (home,foreign):
                conn.execute(text("INSERT INTO household_registry (id,naam) VALUES (:id,'Jumbo status CI')"),{"id":owner})
                assert activate_cutover_for_new_onboarding(conn, household_id=owner)
            good = [_seed(conn,root,home) for _ in range(3)]
            untouched = [
                _seed(conn,root,home,unknown=True),
                _seed(conn,root,home,tamper=True),
                _seed(conn,root,home,current=True),
                _seed(conn,root,home,provider="ah"),
                _seed(conn,root,home,provider="lidl"),
                _seed(conn,root,foreign),
            ]

            def immutable_facts():
                # All functional rows/stock and raw evidence for both seeded
                # households must remain byte-for-byte identical. The status
                # update is not an ingestion, purchase, or approval action.
                result = {}
                for table in ("raw_receipts","receipt_sources","household_articles","inventory",
                              "inventory_events","purchase_import_batches",
                              "household_historical_auto_stock_baselines","household_historical_purchase_cadences"):
                    result[table] = [dict(x) for x in conn.execute(text(
                        f"SELECT * FROM {table} WHERE household_id IN (:home,:foreign) ORDER BY 1"
                    ),{"home":home,"foreign":foreign}).mappings()]
                result["lines"] = [dict(x) for x in conn.execute(text("""
                    SELECT rtl.* FROM receipt_table_lines rtl JOIN receipt_tables rt
                    ON rt.id=rtl.receipt_table_id WHERE rt.household_id IN (:home,:foreign) ORDER BY rtl.id
                """),{"home":home,"foreign":foreign}).mappings()]
                result["source_files"] = {p.name:p.read_bytes() for p in root.iterdir()}
                return result

            def tables():
                return {str(x["id"]):dict(x) for x in conn.execute(text("""
                    SELECT * FROM receipt_tables WHERE household_id IN (:home,:foreign)
                """),{"home":home,"foreign":foreign}).mappings()}

            before = immutable_facts()
            headers = tables()
            wrong_root_preview = plan(conn, home, retailer)
            assert wrong_root_preview["proven_count"] == 0
            assert any(case["reason"] == "stored_source_unavailable" for case in wrong_root_preview["candidates"])
            assert immutable_facts() == before and tables() == headers
            preview = plan(conn, home, root)
            assert preview["proven_count"] == 3, preview
            assert {x["receipt_id"] for x in preview["candidates"] if x["status"]=="proven"}==set(good)
            assert immutable_facts() == before and tables() == headers
            with pytest.raises(ValueError,match="Herstelbewijs gewijzigd"):
                apply_plan(conn,home,root,"0"*64)
            assert immutable_facts() == before and tables() == headers
            repaired=apply_plan(conn,home,root,preview["preview_sha256"])
            assert repaired["repaired_count"]==3
            assert repaired["remaining_review"]["proven_count"]==0
            assert immutable_facts()==before
            after=tables()
            for rid in good:
                assert after[rid]["parse_status"]=="approved"
                assert after[rid]["approved_at"] is None
                assert {k:v for k,v in after[rid].items() if k not in {"parse_status","updated_at"}}=={
                    k:v for k,v in headers[rid].items() if k not in {"parse_status","updated_at"}}
            for rid in untouched:
                assert after[rid]==headers[rid]
            repeat=plan(conn,home,root)
            assert apply_plan(conn,home,root,repeat["preview_sha256"])["repaired_count"]==0
            assert immutable_facts()==before and tables()==after
        finally:
            transaction.rollback()
    engine.dispose()

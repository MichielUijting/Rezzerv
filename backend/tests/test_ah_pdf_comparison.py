from types import SimpleNamespace
from app.maintenance.ah_pdf_comparison import compare_parsed_pdf


def line(name="Melk", amount=2, **kw):
    return {"line_type": "product", "raw_label": name, "quantity": 1,
            "unit": "stuk", "unit_price": amount, "line_total": amount, **kw}


def parsed(lines, total=2, discount=None):
    return SimpleNamespace(is_receipt=True, lines=lines, store_name="Albert Heijn",
                           total_amount=total, discount_total=discount, parse_status="parsed")


def test_exact_observations_are_conditional_not_full_proof():
    report = compare_parsed_pdf(parsed([line()]), [line()], stored_total=2, stored_discount=None)
    assert report["status"] == "conditional_match"
    assert report["differences"] == {}
    assert "parser_comparison_not_full_source_proof" in report["reasons"]


def test_repeated_lines_are_not_collapsed_and_financial_is_separate():
    deposit = line("Statiegeld", .25, line_type="deposit")
    report = compare_parsed_pdf(parsed([line(), line(), deposit], total=4.25),
                                [line()], stored_total=2, stored_discount=None)
    assert report["status"] == "review_difference"
    assert report["differences"]["products"]["pdf_only"][0]["occurrences"] == 1
    assert report["differences"]["financial_or_loyalty"]["pdf_only"][0]["facts"][0] == "financial"
    assert report["differences"]["total"] == {"pdf": "4.25", "stored": "2"}


def test_discounts_are_compared_across_header_and_line_representation():
    report = compare_parsed_pdf(parsed([line(discount_amount=-1)], total=1),
                                [line()], stored_total=1, stored_discount=-1)
    assert "discount" not in report["differences"]


def test_untyped_lines_and_return_payment_not_claimed_verified():
    report = compare_parsed_pdf(parsed([line(line_type="unknown")]), [line()],
                                stored_total=2, stored_discount=None, api_payload={"returnPayment": {"amount": 2}})
    assert "untyped_or_incomplete_line" in report["reasons"]
    assert "settlement_components_not_independently_verified" in report["reasons"]


def test_other_store_never_compared():
    value = parsed([line()])
    value.store_name = "Jumbo"
    assert compare_parsed_pdf(value, [line()], stored_total=2, stored_discount=None)["status"] == "not_comparable"


def test_legacy_product_candidate_type_uses_existing_adapter_contract():
    report = compare_parsed_pdf(parsed([line(line_type="")]), [line()], stored_total=2, stored_discount=None)
    assert report["status"] == "conditional_match"


def test_incomplete_matching_values_are_not_comparable():
    incomplete = line(unit_price=None)
    report = compare_parsed_pdf(parsed([incomplete]), [incomplete], stored_total=2, stored_discount=None)
    assert report["status"] == "not_comparable"
    assert "untyped_or_incomplete_line" in report["reasons"]


def test_audit_checks_source_hash_and_counts_missing_and_different_pdfs(tmp_path):
    import hashlib
    import json
    from app.maintenance.ah_pdf_comparison import audit

    rows = []
    for key in ("missing", "different", "corrupt", "same"):
        path = tmp_path / (key + ".json")
        raw = json.dumps({"provider": "ah", "receipt": {"products": []}}).encode()
        path.write_bytes(raw if key != "corrupt" else raw + b" ")
        if key in {"different", "same"}:
            (tmp_path / (key + ".json.source-preview.pdf")).write_bytes(b"%PDF-1.4\n%%EOF\n")
        rows.append({"id": key, "purchase_at": "2026-12-01",
                     "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest(),
                     "total_amount": 3 if key == "different" else 2,
                     "discount_total": None, "approved_at": "2026-12-01"})

    class Result:
        def __init__(self, value):
            self.value = value
        def mappings(self):
            return self
        def all(self):
            return self.value

    class Conn:
        def execute(self, query, params):
            sql = str(query).strip()
            assert sql.startswith("SELECT")
            assert params["owner"] == "house-a"
            if "FROM receipt_tables rt" in sql:
                return Result(rows)
            assert "FROM receipt_table_lines rtl" in sql
            return Result([line(line_role="product", inventory_eligible=True, is_validated=True)])

    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    report = audit(Conn(), household_id="house-a", roots=(tmp_path,),
                   parse_pdf=lambda data: parsed([line()]))
    assert report["receipt_count"] == 4
    assert report["pdf_integrity_counts"] == {"missing": 1, "present_without_source_digest": 2, "source_unverified": 1}
    assert report["counts"] == {"pdf_missing": 1, "review_difference": 1,
                                 "not_comparable": 1, "conditional_match": 1}
    exceptions = {item["receipt_id"]: item for item in report["exceptions"]}
    assert exceptions["different"]["has_protected_edits"] is True
    assert exceptions["corrupt"]["reasons"] == ["source_hash_mismatch"]
    assert "same" not in exceptions
    assert report["writes_inventory"] is False
    assert report["writes_receipts"] is False
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_review_replay_is_aggregate_only_and_independent_of_pdf(tmp_path):
    import hashlib
    import json
    from app.maintenance.ah_pdf_comparison import audit

    rows = []
    for index, total in enumerate((2, 9)):
        raw = json.dumps({"schema_version": 1, "provider": "ah",
            "external_receipt_id": "private-" + str(index),
            "receipt": {"dateTime": "2026-01-01T10:00:00", "totalAmount": total,
                        "products": [{"name": "Private article", "quantity": 1, "lineTotal": 2}]}}).encode()
        # Use the actual envelope default schema instead of assuming its version.
        from app.integrations.retailer_receipts import RetailerReceiptEnvelope
        payload = json.loads(raw)
        del payload["schema_version"]
        raw = RetailerReceiptEnvelope.model_validate(payload).model_dump_json().encode()
        path = tmp_path / (str(index) + ".json")
        path.write_bytes(raw)
        rows.append({"id": "private-" + str(index), "parse_status": "review_needed",
                     "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest()})

    class Result:
        def mappings(self):
            return self
        def all(self):
            return rows

    class Conn:
        def execute(self, query, params):
            assert str(query).strip().startswith("SELECT")
            assert params["review_only"] is True
            return Result()

    report = audit(Conn(), household_id="house-a", roots=(tmp_path,),
                   parse_pdf=lambda _: (_ for _ in ()).throw(AssertionError("no PDF")),
                   review_only=True)
    assert report["receipt_count"] == 2
    assert report["current_parser_statuses"] == {"approved": 1, "review_needed": 1}
    assert report["current_parser_reasons"] == {"AH_TOTAL_RECONCILIATION_REQUIRED": 1}
    assert report["pdf_comparison_counts"] == {"pdf_missing": 2}
    assert "private" not in repr(report).lower()
    assert report["writes_receipts"] is False
    assert report["writes_inventory"] is False

def test_pdf_comparison_does_not_parse_a_changed_anchored_document(tmp_path):
    import hashlib
    import json
    from app.maintenance.ah_pdf_comparison import audit

    original = b"%PDF-1.4\nsynthetic\n%%EOF\n"
    rows = []
    for key in ("same", "changed"):
        path = tmp_path / (key + ".json")
        raw = json.dumps({"provider": "ah", "receipt": {
            "_ah_pdf_sha256": hashlib.sha256(original).hexdigest()}}).encode()
        path.write_bytes(raw)
        Path = type(path)
        Path(str(path) + ".source-preview.pdf").write_bytes(
            original if key == "same" else b"%PDF-1.4\nchanged\n%%EOF\n")
        rows.append({"id": key, "purchase_at": "2026-01-01",
            "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest(),
            "total_amount": 2, "discount_total": None, "approved_at": None})
    class Result:
        def __init__(self, value):
            self.value = value
        def mappings(self):
            return self
        def all(self):
            return self.value
    class Conn:
        def execute(self, query, params):
            assert str(query).strip().startswith("SELECT")
            return Result(rows if "FROM receipt_tables rt" in str(query)
                          else [line(line_role="product", inventory_eligible=True)])
    calls = []
    def parse_pdf(data):
        calls.append(data)
        return parsed([line()])
    report = audit(Conn(), household_id="synthetic-house", roots=(tmp_path,), parse_pdf=parse_pdf)
    assert calls == [original]
    assert report["pdf_integrity_counts"] == {"verified_sha256": 1, "integrity_conflict": 1}
    assert report["counts"] == {"conditional_match": 1, "not_comparable": 1}
    assert report["exceptions"][0]["reasons"] == ["pdf_integrity_conflict"]


def test_structured_source_line_discount_comparison_does_not_change_pdf_contract():
    from app.maintenance.ah_pdf_comparison import _line_facts
    left = [line(discount_amount=-1)]
    right = [line(discount_amount=-2)]
    assert _line_facts(left) == _line_facts(right)
    assert _line_facts(left, include_line_discount=True) != _line_facts(right, include_line_discount=True)
    assert _line_facts([line(discount_amount="unknown")], include_line_discount=True)[2]


def test_financial_only_action_requires_same_verified_pdf_scope_without_relabeling_parser(tmp_path, monkeypatch):
    import hashlib
    import json
    from app.maintenance import ah_pdf_comparison as audit_module

    pdf = b"%PDF-1.4\nsynthetic\n%%EOF\n"
    rows = []
    for key in ("verified", "changed", "not-proven"):
        path = tmp_path / (key + ".json")
        raw = json.dumps({"provider": "ah", "receipt": {
            "_ah_pdf_sha256": hashlib.sha256(pdf).hexdigest()}}).encode()
        path.write_bytes(raw)
        type(path)(str(path) + ".source-preview.pdf").write_bytes(
            pdf if key != "changed" else pdf + b"changed")
        rows.append({"id": key, "purchase_at": "2026-01-01",
                     "parse_status": "review_needed", "total_amount": 2,
                     "discount_total": None, "approved_at": None,
                     "storage_path": str(path), "sha256_hash": hashlib.sha256(raw).hexdigest()})

    class Result:
        def __init__(self, value):
            self.value = value
        def mappings(self):
            return self
        def all(self):
            return self.value

    class Conn:
        def execute(self, query, params):
            assert str(query).strip().startswith("SELECT")
            assert params["owner"] == "synthetic-house"
            return Result(rows if "FROM receipt_tables rt" in str(query)
                          else [line(line_role="product", inventory_eligible=True)])

    monkeypatch.setattr(audit_module, "classify_current_ah_source",
                        lambda _: ("review_needed", ["AH_PDF_FALLBACK_REVIEW_REQUIRED"]))
    report = audit_module.audit(
        Conn(), household_id="synthetic-house", roots=(tmp_path,),
        parse_pdf=lambda _: parsed([line()]), review_only=True,
        verified_financial_only_receipts={"verified", "changed", "out-of-scope"},
    )
    assert report["current_parser_statuses"] == {"review_needed": 3}
    assert report["review_action_counts"] == {
        "retained_review_requires_assessment": 2,
        "verified_financial_only_no_physical_action": 1,
    }
    assert report["financial_only_proof_not_observed_in_pdf_scope"] == 2
    assert report["pdf_comparison_counts"] == {"conditional_match": 2, "not_comparable": 1}
    assert report["writes_receipts"] is False
    assert report["writes_inventory"] is False

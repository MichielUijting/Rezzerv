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

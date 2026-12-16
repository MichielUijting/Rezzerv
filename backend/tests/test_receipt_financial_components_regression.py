from decimal import Decimal

from app.receipt_ingestion.line_classifier import (
    classify_receipt_text_line,
    receipt_financial_candidate_line_type,
)
from app.receipt_ingestion.product_candidate_gateway import append_product_candidate
from app.receipt_ingestion.receipt_line_semantics import derive_receipt_line_semantics
from app.receipt_ingestion.service_parts.receipt_result_helpers import (
    ReceiptParseResult,
    determine_final_parse_status,
)
from app.services.receipt_service import _extract_receipt_lines
from app.services.receipt_ssot_status import apply_po_norm_status


def _parse_decimal(value):
    if value in (None, ''):
        return None
    return Decimal(str(value).replace(',', '.'))


def _amount_to_float(value):
    return None if value is None else float(value)


def _append_financial(label: str, amount: str):
    extracted = []
    index = append_product_candidate(
        extracted,
        label=label,
        qty_raw=None,
        amount1_raw=amount,
        amount2_raw=None,
        source_index=0,
        raw_line=f'{label} {amount}',
        normalized_line=f'{label} {amount}',
        filename='opaque.jpeg',
        store_name='opaque',
        function_name='_extract_receipt_lines',
        append_branch='append_line',
        parser_path='_extract_receipt_lines.append_line',
        caller_line_hint='financial regression contract',
        clean_label=lambda value: str(value or '').strip(),
        parse_quantity=lambda value: _parse_decimal(value),
        parse_decimal=_parse_decimal,
        amount_to_float=_amount_to_float,
        classify_line=lambda value: classify_receipt_text_line(value),
        is_invalid_label=lambda value: True,
        confidence_score=0.95,
    )
    assert index == 0
    assert len(extracted) == 1
    return extracted[0]


def _result(total: str, lines: list[dict]) -> ReceiptParseResult:
    return ReceiptParseResult(
        is_receipt=True,
        parse_status='review_needed',
        confidence_score=0.95,
        store_name='opaque',
        purchase_at='2026-01-01T12:00:00',
        total_amount=Decimal(total),
        discount_total=None,
        currency='EUR',
        lines=lines,
        parser_diagnostics=None,
    )


def _line_sum(lines: list[dict]) -> Decimal:
    return sum(
        (Decimal(str(line.get('line_total') or 0)) for line in lines),
        Decimal('0.00'),
    ).quantize(Decimal('0.01'))


def _ssot_payload(total: str, lines: list[dict]) -> dict:
    return {
        'store_name': 'opaque',
        'total_amount': Decimal(total),
        'line_count': sum(1 for line in lines if line.get('line_type') == 'product'),
        'lines': lines,
    }


def test_pr244_regression_boundary_keeps_priced_financial_components_parseable():
    assert classify_receipt_text_line('Statiegeld 0,25') == 'product_candidate'
    assert classify_receipt_text_line('Emballage 0,50') == 'product_candidate'
    assert classify_receipt_text_line('Verzendkosten 4,95') == 'product_candidate'
    assert classify_receipt_text_line('In prijs verlaagd -0,20') == 'product_candidate'

    # Headers/footers remain excluded: only priced financial components are promoted.
    assert classify_receipt_text_line('Statiegeld') == 'footer_payment_tax'
    assert classify_receipt_text_line('Totaal 12,24') == 'footer_payment_tax'
    assert classify_receipt_text_line('VISA 12,24') == 'footer_payment_tax'


def test_financial_candidate_subtypes_are_canonical_and_non_inventory():
    cases = (
        ('Statiegeld', '0,25', 'deposit'),
        ('Emballage retour', '-0,50', 'deposit'),
        ('Verzendkosten', '4,95', 'shipping'),
        ('In prijs verlaagd', '-0,20', 'discount'),
    )
    for label, amount, expected_type in cases:
        assert receipt_financial_candidate_line_type(label, has_amount=True) == expected_type
        line = _append_financial(label, amount)
        assert line['line_type'] == expected_type
        semantics = derive_receipt_line_semantics(line)
        assert semantics == {'line_role': 'financial', 'inventory_eligible': False}


def test_ah_statiegeld_reconciliation_returns_to_approved_and_controlled():
    lines = [
        {'line_type': 'product', 'raw_label': 'P1', 'line_total': 3.05},
        {'line_type': 'product', 'raw_label': 'P2', 'line_total': 1.29},
        {'line_type': 'product', 'raw_label': 'P3', 'line_total': 7.65},
        _append_financial('Statiegeld', '0,25'),
    ]
    assert determine_final_parse_status(_result('12.24', lines)) == 'approved'
    status = apply_po_norm_status(_ssot_payload('12.24', lines))
    assert status['po_norm_status_label'] == 'Gecontroleerd'
    assert status['po_norm_failed_criteria'] == []


def test_lidl_deposits_and_price_reductions_reconcile_and_control_exactly():
    # Observed regression: physical product rows totalled 67.83 while the receipt
    # total was 69.33. Two deposits (+1.80) and two price reductions (-0.30)
    # are financial, non-inventory components and close the receipt exactly.
    lines = [
        {'line_type': 'product', 'raw_label': 'physical product aggregate', 'line_total': 67.83},
        _append_financial('Ger. statiegeld', '0,60'),
        _append_financial('Blik 8-pack statiegeld', '1,20'),
        _append_financial('In prijs verlaagd', '-0,20'),
        _append_financial('In prijs verlaagd', '-0,10'),
    ]
    assert determine_final_parse_status(_result('69.33', lines)) == 'approved'
    status = apply_po_norm_status(_ssot_payload('69.33', lines))
    assert status['po_norm_status_label'] == 'Gecontroleerd'
    assert status['po_norm_failed_criteria'] == []


def test_actual_receipt_line_extractor_keeps_ah_deposit_in_financial_sum():
    lines = _extract_receipt_lines(
        [
            'PRODUCT ALPHA 3,05',
            '+STATIEGELD 0,25',
            'PRODUCT BETA 1,29',
            'PRODUCT GAMMA 7,65',
            'Totaal 12,24',
            'VISA 12,24',
        ],
        store_name='Albert Heijn',
        filename='synthetic-ah.jpeg',
    )

    assert _line_sum(lines) == Decimal('12.24')
    deposits = [line for line in lines if line.get('line_type') == 'deposit']
    assert len(deposits) == 1
    assert Decimal(str(deposits[0]['line_total'])) == Decimal('0.25')
    assert derive_receipt_line_semantics(deposits[0]) == {
        'line_role': 'financial',
        'inventory_eligible': False,
    }
    status = apply_po_norm_status(_ssot_payload('12.24', lines))
    assert status['po_norm_status_label'] == 'Gecontroleerd'


def test_actual_receipt_line_extractor_keeps_lidl_deposits_and_price_reductions():
    lines = _extract_receipt_lines(
        [
            'PRODUCT AGGREGATE 67,83',
            '6pak Ger. statiegeld 0,60 A',
            'Blik 8-pack statiegeld 1,20 A',
            'In prijs verlaagd -0,20 B',
            'In prijs verlaagd -0,10 B',
            'Totaal 69,33',
            'Bankpas 69,33',
        ],
        store_name='Lidl',
        filename='synthetic-lidl.jpeg',
    )

    assert _line_sum(lines) == Decimal('69.33')
    assert [line.get('line_type') for line in lines].count('deposit') == 2
    discounts = [line for line in lines if line.get('line_type') == 'discount']
    assert sum(
        (Decimal(str(line['line_total'])) for line in discounts),
        Decimal('0.00'),
    ) == Decimal('-0.30')
    assert all(
        derive_receipt_line_semantics(line)['inventory_eligible'] is False
        for line in lines
        if line.get('line_type') in {'deposit', 'discount'}
    )
    status = apply_po_norm_status(_ssot_payload('69.33', lines))
    assert status['po_norm_status_label'] == 'Gecontroleerd'


def test_paid_line_projection_only_uses_reconciled_signed_amounts():
    from app.receipt_ingestion.parsing.financial_helpers import receipt_paid_line_amounts
    rows = [
        {"id":"p1","line_role":"product","inventory_eligible":1,
         "line_total":"3.35","discount_amount":"-0.75"},
        {"id":"p2","line_role":"product","inventory_eligible":1,
         "line_total":"2.81","discount_amount":"-0.73"},
        {"id":"stamp","line_role":"loyalty","inventory_eligible":0,
         "line_total":"0.80","discount_amount":None},
    ]
    assert receipt_paid_line_amounts(rows,total_amount="5.48",receipt_discount=0) == {
        "p1":Decimal("2.60"),"p2":Decimal("2.08")}
    assert not receipt_paid_line_amounts(rows,total_amount="5.48",receipt_discount="-1.48")
    # Positive metadata on an already-net Lidl item is not a second discount.
    net = [{"id":"lidl","line_role":"product","inventory_eligible":1,
            "line_total":"2.00","discount_amount":"1.00"}]
    assert not receipt_paid_line_amounts(net,total_amount="2.00",receipt_discount="1.00")


def test_signed_discounts_approval_and_projection_share_exact_reconciliation():
    from app.receipt_ingestion.parsing.financial_helpers import (
        receipt_paid_line_amounts, receipt_signed_totals_match,
    )
    rows = [
        {"id": "a", "line_total": "4.00", "discount_amount": "-0.80",
         "line_role": "product", "inventory_eligible": 1},
        {"id": "b", "line_total": "2.50", "discount_amount": "-0.30",
         "line_role": "product", "inventory_eligible": 1},
        {"id": "c", "line_total": "0.60", "discount_amount": None,
         "line_role": "loyalty", "inventory_eligible": 0},
    ]
    assert receipt_signed_totals_match(rows, total_amount="6.00", receipt_discount="0")
    assert receipt_paid_line_amounts(rows, total_amount="6.00", receipt_discount="0") == {
        "a": Decimal("3.20"), "b": Decimal("2.20"),
    }
    assert not receipt_signed_totals_match(rows, total_amount="6.00", receipt_discount="-1.10")
    assert not receipt_paid_line_amounts(rows, total_amount="6.00", receipt_discount="-1.10")


def test_existing_purchase_price_repair_respects_proven_net_and_source():
    from app.services.canonical_inventory_identity_service import _receipt_repair_price
    from fastapi import HTTPException
    import pytest
    source = {"event_price": Decimal("4.00"), "import_price": Decimal("4.00"),
              "source_reference": "receipt:original", "current_reference": "receipt:wrong"}
    assert _receipt_repair_price(source, gross="4.00", paid="3.20", reconciled=True) == Decimal("3.20")
    with pytest.raises(HTTPException):
        _receipt_repair_price(source, gross="4.00", paid="3.20", reconciled=False)
    source["current_reference"] = "receipt:original"
    assert _receipt_repair_price(source, gross="4.00", paid="3.20", reconciled=False) == Decimal("4.00")
    source["event_price"] = Decimal("3.20")
    assert _receipt_repair_price(source, gross="4.00", paid="3.20", reconciled=True) == Decimal("3.20")
    source["import_price"] = Decimal("9.00")
    with pytest.raises(HTTPException):
        _receipt_repair_price(source, gross="4.00", paid="3.20", reconciled=True)

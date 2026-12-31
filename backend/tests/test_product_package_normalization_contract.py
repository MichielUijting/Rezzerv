from pathlib import Path

from app.receipt_ingestion.package_label_extraction import (
    apply_package_extraction_to_candidate,
    extract_package_from_label,
)
from app.receipt_ingestion.product_name_normalization import normalize_product_name_label


def test_single_package_becomes_one_purchased_unit_with_content():
    label, quantity, unit, metadata = apply_package_extraction_to_candidate('opaque-alpha 500g')
    assert label == 'opaque-alpha'
    assert quantity == 1
    assert unit == 'stuk'
    assert metadata['package_count'] == 1
    assert metadata['package_quantity'] == 500
    assert metadata['package_unit'] == 'g'


def test_purchase_count_is_not_overwritten_by_package_content():
    label, quantity, metadata = normalize_product_name_label('2 x opaque-beta 500g')
    assert label == 'opaque-beta 500g'
    assert quantity == 2
    label, quantity, unit, package = apply_package_extraction_to_candidate(label, quantity=quantity)
    assert label == 'opaque-beta'
    assert quantity == 2
    assert unit is None
    assert package['package_quantity'] == 500
    assert package['package_unit'] == 'g'


def test_trailing_purchase_count_is_removed_with_explicit_transaction_proof():
    label, quantity, metadata = normalize_product_name_label(
        'opaque-gamma Q7 2',
        transaction_text='opaque-gamma Q7 2 x 4,49 8,98',
    )
    assert label == 'opaque-gamma Q7'
    assert quantity == 2
    assert 'trailing_transaction_item_count_removed' in metadata['normalization_rules']


def test_trailing_purchase_count_is_removed_with_financial_proof_when_parser_already_split_multiplier():
    label, quantity, metadata = normalize_product_name_label(
        'opaque-delta Q7 2',
        transaction_text='opaque-delta Q7 2',
        unit_price='4,49',
        line_total='8,98',
    )
    assert label == 'opaque-delta Q7'
    assert quantity == 2
    assert 'trailing_transaction_item_count_removed' in metadata['normalization_rules']


def test_trailing_product_numbers_are_preserved_without_matching_transaction_or_financial_proof():
    cases = (
        ('opaque-epsilon B12', '4,99', '4,99'),
        ('opaque-zeta 16', '4,99', '4,99'),
        ('opaque-eta 2', '4,99', '4,99'),
        ('opaque-theta Q1', '4,99', '4,99'),
    )
    for label, unit_price, line_total in cases:
        normalized, quantity, metadata = normalize_product_name_label(
            label,
            transaction_text=f'{label} 4,99',
            unit_price=unit_price,
            line_total=line_total,
        )
        assert normalized == label
        assert quantity is None
        assert metadata is None


def test_financial_proof_must_match_trailing_count_exactly():
    normalized, quantity, metadata = normalize_product_name_label(
        'opaque-iota 2',
        transaction_text='opaque-iota 2',
        unit_price='4,99',
        line_total='14,97',
    )
    assert normalized == 'opaque-iota 2'
    assert quantity is None
    assert metadata is None


def test_multipack_is_structured_without_leaking_into_name():
    result = extract_package_from_label('opaque-kappa 4 x 1,5 liter')
    assert result['article_label'] == 'opaque-kappa'
    assert result['package_count'] == 4
    assert result['package_quantity'] == 1.5
    assert result['package_unit'] == 'l'


def test_variant_percent_and_technical_specs_are_not_package_content():
    assert extract_package_from_label('opaque-lambda 30%') is None
    assert extract_package_from_label('opaque-mu 48+') is None
    assert extract_package_from_label('opaque-nu 10000 mAh') is None
    assert extract_package_from_label('opaque-xi K150') is None
    assert extract_package_from_label('opaque-omicron 280x28x1,8 cm') is None


def test_kassa_to_unpack_uses_normalized_name_and_persists_package_fields():
    source = Path('backend/app/main.py').read_text(encoding='utf-8')
    assert 'COALESCE(corrected_raw_label, normalized_label, raw_label) AS article_name' in source
    assert "'article_name_raw': article_name" in source
    assert "'package_count': package_count" in source
    assert "'content_value': content_value" in source
    assert "'content_unit': content_unit" in source
    assert "'package_count': 'NUMERIC(12,3)'" in source
    assert 'purchase_line_additions' in source


def test_gateway_supplies_transaction_and_financial_context_to_product_name_normalization():
    source = Path('backend/app/receipt_ingestion/product_candidate_gateway.py').read_text(encoding='utf-8')
    assert 'transaction_text=normalized_line or raw_line' in source
    assert 'unit_price=unit_price' in source
    assert 'line_total=line_total' in source


def test_sales_package_amount_is_separate_from_purchased_count_and_unknown():
    from app.services.package_content_service import confirmed_composition, normalized_total, parse_sale_package
    for count, total in [(1, 330), (6, 1980), (12, 3960)]:
        composition = confirmed_composition(str(count), "330", "ml")
        assert composition.normalized() == ("volume", total)
        label, quantity, unit, package = apply_package_extraction_to_candidate(
            f"opaque-product {count} x 330 ml", quantity=2, unit="stuk")
        assert (label, quantity, unit) == ("opaque-product", 2, "stuk")
        assert package["package_count"] == count
        assert package["package_quantity"] == 330
        assert 2 * composition.total == 2 * total
    assert parse_sale_package("6-pack").total is None
    assert parse_sale_package("330 ml").units_per_pack is None
    assert parse_sale_package("1 fles 330 ml of 6 flessen 330 ml", embedded=True) is None
    assert normalized_total(1, "kg") != normalized_total(1, "l")
    for count, amount, unit in [("1.5", "330", "ml"), ("0", "330", "ml"),
                                ("6", "NaN", "ml"), ("6", "330", "onbekend")]:
        assert confirmed_composition(count, amount, unit) is None

import pytest

from app.services.barcode_identity_service import (
    calculate_gtin_check_digit as catalog_gtin_check_digit,
    validate_barcode,
)
from app.services.receipt_stock_review_service import _checked_gtin_key

from app.services.gtin_validation_service import (
    calculate_gtin_check_digit as canonical_gtin_check_digit,
    expected_gtin_check_digit,
    has_supported_gtin_length,
    is_valid_gtin,
    normalize_gtin_digits,
)


def test_invalid_afwasborstel_off_code_is_rejected_by_checksum():
    assert normalize_gtin_digits("00181781") == "00181781"
    assert has_supported_gtin_length("00181781") is True
    assert expected_gtin_check_digit("0018178") == 5
    assert is_valid_gtin("00181781") is False
    assert is_valid_gtin("00181785") is True


def test_supported_gtin_lengths_use_same_checksum_rule():
    assert is_valid_gtin("8718265184886") is True
    assert is_valid_gtin("8712345678906") is True
    assert is_valid_gtin("12345678901231") is True
    assert is_valid_gtin("12345") is False


def test_one_modulo_10_authority_for_catalogus_articlebeheer_and_receipts():
    for body in ("0018178", "400638133393", "871234567890", "1234567890123"):
        expected = canonical_gtin_check_digit(body)
        code = body + str(expected)
        assert catalog_gtin_check_digit(body) == expected
        assert expected_gtin_check_digit(body) == expected
        assert validate_barcode(code, "gtin")["valid"] is True
        assert is_valid_gtin(code) is True
        assert _checked_gtin_key(code) == (
            code[1:] if len(code) == 14 and code.startswith("0") else code
        )

    for invalid in ("", "abc", "12-34"):
        with pytest.raises(ValueError):
            canonical_gtin_check_digit(invalid)
        with pytest.raises(ValueError):
            catalog_gtin_check_digit(invalid)

    # A shop product code and an invalid source GTIN never acquire a global ID.
    assert _checked_gtin_key("lidl-213") is None
    assert _checked_gtin_key("4006381333930") is None


def test_catalogus_checksum_api_delegates_to_canonical_callable(monkeypatch):
    from app.services import barcode_identity_service
    observed = []
    def canonical_spy(body):
        observed.append(body)
        return 7
    monkeypatch.setattr(barcode_identity_service, "_canonical_gtin_check_digit", canonical_spy)
    assert barcode_identity_service.calculate_gtin_check_digit("1234567") == 7
    assert observed == ["1234567"]

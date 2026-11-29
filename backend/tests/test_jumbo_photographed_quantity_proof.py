"""Prove receipt-count semantics without inventing quantities from OCR.

The public Jumbo photo shows one explicit 2 x 4,99 transaction and six
single-price product lines with *no printed per-line quantity*. The older
text fixture (with synthetic leading 1 tokens) is not OCR proof.
"""
from app.services.receipt_service import _extract_receipt_lines


def _photographed_article_text():
    # Faithful transcription of the article portion of "Jumbo bon.jpeg".
    return [
        "JUMBO supermarkten",
        "OMSCHRIJVING BEDRAG IN EUR",
        "KIPBLOKJE DIJFIL 350",
        "2 X 4,99 9,98",
        "ACTIE KIP -2,48",
        "KASTANJE CHAMPIG VD 2,79",
        "BIO RODE BIET VACUM 1,45",
        "COURGETTE 0,69",
        "JUMBO RISOTTO ARBORI 1,75",
        "VP ASPERGESOEP 6,49",
        "REMIA MOSTERDSAUS 2,15",
        "Totaal 22,82",
        "Totaal korting -2,48",
    ]


def _line_with_label(lines, label):
    hits = [
        line for line in lines
        if label in str(line.get("normalized_label") or "").upper()
        and line.get("line_type") == "product"
    ]
    assert len(hits) == 1, (label, lines)
    return hits[0]


def test_photo_transcription_preserves_explicit_count_and_unresolved_singles():
    parsed = _extract_receipt_lines(
        _photographed_article_text(), store_name="Jumbo", filename="Jumbo bon.jpeg"
    )
    chicken = _line_with_label(parsed, "KIPBLOKJE")
    assert chicken["quantity"] == 2.0
    assert chicken["line_total"] == 9.98
    for name in (
        "KASTANJE CHAMPIG", "BIO RODE BIET", "COURGETTE",
        "JUMBO RISOTTO", "VP ASPERGESOEP", "REMIA MOSTERDSAUS",
    ):
        item = _line_with_label(parsed, name)
        assert item["quantity"] is None, (name, item)
        assert item["line_total"] > 0


def test_explicit_count_is_recognized_without_defaulting_unknown_counts():
    parsed = _extract_receipt_lines(
        ["Jumbo", "1 BIO RODE BIET VACUM 1,45", "COURGETTE 0,69"],
        store_name="Jumbo", filename="receipt.jpeg"
    )
    assert _line_with_label(parsed, "BIO RODE BIET")["quantity"] == 1.0
    assert _line_with_label(parsed, "COURGETTE")["quantity"] is None

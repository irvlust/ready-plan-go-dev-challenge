from rpg_backend.parsers.receipts import _extract_amount_from_text, _extract_date_from_text, _needs_retry, _text_quality_score


def test_extract_amount_prefers_total():
    text = "Item 4.00\nTOTAL: $12.34\n"
    assert _extract_amount_from_text(text) == "12.34"


def test_extract_date_variants():
    assert _extract_date_from_text("Date 2025-03-14") == "2025-03-14"
    assert _extract_date_from_text("Date 14/03/2025") == "14/03/2025"


def test_needs_retry_when_low_quality_or_filename_only():
    assert _needs_retry("bad", "artsupplies", None, None, "artsupplies")
    assert _text_quality_score("TOTAL $10.00\n2025-03-14") >= 3

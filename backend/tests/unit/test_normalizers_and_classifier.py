from decimal import Decimal

from rpg_backend.models.core import Classification, MoneyAmount, MoneyDirection, NormalizedRecord, Provenance, SourceType
from rpg_backend.pipeline.classifier import classify_record, extract_notes_hints
from rpg_backend.pipeline.normalizers import infer_direction, parse_amount, parse_date, to_normalized_record


def test_parse_amount_handles_refund_formats():
    assert parse_amount("$10.00") == Decimal("10.00")
    assert parse_amount("-$10.00") == Decimal("-10.00")
    assert parse_amount("$40.00 CR") == Decimal("-40.00")
    assert parse_amount("–$40.00") == Decimal("-40.00")


def test_parse_date_month_day_uses_default_year():
    parsed = parse_date("Feb 14")
    assert parsed is not None
    assert parsed.isoformat() == "2025-02-14"


def test_to_normalized_record_skips_notes_and_sets_direction():
    raw_note = {
        "record_id": "notes:line:1",
        "source_type": "notes",
        "source_file": "notes.txt",
        "raw_date_text": None,
        "raw_description": "hello",
        "raw_amount_text": None,
        "raw_currency": None,
        "metadata": {},
    }
    assert to_normalized_record(raw_note) is None

    raw_stmt = {
        "record_id": "statement:1",
        "source_type": "card_statement",
        "source_file": "stmt.pdf",
        "raw_date_text": "Feb 14",
        "raw_description": "ADOBE",
        "raw_amount_text": "-$40.00",
        "raw_currency": "CAD",
        "metadata": {},
    }
    norm = to_normalized_record(raw_stmt)
    assert norm is not None
    assert norm.direction == MoneyDirection.REFUND


def test_classifier_uses_note_hints_for_personal_merchants():
    hints = extract_notes_hints(
        [{"record_id": "notes:line:1", "raw_description": "- netflix is on this card, personal", "metadata": {"tag": "bullet", "line_number": 1}}],
        statement_records=[{"raw_description": "NETFLIX.COM"}],
    )
    rec = NormalizedRecord(
        record_id="statement:x",
        event_date=parse_date("Jan 10"),
        description="NETFLIX.COM",
        amount=MoneyAmount(currency="CAD", value=Decimal("16.99")),
        direction=MoneyDirection.EXPENSE,
        classification=Classification.UNKNOWN,
        confidence=0.1,
        provenance=Provenance(source_type=SourceType.CARD_STATEMENT, source_file="stmt.pdf", source_record_id="statement:x"),
        metadata={},
    )
    classification, _conf, meta = classify_record(rec, hints)
    assert classification == Classification.PERSONAL
    assert meta["policy"] == "notes_override"
    assert any(reason.startswith("notes_personal") for reason in meta["reasons"])


def test_infer_direction_invoice_is_income():
    assert infer_direction(SourceType.INVOICE_SPREADSHEET, Decimal("50")) == MoneyDirection.INCOME

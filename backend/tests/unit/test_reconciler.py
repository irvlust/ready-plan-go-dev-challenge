from datetime import date
from decimal import Decimal

from rpg_backend.models.core import Classification, MoneyAmount, MoneyDirection, NormalizedRecord, Provenance, SourceType
from rpg_backend.pipeline.classifier import NoteSignal
from rpg_backend.pipeline.reconciler import reconcile


def _rec(record_id: str, source_type: SourceType, description: str, amount: str, d: date, direction: MoneyDirection, metadata=None):
    return NormalizedRecord(
        record_id=record_id,
        event_date=d,
        description=description,
        amount=MoneyAmount(currency="CAD", value=Decimal(amount)),
        direction=direction,
        classification=Classification.UNKNOWN,
        confidence=0.1,
        provenance=Provenance(source_type=source_type, source_file="x", source_record_id=record_id),
        metadata=metadata or {},
    )


def test_reconcile_verifies_refund_and_invoice_and_expense_exception():
    normalized = [
        _rec("statement:adobe_refund", SourceType.CARD_STATEMENT, "ADOBE *CREATIVE CL", "-40.00", date(2025, 2, 14), MoneyDirection.REFUND),
        _rec("statement:petco", SourceType.CARD_STATEMENT, "PETCO #4521", "47.83", date(2025, 1, 23), MoneyDirection.EXPENSE),
        _rec("invoice:gl2", SourceType.INVOICE_SPREADSHEET, "GREENLOOP TECHNOLOGIES | M2", "1750.00", date(2025, 3, 15), MoneyDirection.INCOME, {"date_paid_text": None}),
    ]

    signals = [
        NoteSignal("refund_assertion", "notes:5", 5, "done", "ADOBE", None, "done", "feb 14", "~$40", "refund came through"),
        NoteSignal("expense_exception", "notes:9", 9, "bullet", "PETCO", None, "personal", None, None, "personal card"),
        NoteSignal("invoice_status", "notes:3", 3, "todo", None, "GREENLOOP", "outstanding", None, None, "hasn't paid"),
    ]

    result = reconcile(normalized, expected_refund_merchants={"ADOBE"}, note_signals=signals)

    assert result.expected_refunds_missing == []
    assert any(v["signal_type"] == "refund_assertion" and v["result"] == "match" for v in result.verification_results)
    assert any(v["signal_type"] == "expense_exception" and v["result"] == "match" for v in result.verification_results)
    assert any(v["signal_type"] == "invoice_status" and v["result"] == "match" for v in result.verification_results)

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from rpg_backend.models.core import MoneyDirection, NormalizedRecord, SourceType
from rpg_backend.pipeline import rules
from rpg_backend.pipeline.classifier import NoteSignal


@dataclass(frozen=True, slots=True)
class ReconcileResult:
    matched_receipts: list[dict]
    expected_refunds_found: list[dict]
    expected_refunds_missing: list[str]
    outstanding_invoices: list[dict]
    duplicate_candidates: list[dict]
    note_assertions: list[dict]
    verification_results: list[dict]


def _days_between(a: date, b: date) -> int:
    return abs((a - b).days)


def _amount_close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= rules.MATCH_AMOUNT_TOLERANCE


def _parse_hint_date(text: str | None) -> date | None:
    if not text:
        return None
    for fmt in rules.MONTH_DAY_FORMATS:
        try:
            partial = datetime.strptime(text, fmt).date()
            return date(rules.DEFAULT_STATEMENT_YEAR, partial.month, partial.day)
        except ValueError:
            continue
    return None


def _parse_hint_amount(text: str | None) -> Decimal | None:
    if not text:
        return None
    cleaned = text.replace("~", "").replace("$", "").strip()
    try:
        return Decimal(cleaned)
    except Exception:
        return None


def _confidence_label(score: int) -> str:
    if score >= 3:
        return "high"
    if score == 2:
        return "medium"
    return "low"


def reconcile(
    normalized: list[NormalizedRecord],
    expected_refund_merchants: set[str],
    note_signals: list[NoteSignal] | None = None,
) -> ReconcileResult:
    receipts = [r for r in normalized if r.provenance.source_type == SourceType.RECEIPT_IMAGE]
    statements = [r for r in normalized if r.provenance.source_type == SourceType.CARD_STATEMENT]
    invoices = [r for r in normalized if r.provenance.source_type == SourceType.INVOICE_SPREADSHEET]

    matched_receipts: list[dict] = []
    for receipt in receipts:
        for stmt in statements:
            if _days_between(receipt.event_date, stmt.event_date) > rules.MAX_MATCH_DAY_DELTA:
                continue
            if not _amount_close(receipt.amount.value, abs(stmt.amount.value)):
                continue
            matched_receipts.append(
                {
                    "receipt_id": receipt.record_id,
                    "statement_id": stmt.record_id,
                    "amount": str(receipt.amount.value),
                }
            )
            break

    expected_refunds_found: list[dict] = []
    missing = set(expected_refund_merchants)
    for stmt in statements:
        if stmt.direction != MoneyDirection.REFUND:
            continue
        for merchant in list(missing):
            if merchant in stmt.description:
                expected_refunds_found.append({"merchant": merchant, "record_id": stmt.record_id})
                missing.remove(merchant)

    outstanding_invoices: list[dict] = []
    for inv in invoices:
        if inv.metadata.get("date_paid_text") in (None, "", "None"):
            outstanding_invoices.append(
                {
                    "record_id": inv.record_id,
                    "description": inv.description,
                    "amount": str(inv.amount.value),
                    "date_sent": inv.event_date.isoformat(),
                }
            )

    seen: dict[tuple[str, str, str], str] = {}
    duplicates: list[dict] = []
    for rec in normalized:
        key = (rec.description, str(rec.amount.value), rec.event_date.isoformat())
        if key in seen:
            duplicates.append({"record_a": seen[key], "record_b": rec.record_id, "key": key})
        else:
            seen[key] = rec.record_id

    note_assertions: list[dict] = []
    verification_results: list[dict] = []
    for signal in note_signals or []:
        note_assertions.append(
            {
                "signal_type": signal.signal_type,
                "note_record_id": signal.note_record_id,
                "line_number": signal.line_number,
                "tag": signal.tag,
                "merchant": signal.merchant,
                "client": signal.client,
                "status": signal.status,
                "date_hint": signal.date_hint,
                "amount_hint": signal.amount_hint,
                "text": signal.text,
            }
        )

        if signal.signal_type == "expense_exception" and signal.merchant:
            matches = [
                stmt
                for stmt in statements
                if signal.merchant in stmt.description and stmt.direction == MoneyDirection.EXPENSE
            ]
            score = 2 if matches else 1
            verification_results.append(
                {
                    "signal_type": signal.signal_type,
                    "note_record_id": signal.note_record_id,
                    "entity": signal.merchant,
                    "result": "match" if matches else "missing",
                    "confidence": _confidence_label(score),
                    "matched_record_ids": [m.record_id for m in matches],
                    "details": "personal-card exception check against statement expenses",
                }
            )

        if signal.signal_type == "invoice_status" and signal.client:
            inv_matches = [inv for inv in invoices if signal.client in inv.description]
            paid_count = sum(1 for inv in inv_matches if inv.metadata.get("date_paid_text") not in (None, "", "None"))
            unpaid_count = sum(1 for inv in inv_matches if inv.metadata.get("date_paid_text") in (None, "", "None"))

            if signal.status == "outstanding":
                result = "match" if unpaid_count > 0 else "mismatch"
            elif signal.status == "paid":
                result = "match" if paid_count > 0 and unpaid_count == 0 else "mismatch"
            else:
                result = "unknown"
            score = 1
            if result == "match" and signal.status == "paid" and unpaid_count == 0:
                score = 3
            elif result == "match":
                score = 2

            verification_results.append(
                {
                    "signal_type": signal.signal_type,
                    "note_record_id": signal.note_record_id,
                    "entity": signal.client,
                    "expected_status": signal.status,
                    "result": result,
                    "confidence": _confidence_label(score),
                    "matched_record_ids": [inv.record_id for inv in inv_matches],
                    "details": {
                        "paid_count": paid_count,
                        "unpaid_count": unpaid_count,
                    },
                }
            )

        if signal.signal_type == "refund_assertion" and signal.merchant:
            hint_date = _parse_hint_date(signal.date_hint)
            hint_amount = _parse_hint_amount(signal.amount_hint)

            matches: list[NormalizedRecord] = []
            best_match_score = 0
            for stmt in statements:
                if stmt.direction != MoneyDirection.REFUND:
                    continue
                if signal.merchant not in stmt.description:
                    continue
                current_score = 1
                if hint_date and _days_between(stmt.event_date, hint_date) > 3:
                    continue
                if hint_date:
                    current_score += 1
                if hint_amount and not _amount_close(abs(stmt.amount.value), hint_amount):
                    continue
                if hint_amount:
                    current_score += 1
                matches.append(stmt)
                if current_score > best_match_score:
                    best_match_score = current_score
            if not matches:
                best_match_score = 1

            verification_results.append(
                {
                    "signal_type": signal.signal_type,
                    "note_record_id": signal.note_record_id,
                    "entity": signal.merchant,
                    "result": "match" if matches else "missing",
                    "confidence": _confidence_label(best_match_score),
                    "matched_record_ids": [m.record_id for m in matches],
                    "details": {
                        "date_hint": signal.date_hint,
                        "amount_hint": signal.amount_hint,
                    },
                }
            )

    return ReconcileResult(
        matched_receipts=matched_receipts,
        expected_refunds_found=expected_refunds_found,
        expected_refunds_missing=sorted(missing),
        outstanding_invoices=outstanding_invoices,
        duplicate_candidates=duplicates,
        note_assertions=note_assertions,
        verification_results=verification_results,
    )

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from rpg_backend.models.core import Classification, MoneyDirection, NormalizedRecord, SourceType


@dataclass(frozen=True, slots=True)
class NoteSignal:
    signal_type: str
    note_record_id: str
    line_number: int | None
    tag: str | None
    merchant: str | None
    client: str | None
    status: str | None
    date_hint: str | None
    amount_hint: str | None
    text: str


class NotesHints:
    def __init__(
        self,
        personal_merchants: set[str],
        expected_refund_merchants: set[str],
        note_signals: list[NoteSignal],
    ) -> None:
        self.personal_merchants = personal_merchants
        self.expected_refund_merchants = expected_refund_merchants
        self.note_signals = note_signals


_MONTH_DAY_PATTERNS = [
    "%b %d",
    "%B %d",
]
_TOKEN_RE = re.compile(r"[A-Z0-9]{3,}")
_STOPWORDS = {
    "THE",
    "THIS",
    "THAT",
    "WITH",
    "FROM",
    "INTO",
    "ALSO",
    "NEED",
    "MOVE",
    "CARD",
    "PERSONAL",
    "USED",
    "BY",
    "FOR",
    "AND",
    "ARE",
    "WAS",
    "LOL",
    "TODO",
    "DONE",
    "INVOICE",
    "STILL",
    "PAID",
    "HASN",
    "T",
    "THROUGH",
    "RETURNED",
}


def _extract_amount_hint(text: str) -> str | None:
    match = re.search(r"~?\$\s*\d+(?:\.\d{2})?", text)
    if match:
        return match.group(0).replace(" ", "")
    return None


def _extract_month_day_hint(text: str) -> str | None:
    for fmt in _MONTH_DAY_PATTERNS:
        regex = r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2}\b"
        match = re.search(regex, text, flags=re.IGNORECASE)
        if match:
            return match.group(0)
    return None


def _tokens(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.upper()) if tok not in _STOPWORDS}


def _build_statement_entities(statement_records: Iterable[dict]) -> list[str]:
    entities: set[str] = set()
    for rec in statement_records:
        desc = (rec.get("raw_description") or "").upper().strip()
        if desc:
            entities.add(desc)
    return sorted(entities)


def _build_invoice_entities(invoice_records: Iterable[dict]) -> list[str]:
    entities: set[str] = set()
    for rec in invoice_records:
        metadata = rec.get("metadata") or {}
        client = (metadata.get("client") or "").upper().strip()
        if client:
            entities.add(client)
    return sorted(entities)


def _resolve_entity(note_text: str, candidates: list[str]) -> str | None:
    note_tokens = _tokens(note_text)
    if not note_tokens or not candidates:
        return None

    best_candidate = None
    best_score = 0
    for candidate in candidates:
        cand_tokens = _tokens(candidate)
        if not cand_tokens:
            continue
        overlap = note_tokens & cand_tokens
        if not overlap:
            continue
        score = len(overlap)
        if score > best_score:
            best_score = score
            best_candidate = candidate
    return best_candidate if best_score >= 1 else None


def _extract_note_signals(
    note_records: Iterable[dict], statement_entities: list[str], invoice_entities: list[str]
) -> list[NoteSignal]:
    signals: list[NoteSignal] = []

    for note in note_records:
        raw_text = (note.get("raw_description") or "").strip()
        if not raw_text:
            continue

        text_upper = raw_text.upper()
        tag = (note.get("metadata") or {}).get("tag")
        line_number = (note.get("metadata") or {}).get("line_number")
        merchant = _resolve_entity(raw_text, statement_entities)
        client = _resolve_entity(raw_text, invoice_entities)
        amount_hint = _extract_amount_hint(raw_text)
        date_hint = _extract_month_day_hint(raw_text)

        if merchant and ("PERSONAL" in text_upper or "BY ACCIDENT" in text_upper):
            signals.append(
                NoteSignal(
                    signal_type="expense_exception",
                    note_record_id=note.get("record_id", ""),
                    line_number=line_number,
                    tag=tag,
                    merchant=merchant,
                    client=None,
                    status="personal",
                    date_hint=date_hint,
                    amount_hint=amount_hint,
                    text=raw_text,
                )
            )

        if "INVOICE" in text_upper and client:
            status = None
            if "PAID" in text_upper and (tag == "done" or "ALL SENT AND PAID" in text_upper):
                status = "paid"
            elif "HASN'T PAID" in text_upper or "HASN\'T PAID" in text_upper or "OUTSTANDING" in text_upper:
                status = "outstanding"
            if status:
                signals.append(
                    NoteSignal(
                        signal_type="invoice_status",
                        note_record_id=note.get("record_id", ""),
                        line_number=line_number,
                        tag=tag,
                        merchant=None,
                        client=client,
                        status=status,
                        date_hint=date_hint,
                        amount_hint=amount_hint,
                        text=raw_text,
                    )
                )

        if merchant and "REFUND" in text_upper and "CAME THROUGH" in text_upper:
            signals.append(
                NoteSignal(
                    signal_type="refund_assertion",
                    note_record_id=note.get("record_id", ""),
                    line_number=line_number,
                    tag=tag,
                    merchant=merchant,
                    client=None,
                    status="done" if tag == "done" else None,
                    date_hint=date_hint,
                    amount_hint=amount_hint,
                    text=raw_text,
                )
            )

    return signals


def extract_notes_hints(
    note_records: Iterable[dict],
    *,
    statement_records: Iterable[dict] | None = None,
    invoice_records: Iterable[dict] | None = None,
) -> NotesHints:
    personal_merchants: set[str] = set()
    expected_refunds: set[str] = set()
    statement_entities = _build_statement_entities(statement_records or [])
    invoice_entities = _build_invoice_entities(invoice_records or [])
    note_signals = _extract_note_signals(note_records, statement_entities, invoice_entities)

    for signal in note_signals:
        if signal.signal_type == "expense_exception" and signal.merchant:
            personal_merchants.add(signal.merchant)
        if signal.signal_type == "refund_assertion" and signal.merchant:
            expected_refunds.add(signal.merchant)

    return NotesHints(
        personal_merchants=personal_merchants,
        expected_refund_merchants=expected_refunds,
        note_signals=note_signals,
    )


def classify_record(record: NormalizedRecord, hints: NotesHints) -> tuple[Classification, float, dict]:
    reasons: list[str] = []

    source_type = record.provenance.source_type
    metadata_upper = str(record.metadata).upper()

    if record.amount.value == 0:
        return Classification.NEEDS_REVIEW, 0.9, {"policy": "zero_amount", "reasons": ["zero_amount"]}

    if "OCR_ERROR" in metadata_upper or record.metadata.get("ocr_ok") is False:
        return Classification.NEEDS_REVIEW, 0.8, {"policy": "ocr_review", "reasons": ["ocr_error"]}

    if source_type == SourceType.INVOICE_SPREADSHEET:
        return Classification.BUSINESS, 0.98, {"policy": "source_default", "reasons": ["invoice_default_business"]}

    if source_type in {SourceType.CARD_STATEMENT, SourceType.RECEIPT_IMAGE}:
        if record.direction == MoneyDirection.EXPENSE:
            for merchant in hints.personal_merchants:
                if merchant in record.description:
                    reasons.append(f"notes_personal:{merchant}")
                    return Classification.PERSONAL, 0.98, {"policy": "notes_override", "reasons": reasons}
        return Classification.BUSINESS, 0.9, {"policy": "source_default", "reasons": ["transaction_default_business"]}

    return Classification.UNKNOWN, 0.5, {"policy": "fallback_unknown", "reasons": ["unsupported_source_type"]}

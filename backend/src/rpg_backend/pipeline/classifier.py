from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.error import URLError
from urllib.request import Request, urlopen

from rpg_backend.models.core import Classification, MoneyDirection, NormalizedRecord, SourceType

_LAST_NOTES_LLM_DEBUG: dict | None = None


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
        llm_debug: dict | None = None,
    ) -> None:
        self.personal_merchants = personal_merchants
        self.expected_refund_merchants = expected_refund_merchants
        self.note_signals = note_signals
        self.llm_debug = llm_debug


def _llm_notes_enabled() -> bool:
    return os.getenv("NOTES_LLM_PROVIDER", "none").strip().lower() == "ollama"


def _rules_notes_enabled() -> bool:
    return os.getenv("NOTES_RULES_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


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


def _signal_key(signal: NoteSignal) -> tuple:
    return (
        signal.signal_type,
        signal.note_record_id,
        signal.line_number,
        signal.merchant,
        signal.client,
        signal.status,
    )


def _parse_llm_json(text: str) -> list[dict]:
    body = text.strip()
    if not body:
        return []
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        start = body.find("[")
        end = body.rfind("]")
        if start == -1 or end == -1 or end <= start:
            return []
        try:
            parsed = json.loads(body[start : end + 1])
        except json.JSONDecodeError:
            return []
    return parsed if isinstance(parsed, list) else []


def _ollama_generate_list(
    *,
    base_url: str,
    model: str,
    timeout_sec: float,
    prompt: dict,
) -> list[dict]:
    request = Request(
        url=f"{base_url}/api/generate",
        data=json.dumps(
            {
                "model": model,
                "prompt": json.dumps(prompt),
                "stream": False,
                "options": {"temperature": 0},
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout_sec) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (URLError, json.JSONDecodeError):
        return []
    response_text = payload.get("response", "")
    if not isinstance(response_text, str):
        return []
    return _parse_llm_json(response_text)


def _call_ollama_note_signals(note_records: Iterable[dict], statement_entities: list[str], invoice_entities: list[str]) -> list[dict]:
    global _LAST_NOTES_LLM_DEBUG
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("NOTES_OLLAMA_MODEL", "qwen2.5:3b-instruct")
    timeout_sec = float(os.getenv("NOTES_LLM_TIMEOUT_SEC", "30"))

    lines = []
    for rec in note_records:
        md = rec.get("metadata") or {}
        lines.append(
            {
                "note_record_id": rec.get("record_id"),
                "line_number": md.get("line_number"),
                "tag": md.get("tag"),
                "text": rec.get("raw_description") or "",
            }
        )

    class_rows: list[dict] = []
    classes_by_id_simple: dict[str, dict] = {}
    valid_ids = {str(item.get("note_record_id")) for item in lines}
    # TODO: For better efficiency, batch multiple lines into each prompt and do fewer calls to the LLM. 
    # This requires more complex prompt engineering to ensure the model outputs a valid JSON array with one object per line, 
    # but would reduce latency and cost when processing many lines.
    for item in lines:
        rid = str(item.get("note_record_id") or "")
        if not rid:
            continue
        prompt = {
            "task": "Extract one structured financial signal from one note line, or none.",
            "instructions": [
                "Return JSON array only (no markdown/prose).",
                "Return exactly one object.",
                "Keep note_record_id unchanged from input.",
                "Use keep=true only if actionable; else keep=false and signal_type=none.",
                "signal_type: expense_exception|invoice_status|refund_assertion|none.",
                "If expense_exception then entity_type=merchant and status=personal.",
                "If invoice_status then entity_type=client and status=paid|outstanding.",
                "If refund_assertion then entity_type=merchant and status=done|null.",
                "confidence must be float in [0,1].",
                "Treat personal-card-exception intent as actionable even when phrasing is indirect.",
                "Examples of personal-card-exception intent include: moved to personal card, belongs on my personal card, on this card but personal.",
            ],
            "statement_entities": statement_entities,
            "invoice_entities": invoice_entities,
            "note_line": item,
            "output_schema": {
                "note_record_id": "string",
                "line_number": "int|null",
                "keep": "bool",
                "signal_type": "expense_exception|invoice_status|refund_assertion|none",
                "entity_text": "string|null",
                "entity_type": "merchant|client|none",
                "status": "personal|paid|outstanding|done|null",
                "date_hint": "string|null",
                "amount_hint": "string|null",
                "confidence": "float 0..1",
            },
        }
        rows = _ollama_generate_list(base_url=base_url, model=model, timeout_sec=timeout_sec, prompt=prompt)
        if rows and isinstance(rows[0], dict):
            row = rows[0]
            class_rows.append(row)
            row_rid = row.get("note_record_id")
            if isinstance(row_rid, str) and row_rid in valid_ids:
                classes_by_id_simple[row_rid] = row

        # Focused retries for lines initially classified as "none" to improve recall.
        existing = classes_by_id_simple.get(rid) or {}
        existing_signal = str(existing.get("signal_type") or "").strip().lower()
        if existing_signal == "none":
            retry_prompt = {
                "task": "Re-evaluate one note line for missed actionable financial signal.",
                "instructions": [
                    "Return JSON array only (no markdown/prose).",
                    "Return exactly one object.",
                    "Keep note_record_id unchanged from input.",
                    "If any actionable financial intent exists, set signal_type to expense_exception|invoice_status|refund_assertion.",
                    "If no actionable intent exists, set signal_type=none.",
                    "Set keep=true only when signal_type is not none.",
                    "confidence must be float in [0,1].",
                ],
                "statement_entities": statement_entities,
                "invoice_entities": invoice_entities,
                "note_line": item,
                "output_schema": {
                    "note_record_id": "string",
                    "line_number": "int|null",
                    "keep": "bool",
                    "signal_type": "expense_exception|invoice_status|refund_assertion|none",
                    "entity_text": "string|null",
                    "entity_type": "merchant|client|none",
                    "status": "personal|paid|outstanding|done|null",
                    "date_hint": "string|null",
                    "amount_hint": "string|null",
                    "confidence": "float 0..1",
                },
            }
            retry_rows = _ollama_generate_list(
                base_url=base_url, model=model, timeout_sec=timeout_sec, prompt=retry_prompt
            )
            if retry_rows and isinstance(retry_rows[0], dict):
                retry_row = retry_rows[0]
                class_rows.append(retry_row)
                retry_signal = str(retry_row.get("signal_type") or "").strip().lower()
                if retry_signal in {"expense_exception", "invoice_status", "refund_assertion"}:
                    classes_by_id_simple[rid] = retry_row
            existing = classes_by_id_simple.get(rid) or {}
            existing_signal = str(existing.get("signal_type") or "").strip().lower()
            if existing_signal == "none":
                personal_retry_prompt = {
                    "task": "Second-pass check for personal-card exception intent in one note line.",
                    "instructions": [
                        "Return JSON array only (no markdown/prose).",
                        "Return exactly one object.",
                        "Keep note_record_id unchanged from input.",
                        "If the line indicates a charge should be on a personal card (directly or indirectly), classify as expense_exception.",
                        "For expense_exception set: entity_type=merchant, status=personal, keep=true.",
                        "If not a personal-card exception and not another actionable signal, return signal_type=none and keep=false.",
                        "Do not invent entities; prefer closest merchant/client from candidate lists.",
                        "confidence must be float in [0,1].",
                    ],
                    "statement_entities": statement_entities,
                    "invoice_entities": invoice_entities,
                    "note_line": item,
                    "output_schema": {
                        "note_record_id": "string",
                        "line_number": "int|null",
                        "keep": "bool",
                        "signal_type": "expense_exception|invoice_status|refund_assertion|none",
                        "entity_text": "string|null",
                        "entity_type": "merchant|client|none",
                        "status": "personal|paid|outstanding|done|null",
                        "date_hint": "string|null",
                        "amount_hint": "string|null",
                        "confidence": "float 0..1",
                    },
                }
                personal_retry_rows = _ollama_generate_list(
                    base_url=base_url, model=model, timeout_sec=timeout_sec, prompt=personal_retry_prompt
                )
                if personal_retry_rows and isinstance(personal_retry_rows[0], dict):
                    personal_retry_row = personal_retry_rows[0]
                    class_rows.append(personal_retry_row)
                    personal_retry_signal = str(personal_retry_row.get("signal_type") or "").strip().lower()
                    if personal_retry_signal in {"expense_exception", "invoice_status", "refund_assertion"}:
                        classes_by_id_simple[rid] = personal_retry_row
            existing = classes_by_id_simple.get(rid) or {}
            existing_signal = str(existing.get("signal_type") or "").strip().lower()
            if existing_signal == "none":
                personal_retry_prompt_2 = {
                    "task": "Final disambiguation for personal-expense exception language in one note line.",
                    "instructions": [
                        "Return JSON array only (no markdown/prose).",
                        "Return exactly one object.",
                        "Keep note_record_id unchanged from input.",
                        "Interpret these as personal-expense exception intent when present in the note line:",
                        "- 'used business card by accident'",
                        "- 'on this card but personal'",
                        "- 'move to my personal card'",
                        "- 'charged personally by mistake'",
                        "If this intent is present, output signal_type=expense_exception, entity_type=merchant, status=personal, keep=true.",
                        "Otherwise return signal_type=none and keep=false unless another actionable signal is clearly present.",
                        "Do not invent entities; choose closest merchant/client from candidate lists.",
                        "confidence must be float in [0,1].",
                    ],
                    "statement_entities": statement_entities,
                    "invoice_entities": invoice_entities,
                    "note_line": item,
                    "output_schema": {
                        "note_record_id": "string",
                        "line_number": "int|null",
                        "keep": "bool",
                        "signal_type": "expense_exception|invoice_status|refund_assertion|none",
                        "entity_text": "string|null",
                        "entity_type": "merchant|client|none",
                        "status": "personal|paid|outstanding|done|null",
                        "date_hint": "string|null",
                        "amount_hint": "string|null",
                        "confidence": "float 0..1",
                    },
                }
                personal_retry_rows_2 = _ollama_generate_list(
                    base_url=base_url, model=model, timeout_sec=timeout_sec, prompt=personal_retry_prompt_2
                )
                if personal_retry_rows_2 and isinstance(personal_retry_rows_2[0], dict):
                    personal_retry_row_2 = personal_retry_rows_2[0]
                    class_rows.append(personal_retry_row_2)
                    personal_retry_signal_2 = str(personal_retry_row_2.get("signal_type") or "").strip().lower()
                    if personal_retry_signal_2 in {"expense_exception", "invoice_status", "refund_assertion"}:
                        classes_by_id_simple[rid] = personal_retry_row_2
        if rid not in classes_by_id_simple:
            classes_by_id_simple[rid] = {
                "note_record_id": rid,
                "line_number": item.get("line_number"),
                "keep": False,
                "signal_type": "none",
                "confidence": 0.0,
            }

    actionable = []
    for item in lines:
        rid = str(item.get("note_record_id") or "")
        if not rid:
            continue
        row = classes_by_id_simple.get(rid) or {}
        if str(row.get("signal_type") or "").lower() in {
            "expense_exception",
            "invoice_status",
            "refund_assertion",
        }:
            actionable.append(
                {
                    "note_record_id": rid,
                    "line_number": row.get("line_number", item.get("line_number")),
                    "text": item.get("text"),
                    "keep": True,
                    "signal_type": str(row.get("signal_type")).lower(),
                    "entity_text": row.get("entity_text"),
                    "entity_type": row.get("entity_type"),
                    "status": row.get("status"),
                    "date_hint": row.get("date_hint"),
                    "amount_hint": row.get("amount_hint"),
                    "confidence": row.get("confidence"),
                }
            )

    if not actionable:
        _LAST_NOTES_LLM_DEBUG = {
            "pass1_rows": class_rows,
            "pass1_classes_by_id": classes_by_id_simple,
            "actionable_from_pass1": actionable,
            "pass2_rows": [],
            "merged_rows": [],
        }
        return []
    merged = actionable
    _LAST_NOTES_LLM_DEBUG = {
        "pass1_rows": class_rows,
        "pass1_classes_by_id": classes_by_id_simple,
        "actionable_from_pass1": actionable,
        "pass2_rows": [],
        "merged_rows": merged,
    }
    return merged


def _extract_note_signals_llm(
    note_records: Iterable[dict], statement_entities: list[str], invoice_entities: list[str]
) -> list[NoteSignal]:
    global _LAST_NOTES_LLM_DEBUG
    min_conf = float(os.getenv("NOTES_LLM_MIN_CONFIDENCE", "0.8"))
    llm_rows = _call_ollama_note_signals(note_records, statement_entities, invoice_entities)
    note_records_list = list(note_records)
    by_line = {((r.get("metadata") or {}).get("line_number")): r for r in note_records_list}
    by_id = {str(r.get("record_id")): r for r in note_records_list if r.get("record_id")}
    signals: list[NoteSignal] = []
    dropped_rows: list[dict] = []

    def resolve_note(row: dict, entity_text: str) -> dict | None:
        try:
            ln = int(row.get("line_number"))
        except (TypeError, ValueError):
            ln = None

        if ln is not None:
            direct = by_line.get(ln)
            if direct:
                return direct

        # Fallback 1: match by explicit note_record_id.
        note_record_id = row.get("note_record_id")
        if isinstance(note_record_id, str) and note_record_id and note_record_id in by_id:
            return by_id[note_record_id]

        # Fallback 2: approximate match using entity text and signal semantics.
        query = (entity_text or "").upper().strip()
        if query:
            query_tokens = _tokens(query)
            for candidate in note_records_list:
                text = str(candidate.get("raw_description") or "")
                upper = text.upper()
                if query in upper:
                    return candidate
                if query_tokens and (query_tokens & _tokens(upper)):
                    return candidate
        return None

    for row in llm_rows:
        if not isinstance(row, dict):
            dropped_rows.append({"row": row, "reason": "row_not_object"})
            continue
        keep = row.get("keep")
        if isinstance(keep, bool) and not keep:
            continue

        signal_type = str(row.get("signal_type") or "").strip().lower()
        if signal_type not in {"expense_exception", "invoice_status", "refund_assertion"}:
            dropped_rows.append({"row": row, "reason": "invalid_signal_type"})
            continue
        try:
            confidence = float(row.get("confidence"))
        except (TypeError, ValueError):
            # Some model outputs omit confidence on otherwise valid rows.
            # Keep these rows and apply a conservative fallback at threshold.
            confidence = min_conf
        if confidence < min_conf:
            dropped_rows.append({"row": row, "reason": "below_min_confidence"})
            continue
        try:
            line_number = int(row.get("line_number"))
        except (TypeError, ValueError):
            line_number = None

        note = resolve_note(row, entity_text=str(row.get("entity_text") or ""))
        if not note:
            dropped_rows.append({"row": row, "reason": "note_not_resolved"})
            continue
        text = str(note.get("raw_description") or "")
        entity_text = str(row.get("entity_text") or "")
        entity_type = str(row.get("entity_type") or "").strip().lower()
        status = row.get("status")
        status = str(status).strip().lower() if status is not None else None
        if signal_type == "invoice_status" and status not in {"paid", "outstanding"}:
            dropped_rows.append({"row": row, "reason": "invoice_status_invalid_status"})
            continue
        # For LLM-originated personal overrides, require explicit personal status.
        # This prevents refund/invoice lines misclassified as expense_exception from
        # contaminating personal merchant overrides.
        if signal_type == "expense_exception" and status != "personal":
            dropped_rows.append({"row": row, "reason": "expense_exception_status_not_personal"})
            continue

        merchant = None
        client = None
        if entity_type == "merchant":
            merchant = _resolve_entity(entity_text, statement_entities) or _resolve_entity(text, statement_entities)
            if not merchant:
                dropped_rows.append({"row": row, "reason": "merchant_not_resolved"})
                continue
        elif entity_type == "client":
            client = _resolve_entity(entity_text, invoice_entities) or _resolve_entity(text, invoice_entities)
            if not client:
                dropped_rows.append({"row": row, "reason": "client_not_resolved"})
                continue
        else:
            dropped_rows.append({"row": row, "reason": "invalid_entity_type"})
            continue

        signals.append(
            NoteSignal(
                signal_type=signal_type,
                note_record_id=note.get("record_id", ""),
                line_number=line_number,
                tag=(note.get("metadata") or {}).get("tag"),
                merchant=merchant,
                client=client,
                status=status,
                date_hint=(str(row.get("date_hint")).strip() if row.get("date_hint") else None),
                amount_hint=(str(row.get("amount_hint")).strip() if row.get("amount_hint") else None),
                text=text,
            )
        )

    _LAST_NOTES_LLM_DEBUG = {
        **(_LAST_NOTES_LLM_DEBUG or {}),
        "validation": {
            "min_confidence": min_conf,
            "input_rows": llm_rows,
            "accepted_count": len(signals),
            "dropped_count": len(dropped_rows),
            "dropped_rows": dropped_rows,
        },
    }
    return signals


def extract_notes_hints(
    note_records: Iterable[dict],
    *,
    statement_records: Iterable[dict] | None = None,
    invoice_records: Iterable[dict] | None = None,
) -> NotesHints:
    global _LAST_NOTES_LLM_DEBUG
    personal_merchants: set[str] = set()
    expected_refunds: set[str] = set()
    statement_entities = _build_statement_entities(statement_records or [])
    invoice_entities = _build_invoice_entities(invoice_records or [])
    note_signals: list[NoteSignal] = []
    if _rules_notes_enabled():
        note_signals = _extract_note_signals(note_records, statement_entities, invoice_entities)
    _LAST_NOTES_LLM_DEBUG = None
    if _llm_notes_enabled():
        llm_signals = _extract_note_signals_llm(note_records, statement_entities, invoice_entities)
        seen = {_signal_key(s) for s in note_signals}
        for signal in llm_signals:
            key = _signal_key(signal)
            if key not in seen:
                note_signals.append(signal)
                seen.add(key)

    for signal in note_signals:
        if signal.signal_type == "expense_exception" and signal.merchant:
            personal_merchants.add(signal.merchant)
        if signal.signal_type == "refund_assertion" and signal.merchant:
            expected_refunds.add(signal.merchant)

    return NotesHints(
        personal_merchants=personal_merchants,
        expected_refund_merchants=expected_refunds,
        note_signals=note_signals,
        llm_debug=_LAST_NOTES_LLM_DEBUG,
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

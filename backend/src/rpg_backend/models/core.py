from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class SourceType(StrEnum):
    CARD_STATEMENT = "card_statement"
    INVOICE_SPREADSHEET = "invoice_spreadsheet"
    NOTES = "notes"
    RECEIPT_IMAGE = "receipt_image"


class MoneyDirection(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    REFUND = "refund"


class Classification(StrEnum):
    BUSINESS = "business"
    PERSONAL = "personal"
    UNKNOWN = "unknown"
    NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True, slots=True)
class MoneyAmount:
    currency: str
    value: Decimal


@dataclass(frozen=True, slots=True)
class Provenance:
    source_type: SourceType
    source_file: str
    source_record_id: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedRecord:
    record_id: str
    event_date: date
    description: str
    amount: MoneyAmount
    direction: MoneyDirection
    classification: Classification
    confidence: float
    provenance: Provenance
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InvoiceRecord:
    invoice_id: str
    client: str
    description: str
    amount: MoneyAmount
    date_sent: date
    date_paid: date | None
    provenance: Provenance


@dataclass(frozen=True, slots=True)
class PipelineRunSummary:
    started_at: datetime
    finished_at: datetime
    parsed_count: int
    normalized_count: int
    reconciled_count: int
    flagged_count: int

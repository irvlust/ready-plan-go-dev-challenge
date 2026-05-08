from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from rpg_backend.models.core import Classification, MoneyAmount, MoneyDirection, NormalizedRecord, Provenance, SourceType
from rpg_backend.pipeline import rules


def normalize_description(value: str) -> str:
    return " ".join(value.upper().strip().split())


def parse_amount(value: str | None) -> Decimal | None:
    if value is None:
        return None

    cleaned = value.strip().upper().replace(",", "")
    # Normalize Unicode dash variants to ASCII minus.
    cleaned = cleaned.replace("\u2012", "-").replace("\u2013", "-").replace("\u2014", "-")

    is_credit = cleaned.endswith("CR")
    cleaned = cleaned.replace("CR", "").strip()
    cleaned = cleaned.replace("$", "")

    if cleaned.startswith("-"):
        sign = -1
        cleaned = cleaned[1:]
    else:
        sign = 1

    if not cleaned:
        return None

    try:
        amount = Decimal(cleaned)
    except Exception:
        return None

    if is_credit:
        sign = -1

    return amount * sign


def parse_date(value: str | None) -> date | None:
    if not value:
        return None

    text = value.strip()
    for fmt in rules.DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass

    for fmt in rules.MONTH_DAY_FORMATS:
        try:
            partial = datetime.strptime(text, fmt).date()
            return date(rules.DEFAULT_STATEMENT_YEAR, partial.month, partial.day)
        except ValueError:
            pass

    return None


def infer_direction(source_type: SourceType, amount: Decimal) -> MoneyDirection:
    if source_type == SourceType.INVOICE_SPREADSHEET:
        return MoneyDirection.INCOME
    if amount < 0:
        return MoneyDirection.REFUND
    return MoneyDirection.EXPENSE


def to_normalized_record(raw: dict) -> NormalizedRecord | None:
    source_type = SourceType(raw["source_type"])

    amount_decimal = parse_amount(raw.get("raw_amount_text"))
    event_date = parse_date(raw.get("raw_date_text"))

    # Non-financial notes lines are not normalized as transactions.
    if source_type == SourceType.NOTES:
        return None
    if amount_decimal is None or event_date is None:
        return None

    description = normalize_description(raw.get("raw_description", ""))
    direction = infer_direction(source_type, amount_decimal)

    metadata = dict(raw.get("metadata") or {})
    metadata["raw_date_text"] = raw.get("raw_date_text")
    metadata["raw_amount_text"] = raw.get("raw_amount_text")
    metadata["raw_description"] = raw.get("raw_description")

    return NormalizedRecord(
        record_id=raw["record_id"],
        event_date=event_date,
        description=description,
        amount=MoneyAmount(currency=raw.get("raw_currency") or rules.DEFAULT_CURRENCY, value=amount_decimal),
        direction=direction,
        classification=Classification.UNKNOWN,
        confidence=0.1,
        provenance=Provenance(
            source_type=source_type,
            source_file=raw["source_file"],
            source_record_id=raw["record_id"],
        ),
        metadata=metadata,
    )

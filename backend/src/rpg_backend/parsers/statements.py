from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

from rpg_backend.models.core import SourceType
from rpg_backend.models.raw import RawParsedRecord

# Example row: TXN-0298-001  Feb 08  GOOGLE *WORKSPACE  $6.28
# Refund formatting varies; support -$40.00, –$40.00, —$40.00, $-40.00, and $40.00 CR.
ROW_PATTERN = re.compile(
    r"(?P<txn>TXN-\d{4}-\d{3})\s+"
    r"(?P<date>[A-Za-z]{3}\s+\d{2})\s+"
    r"(?P<description>.+?)\s+"
    r"(?P<amount>(?:[-\u2012\u2013\u2014]?\$\d+\.\d{2}|\$[-\u2012\u2013\u2014]?\d+\.\d{2}|\$\d+\.\d{2}\s*CR))$"
)


def _extract_text(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def parse_card_statement(path: Path) -> list[RawParsedRecord]:
    text = _extract_text(path)
    records: list[RawParsedRecord] = []
    txn_seen_count: dict[str, int] = {}

    for line in text.splitlines():
        cleaned = " ".join(line.split())
        match = ROW_PATTERN.search(cleaned)
        if not match:
            continue

        txn = match.group("txn")
        date_text = match.group("date")
        description = match.group("description")
        amount_text = match.group("amount")

        count = txn_seen_count.get(txn, 0) + 1
        txn_seen_count[txn] = count
        unique_suffix = f":{count}" if count > 1 else ""

        records.append(
            RawParsedRecord(
                record_id=f"statement:{txn}{unique_suffix}",
                source_type=SourceType.CARD_STATEMENT,
                source_file=str(path),
                raw_date_text=date_text,
                raw_description=description,
                raw_amount_text=amount_text,
                raw_currency="CAD",
                raw_text=cleaned,
                metadata={"txn_id": txn, "txn_occurrence": count},
            )
        )

    return records

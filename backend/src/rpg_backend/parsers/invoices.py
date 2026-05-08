from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from rpg_backend.models.core import SourceType
from rpg_backend.models.raw import RawParsedRecord


EXPECTED_HEADERS = ["Client", "Description", "Amount", "Date Sent", "Date Paid"]


def parse_invoice_spreadsheet(path: Path) -> list[RawParsedRecord]:
    workbook = load_workbook(path, data_only=True)
    sheet = workbook.active

    header_values = [sheet.cell(row=1, column=idx).value for idx in range(1, 6)]
    if header_values != EXPECTED_HEADERS:
        raise ValueError(f"Unexpected invoice sheet headers: {header_values!r}")

    records: list[RawParsedRecord] = []
    for row_index in range(2, sheet.max_row + 1):
        client = sheet.cell(row=row_index, column=1).value
        description = sheet.cell(row=row_index, column=2).value
        amount = sheet.cell(row=row_index, column=3).value
        date_sent = sheet.cell(row=row_index, column=4).value
        date_paid = sheet.cell(row=row_index, column=5).value

        if client is None and description is None and amount is None and date_sent is None and date_paid is None:
            continue

        record_id = f"invoice:row:{row_index}"
        raw_description = f"{client or ''} | {description or ''}".strip(" |")
        metadata = {
            "client": str(client) if client is not None else None,
            "description": str(description) if description is not None else None,
            "date_paid_text": str(date_paid) if date_paid is not None else None,
        }

        records.append(
            RawParsedRecord(
                record_id=record_id,
                source_type=SourceType.INVOICE_SPREADSHEET,
                source_file=str(path),
                raw_date_text=str(date_sent) if date_sent is not None else None,
                raw_description=raw_description,
                raw_amount_text=str(amount) if amount is not None else None,
                raw_currency="CAD",
                raw_text=None,
                metadata=metadata,
            )
        )

    return records

from pathlib import Path

from openpyxl import Workbook

from rpg_backend.parsers.invoices import parse_invoice_spreadsheet
from rpg_backend.parsers.notes import parse_notes


def test_parse_notes_tags_lines(tmp_path: Path):
    notes_file = tmp_path / "notes.txt"
    notes_file.write_text("[todo] follow up\n[done] shipped\n- bullet\nplain\n", encoding="utf-8")

    records = parse_notes(notes_file)

    assert len(records) == 4
    assert records[0].metadata["tag"] == "todo"
    assert records[1].metadata["tag"] == "done"
    assert records[2].metadata["tag"] == "bullet"
    assert records[3].metadata["tag"] == "note"


def test_parse_invoice_spreadsheet_reads_rows(tmp_path: Path):
    xlsx = tmp_path / "invoices.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Client", "Description", "Amount", "Date Sent", "Date Paid"])
    ws.append(["Acme", "Logo", 1000.0, "1/1/2025", None])
    wb.save(xlsx)

    records = parse_invoice_spreadsheet(xlsx)

    assert len(records) == 1
    assert records[0].record_id == "invoice:row:2"
    assert records[0].raw_description == "Acme | Logo"
    assert records[0].metadata["date_paid_text"] is None

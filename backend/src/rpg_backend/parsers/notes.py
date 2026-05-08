from __future__ import annotations

from pathlib import Path

from rpg_backend.models.core import SourceType
from rpg_backend.models.raw import RawParsedRecord


def parse_notes(path: Path) -> list[RawParsedRecord]:
    records: list[RawParsedRecord] = []
    lines = path.read_text(encoding="utf-8").splitlines()

    for line_index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue

        tag = "note"
        lowered = stripped.lower()
        if lowered.startswith("[todo]"):
            tag = "todo"
        elif lowered.startswith("[done]"):
            tag = "done"
        elif lowered.startswith("-"):
            tag = "bullet"

        records.append(
            RawParsedRecord(
                record_id=f"notes:line:{line_index}",
                source_type=SourceType.NOTES,
                source_file=str(path),
                raw_date_text=None,
                raw_description=stripped,
                raw_amount_text=None,
                raw_currency=None,
                raw_text=stripped,
                metadata={"line_number": line_index, "tag": tag},
            )
        )

    return records

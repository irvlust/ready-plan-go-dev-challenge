from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rpg_backend.models.core import SourceType


@dataclass(frozen=True, slots=True)
class RawParsedRecord:
    record_id: str
    source_type: SourceType
    source_file: str
    raw_date_text: str | None
    raw_description: str
    raw_amount_text: str | None
    raw_currency: str | None
    raw_text: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class IngestArtifact:
    generated_at: str
    records: list[RawParsedRecord]

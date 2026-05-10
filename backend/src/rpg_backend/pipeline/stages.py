from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from rpg_backend.models.core import Classification
from rpg_backend.parsers.invoices import parse_invoice_spreadsheet
from rpg_backend.parsers.notes import parse_notes
from rpg_backend.parsers.receipts import parse_receipts_with_ocr
from rpg_backend.parsers.statements import parse_card_statement
from rpg_backend.pipeline.classifier import classify_record, extract_notes_hints
from rpg_backend.pipeline.normalizers import to_normalized_record
from rpg_backend.pipeline.reconciler import reconcile as reconcile_records
from rpg_backend.utils.io import load_json
from rpg_backend.utils.serialization import dump_json


@dataclass(frozen=True, slots=True)
class StageResult:
    stage_name: str
    ok: bool
    message: str
    artifact_path: Path | None = None


def _detect_statement_duplicates(statement_records: list) -> dict:
    groups: dict[tuple[str, str, str, str], list] = {}
    for rec in statement_records:
        txn_id = (rec.metadata or {}).get("txn_id")
        key = (
            str(txn_id or ""),
            str(rec.raw_date_text or ""),
            str(rec.raw_description or "").strip().upper(),
            str(rec.raw_amount_text or "").strip(),
        )
        groups.setdefault(key, []).append(rec)

    exact_duplicate_groups: list[dict] = []
    for key, recs in groups.items():
        if len(recs) < 2:
            continue
        txn_id, raw_date_text, raw_description, raw_amount_text = key
        exact_duplicate_groups.append(
            {
                "duplicate_type": "exact_duplicate",
                "severity": "warning",
                "txn_id": txn_id,
                "raw_date_text": raw_date_text,
                "raw_description": raw_description,
                "raw_amount_text": raw_amount_text,
                "record_ids": [r.record_id for r in recs],
                "count": len(recs),
            }
        )

    txn_groups: dict[str, list] = {}
    for rec in statement_records:
        txn = (rec.metadata or {}).get("txn_id")
        if txn:
            txn_groups.setdefault(str(txn), []).append(rec)

    id_collision_groups: list[dict] = []
    for txn_id, recs in txn_groups.items():
        unique_shapes = {
            (
                str(r.raw_date_text or ""),
                str(r.raw_description or "").strip().upper(),
                str(r.raw_amount_text or "").strip(),
            )
            for r in recs
        }
        if len(recs) > 1 and len(unique_shapes) > 1:
            id_collision_groups.append(
                {
                    "duplicate_type": "id_collision",
                    "severity": "high",
                    "txn_id": txn_id,
                    "record_ids": [r.record_id for r in recs],
                    "variants": [
                        {
                            "raw_date_text": shape[0],
                            "raw_description": shape[1],
                            "raw_amount_text": shape[2],
                        }
                        for shape in sorted(unique_shapes)
                    ],
                    "count": len(recs),
                }
            )

    return {
        "exact_duplicate_groups": exact_duplicate_groups,
        "id_collision_groups": id_collision_groups,
        "summary": {
            "exact_duplicate_groups": len(exact_duplicate_groups),
            "exact_duplicate_records": sum(item["count"] for item in exact_duplicate_groups),
            "id_collision_groups": len(id_collision_groups),
            "id_collision_records": sum(item["count"] for item in id_collision_groups),
        },
    }


def ingest(*, project_root: Path, output_dir: Path) -> StageResult:
    output_dir.mkdir(parents=True, exist_ok=True)

    shoebox = project_root / "given_data" / "shoebox"
    statement_pdf = shoebox / "Visa_Statement_Q12025.pdf"
    invoices_xlsx = shoebox / "invoices.xlsx"
    notes_txt = shoebox / "notes.txt"
    receipts_dir = shoebox / "receipts"

    statement_records = parse_card_statement(statement_pdf)
    invoice_records = parse_invoice_spreadsheet(invoices_xlsx)
    note_records = parse_notes(notes_txt)
    receipt_records = parse_receipts_with_ocr(receipts_dir)

    raw_dir = output_dir / "raw"
    generated_at = datetime.now(timezone.utc).isoformat()
    statement_dupes = _detect_statement_duplicates(statement_records)

    dump_json(raw_dir / "statement_raw.json", {"generated_at": generated_at, "records": statement_records})
    dump_json(
        raw_dir / "statement_duplicate_flags.json",
        {"generated_at": generated_at, **statement_dupes},
    )
    dump_json(raw_dir / "invoices_raw.json", {"generated_at": generated_at, "records": invoice_records})
    dump_json(raw_dir / "notes_raw.json", {"generated_at": generated_at, "records": note_records})
    dump_json(raw_dir / "receipts_raw.json", {"generated_at": generated_at, "records": receipt_records})

    total_records = len(statement_records) + len(invoice_records) + len(note_records) + len(receipt_records)
    fallback_attempted_count = sum(
        1 for r in receipt_records if isinstance(r.metadata, dict) and r.metadata.get("fallback_attempted")
    )
    fallback_success_count = sum(
        1 for r in receipt_records if isinstance(r.metadata, dict) and r.metadata.get("fallback_ok")
    )
    summary = {
        "generated_at": generated_at,
        "sources": {
            "statement_records": len(statement_records),
            "invoice_records": len(invoice_records),
            "note_records": len(note_records),
            "receipt_records": len(receipt_records),
        },
        "total_records": total_records,
        "artifacts": {
            "statement": str(raw_dir / "statement_raw.json"),
            "statement_duplicate_flags": str(raw_dir / "statement_duplicate_flags.json"),
            "invoices": str(raw_dir / "invoices_raw.json"),
            "notes": str(raw_dir / "notes_raw.json"),
            "receipts": str(raw_dir / "receipts_raw.json"),
        },
        "data_quality": statement_dupes["summary"],
        "ocr_fallback": {
            "attempted_count": fallback_attempted_count,
            "success_count": fallback_success_count,
            "failed_count": fallback_attempted_count - fallback_success_count,
        },
    }
    dump_json(raw_dir / "ingest_summary.json", summary)

    return StageResult(
        stage_name="ingest",
        ok=True,
        message=f"Parsed {total_records} raw records across 4 sources.",
        artifact_path=raw_dir,
    )


def normalize(*, output_dir: Path) -> StageResult:
    output_dir.mkdir(parents=True, exist_ok=True)

    raw_dir = output_dir / "raw"
    normalized_dir = output_dir / "normalized"

    statement = load_json(raw_dir / "statement_raw.json")["records"]
    invoices = load_json(raw_dir / "invoices_raw.json")["records"]
    receipts = load_json(raw_dir / "receipts_raw.json")["records"]
    notes = load_json(raw_dir / "notes_raw.json")["records"]

    hints = extract_notes_hints(notes, statement_records=statement, invoice_records=invoices)

    normalized_records = []
    dropped_records = []

    for raw in [*statement, *invoices, *receipts]:
        norm = to_normalized_record(raw)
        if norm is None:
            dropped_records.append(raw.get("record_id"))
            continue
        classification, confidence, classifier_meta = classify_record(norm, hints)
        metadata = dict(norm.metadata)
        metadata["classifier"] = classifier_meta
        norm = replace(norm, classification=classification, confidence=confidence, metadata=metadata)
        normalized_records.append(norm)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_records": len(statement) + len(invoices) + len(receipts),
        "normalized_records": len(normalized_records),
        "dropped_records": dropped_records,
        "classifications": {
            "business": sum(1 for r in normalized_records if r.classification == Classification.BUSINESS),
            "personal": sum(1 for r in normalized_records if r.classification == Classification.PERSONAL),
            "unknown": sum(1 for r in normalized_records if r.classification == Classification.UNKNOWN),
            "needs_review": sum(1 for r in normalized_records if r.classification == Classification.NEEDS_REVIEW),
        },
    }

    dump_json(normalized_dir / "normalized_records.json", {"records": normalized_records})
    dump_json(
        normalized_dir / "notes_signals.json",
        {
            "records": [
                {
                    "signal_type": s.signal_type,
                    "note_record_id": s.note_record_id,
                    "line_number": s.line_number,
                    "tag": s.tag,
                    "merchant": s.merchant,
                    "client": s.client,
                    "status": s.status,
                    "date_hint": s.date_hint,
                    "amount_hint": s.amount_hint,
                    "text": s.text,
                }
                for s in hints.note_signals
            ]
        },
    )
    dump_json(
        normalized_dir / "notes_llm_debug.json",
        {
            "enabled": hints.llm_debug is not None,
            "debug": hints.llm_debug,
        },
    )
    dump_json(normalized_dir / "normalize_summary.json", summary)

    return StageResult(
        stage_name="normalize",
        ok=True,
        message=f"Normalized {len(normalized_records)} records.",
        artifact_path=normalized_dir,
    )


def reconcile(*, output_dir: Path) -> StageResult:
    output_dir.mkdir(parents=True, exist_ok=True)

    normalized_dir = output_dir / "normalized"
    reconciled_dir = output_dir / "reconciled"

    normalized_payload = load_json(normalized_dir / "normalized_records.json")
    notes = load_json((output_dir / "raw" / "notes_raw.json"))["records"]
    statement_raw = load_json((output_dir / "raw" / "statement_raw.json"))["records"]
    invoice_raw = load_json((output_dir / "raw" / "invoices_raw.json"))["records"]
    hints = extract_notes_hints(notes, statement_records=statement_raw, invoice_records=invoice_raw)

    # Re-hydrate enough structure for reconciler from stored dict form.
    rehydrated = []
    from datetime import date
    from decimal import Decimal
    from rpg_backend.models.core import MoneyAmount, MoneyDirection, NormalizedRecord, Provenance, SourceType

    for item in normalized_payload["records"]:
        rehydrated.append(
            NormalizedRecord(
                record_id=item["record_id"],
                event_date=date.fromisoformat(item["event_date"]),
                description=item["description"],
                amount=MoneyAmount(currency=item["amount"]["currency"], value=Decimal(item["amount"]["value"])),
                direction=MoneyDirection(item["direction"]),
                classification=Classification(item["classification"]),
                confidence=float(item["confidence"]),
                provenance=Provenance(
                    source_type=SourceType(item["provenance"]["source_type"]),
                    source_file=item["provenance"]["source_file"],
                    source_record_id=item["provenance"].get("source_record_id"),
                ),
                metadata=item.get("metadata") or {},
            )
        )

    result = reconcile_records(
        rehydrated,
        hints.expected_refund_merchants,
        note_signals=hints.note_signals,
    )

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "matched_receipts": len(result.matched_receipts),
        "expected_refunds_found": len(result.expected_refunds_found),
        "expected_refunds_missing": result.expected_refunds_missing,
        "outstanding_invoices": len(result.outstanding_invoices),
        "duplicate_candidates": len(result.duplicate_candidates),
        "note_assertions": len(result.note_assertions),
        "verification_results": len(result.verification_results),
    }

    dump_json(
        reconciled_dir / "reconcile_output.json",
        {
            "matched_receipts": result.matched_receipts,
            "expected_refunds_found": result.expected_refunds_found,
            "expected_refunds_missing": result.expected_refunds_missing,
            "outstanding_invoices": result.outstanding_invoices,
            "duplicate_candidates": result.duplicate_candidates,
            "note_assertions": result.note_assertions,
            "verification_results": result.verification_results,
        },
    )
    dump_json(reconciled_dir / "reconcile_summary.json", summary)

    return StageResult(
        stage_name="reconcile",
        ok=True,
        message="Reconciliation complete.",
        artifact_path=reconciled_dir,
    )


def report(*, output_dir: Path) -> StageResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    return StageResult(
        stage_name="report",
        ok=True,
        message="Scaffold stage complete. Reporting output to be implemented.",
        artifact_path=output_dir,
    )

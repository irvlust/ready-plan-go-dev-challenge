from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from decimal import Decimal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from rpg_backend.config.paths import ProjectPaths
from rpg_backend.utils.io import load_json


ARTIFACT_FILES = {
    "raw": [
        "statement_raw.json",
        "statement_duplicate_flags.json",
        "invoices_raw.json",
        "notes_raw.json",
        "receipts_raw.json",
        "ingest_summary.json",
    ],
    "normalized": [
        "normalized_records.json",
        "notes_signals.json",
        "notes_llm_debug.json",
        "normalize_summary.json",
    ],
    "reconciled": [
        "reconcile_output.json",
        "reconcile_summary.json",
    ],
}

DRILLDOWN_IDS = {
    "potential_business_expense_total": "potential_business_expense_total",
    "personal_expense_total": "personal_expense_total",
    "outstanding_invoices": "outstanding_invoices",
    "statement_exact_duplicate_groups": "statement_exact_duplicate_groups",
    "statement_id_collision_groups": "statement_id_collision_groups",
    "notes_assertions_verified": "notes_assertions_verified",
    "unresolved_receipts": "unresolved_receipts",
}


def _resolve_project_root() -> Path:
    env_root = os.getenv("RPG_PROJECT_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    cwd = Path.cwd().resolve()
    if cwd.name == "backend":
        return cwd.parent
    return cwd


def create_app() -> FastAPI:
    app = FastAPI(title="RPG Artifacts API", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/manifest")
    def manifest() -> dict:
        root = _resolve_project_root()
        paths = ProjectPaths.from_project_root(root)
        return {
            "project_root": str(paths.project_root),
            "artifacts_root": str(paths.output_dir),
            "files": ARTIFACT_FILES,
        }

    @app.get("/api/artifacts/{section}/{filename}")
    def read_artifact(section: str, filename: str) -> dict:
        if section not in ARTIFACT_FILES:
            raise HTTPException(status_code=404, detail=f"Unknown section: {section}")
        if filename not in ARTIFACT_FILES[section]:
            raise HTTPException(status_code=404, detail=f"Unknown artifact file: {filename}")

        root = _resolve_project_root()
        paths = ProjectPaths.from_project_root(root)
        artifact_path = paths.output_dir / section / filename
        if not artifact_path.exists():
            raise HTTPException(status_code=404, detail=f"Artifact not found: {artifact_path}")
        return load_json(artifact_path)

    @app.get("/api/overview")
    def overview() -> dict:
        root = _resolve_project_root()
        paths = ProjectPaths.from_project_root(root)

        ingest = load_json(paths.output_dir / "raw" / "ingest_summary.json")
        normalize = load_json(paths.output_dir / "normalized" / "normalize_summary.json")
        reconcile = load_json(paths.output_dir / "reconciled" / "reconcile_summary.json")

        return {
            "ingest_summary": ingest,
            "normalize_summary": normalize,
            "reconcile_summary": reconcile,
        }

    @app.get("/api/final-summary")
    def final_summary() -> dict:
        root = _resolve_project_root()
        paths = ProjectPaths.from_project_root(root)

        normalized = load_json(paths.output_dir / "normalized" / "normalized_records.json")["records"]
        reconcile_output = load_json(paths.output_dir / "reconciled" / "reconcile_output.json")
        reconcile_summary = load_json(paths.output_dir / "reconciled" / "reconcile_summary.json")
        ingest_summary = load_json(paths.output_dir / "raw" / "ingest_summary.json")
        dupe_flags = load_json(paths.output_dir / "raw" / "statement_duplicate_flags.json")

        business_expense_total = Decimal("0")
        potential_business_expense_total = Decimal("0")
        personal_expense_total = Decimal("0")
        income_total = Decimal("0")
        refund_total = Decimal("0")

        for rec in normalized:
            direction = rec.get("direction")
            classification = rec.get("classification")
            amount = Decimal(str(rec["amount"]["value"]))
            abs_amount = abs(amount)

            if direction == "income":
                income_total += abs_amount
            elif direction == "refund":
                refund_total += abs_amount
            elif classification == "business":
                business_expense_total += abs_amount
            elif classification == "needs_review":
                potential_business_expense_total += abs_amount
            elif classification == "personal":
                personal_expense_total += abs_amount

        business_expense_total_including_receipts = business_expense_total + potential_business_expense_total

        verification_results = reconcile_output.get("verification_results", [])
        vr_match_count = sum(1 for row in verification_results if row.get("result") == "match")
        vr_total_count = len(verification_results)

        outstanding_invoices = reconcile_output.get("outstanding_invoices", [])
        outstanding_total = sum(Decimal(str(row.get("amount", "0"))) for row in outstanding_invoices)
        raw_receipts = load_json(paths.output_dir / "raw" / "receipts_raw.json").get("records", [])
        unresolved_receipts = [
            r
            for r in raw_receipts
            if not r.get("raw_amount_text")
        ]
        exact_duplicate_groups = dupe_flags.get("exact_duplicate_groups", [])
        id_collision_groups = dupe_flags.get("id_collision_groups", [])
        review_norm_records = [
            r for r in normalized if r.get("classification") == "needs_review" and r.get("direction") == "expense"
        ]
        personal_norm_records = [
            r for r in normalized if r.get("classification") == "personal" and r.get("direction") == "expense"
        ]
        verification_review_rows = [r for r in verification_results if r.get("result") != "match"]

        summary_rows = [
            {"metric": "Total Records Parsed", "value": ingest_summary.get("total_records"), "status": "ok"},
            {
                "metric": "Business Expense Total (CAD)",
                "value": f"{business_expense_total_including_receipts:.2f}",
                "status": "ok",
            },
            {
                "metric": "Business Expense Receipts Total (CAD)",
                "value": f"{potential_business_expense_total:.2f}",
                "status": "review",
                "drilldown_id": DRILLDOWN_IDS["potential_business_expense_total"],
                "review_count": len(review_norm_records),
            },
            {
                "metric": "Personal Expense Total (CAD)",
                "value": f"{personal_expense_total:.2f}",
                "status": "review",
                "drilldown_id": DRILLDOWN_IDS["personal_expense_total"],
                "review_count": len(personal_norm_records),
            },
            {"metric": "Invoice Income Total (CAD)", "value": f"{income_total:.2f}", "status": "ok"},
            {"metric": "Refunds Detected (CAD)", "value": f"{refund_total:.2f}", "status": "ok"},
            {
                "metric": "Outstanding Invoices (CAD)",
                "value": f"{outstanding_total:.2f}",
                "status": "review" if outstanding_invoices else "ok",
                "drilldown_id": DRILLDOWN_IDS["outstanding_invoices"],
                "review_count": len(outstanding_invoices),
            },
            {
                "metric": "Unresolved Receipts (OCR/Parsing)",
                "value": len(unresolved_receipts),
                "status": "review" if unresolved_receipts else "ok",
                "drilldown_id": DRILLDOWN_IDS["unresolved_receipts"],
                "review_count": len(unresolved_receipts),
            },
            {
                "metric": "Expected Refunds Missing",
                "value": len(reconcile_output.get('expected_refunds_missing', [])),
                "status": "review" if reconcile_output.get("expected_refunds_missing") else "ok",
            },
            {
                "metric": "Statement Exact Duplicate Groups",
                "value": dupe_flags.get("summary", {}).get("exact_duplicate_groups", 0),
                "status": "review" if dupe_flags.get("summary", {}).get("exact_duplicate_groups", 0) else "ok",
                "drilldown_id": DRILLDOWN_IDS["statement_exact_duplicate_groups"],
                "review_count": len(exact_duplicate_groups),
            },
            {
                "metric": "Statement ID Collision Groups",
                "value": dupe_flags.get("summary", {}).get("id_collision_groups", 0),
                "status": "review" if dupe_flags.get("summary", {}).get("id_collision_groups", 0) else "ok",
                "drilldown_id": DRILLDOWN_IDS["statement_id_collision_groups"],
                "review_count": len(id_collision_groups),
            },
            {
                "metric": "Notes Assertions Verified",
                "value": f"{vr_match_count} / {vr_total_count}",
                "status": "ok" if vr_match_count == vr_total_count else "review",
                "drilldown_id": DRILLDOWN_IDS["notes_assertions_verified"],
                "review_count": len(verification_review_rows),
            },
        ]

        return {
            "title": "Freelancer Financial Summary (Q1 2025)",
            "generated_at": reconcile_summary.get("generated_at"),
            "rows": summary_rows,
            "notes": [
                "Conservative classification mode in use.",
                "Potential duplicates are preserved and flagged, not auto-deduplicated (left in Business Expense Total).",
                "Business Expense Total includes Business Expense Receipts",
                "Invoice income total includes unpaid invoices.",
                "Policy: unresolved receipts are those with missing OCR/parsing financial fields and are flagged for review.",
            ],
        }

    @app.get("/api/final-summary/drilldown/{drilldown_id}")
    def final_summary_drilldown(drilldown_id: str) -> dict:
        root = _resolve_project_root()
        paths = ProjectPaths.from_project_root(root)
        normalized = load_json(paths.output_dir / "normalized" / "normalized_records.json")["records"]
        reconcile_output = load_json(paths.output_dir / "reconciled" / "reconcile_output.json")
        dupe_flags = load_json(paths.output_dir / "raw" / "statement_duplicate_flags.json")

        if drilldown_id == DRILLDOWN_IDS["potential_business_expense_total"]:
            records = [r for r in normalized if r.get("classification") == "needs_review" and r.get("direction") == "expense"]
            total = sum(abs(Decimal(str(r["amount"]["value"]))) for r in records)
            return {
                "drilldown_id": drilldown_id,
                "metric": "Business Expense Receipts Total (CAD)",
                "count": len(records),
                "total": f"{total:.2f}",
                "records": records,
            }

        if drilldown_id == DRILLDOWN_IDS["personal_expense_total"]:
            records = [r for r in normalized if r.get("classification") == "personal" and r.get("direction") == "expense"]
            total = sum(abs(Decimal(str(r["amount"]["value"]))) for r in records)
            return {
                "drilldown_id": drilldown_id,
                "metric": "Personal Expense Total (CAD)",
                "count": len(records),
                "total": f"{total:.2f}",
                "records": records,
            }

        if drilldown_id == DRILLDOWN_IDS["outstanding_invoices"]:
            records = reconcile_output.get("outstanding_invoices", [])
            total = sum(Decimal(str(r.get("amount", "0"))) for r in records)
            return {
                "drilldown_id": drilldown_id,
                "metric": "Outstanding Invoices",
                "count": len(records),
                "total": f"{total:.2f}",
                "records": records,
            }

        if drilldown_id == DRILLDOWN_IDS["statement_exact_duplicate_groups"]:
            records = dupe_flags.get("exact_duplicate_groups", [])
            return {
                "drilldown_id": drilldown_id,
                "metric": "Statement Exact Duplicate Groups",
                "count": len(records),
                "records": records,
            }

        if drilldown_id == DRILLDOWN_IDS["statement_id_collision_groups"]:
            records = dupe_flags.get("id_collision_groups", [])
            return {
                "drilldown_id": drilldown_id,
                "metric": "Statement ID Collision Groups",
                "count": len(records),
                "records": records,
            }

        if drilldown_id == DRILLDOWN_IDS["notes_assertions_verified"]:
            records = [r for r in reconcile_output.get("verification_results", []) if r.get("result") != "match"]
            return {
                "drilldown_id": drilldown_id,
                "metric": "Notes Assertions Not Matched",
                "count": len(records),
                "records": records,
            }

        if drilldown_id == DRILLDOWN_IDS["unresolved_receipts"]:
            raw_receipts = load_json(paths.output_dir / "raw" / "receipts_raw.json").get("records", [])
            records = [r for r in raw_receipts if not r.get("raw_amount_text")]
            return {
                "drilldown_id": drilldown_id,
                "metric": "Unresolved Receipts (OCR/Parsing)",
                "count": len(records),
                "records": records,
            }

        raise HTTPException(status_code=404, detail=f"Unknown drilldown_id: {drilldown_id}")

    @app.post("/api/run-all")
    def run_all_pipeline() -> dict:
        # Execute exactly: uv run rpg --project-root .. run-all (from backend/).
        backend_dir = Path(__file__).resolve().parents[2]
        cmd = ["uv", "run", "rpg", "--project-root", "..", "run-all"]
        started = time.time()
        completed = subprocess.run(
            cmd,
            cwd=backend_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        elapsed_ms = int((time.time() - started) * 1000)
        return {
            "ok": completed.returncode == 0,
            "command": " ".join(cmd),
            "cwd": str(backend_dir),
            "returncode": completed.returncode,
            "elapsed_ms": elapsed_ms,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
        }

    return app


app = create_app()

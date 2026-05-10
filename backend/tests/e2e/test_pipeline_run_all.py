from pathlib import Path

from rpg_backend.pipeline import stages
from rpg_backend.utils.io import load_json


def test_run_all_pipeline_writes_expected_artifacts(tmp_path: Path):
    project_root = Path(__file__).resolve().parents[3]
    output_dir = tmp_path / "artifacts"

    ingest_result = stages.ingest(project_root=project_root, output_dir=output_dir)
    normalize_result = stages.normalize(output_dir=output_dir)
    reconcile_result = stages.reconcile(output_dir=output_dir)

    assert ingest_result.ok
    assert normalize_result.ok
    assert reconcile_result.ok

    dupes = load_json(output_dir / "raw" / "statement_duplicate_flags.json")
    assert dupes["summary"]["exact_duplicate_groups"] >= 1

    ingest_summary = load_json(output_dir / "raw" / "ingest_summary.json")
    assert "ocr_fallback" in ingest_summary
    assert set(ingest_summary["ocr_fallback"]) == {"attempted_count", "success_count", "failed_count"}

    reconciled = load_json(output_dir / "reconciled" / "reconcile_output.json")
    assert "verification_results" in reconciled
    assert any(item["signal_type"] == "refund_assertion" for item in reconciled["verification_results"])

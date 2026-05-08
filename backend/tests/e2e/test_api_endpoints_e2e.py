from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rpg_backend.api_app import create_app
from rpg_backend.pipeline import stages


def test_api_endpoints_e2e(monkeypatch):
    project_root = Path(__file__).resolve().parents[3]
    output_dir = project_root / "artifacts"

    # Ensure artifacts exist and are current for endpoint validation.
    ingest = stages.ingest(project_root=project_root, output_dir=output_dir)
    normalize = stages.normalize(output_dir=output_dir)
    reconcile = stages.reconcile(output_dir=output_dir)
    assert ingest.ok and normalize.ok and reconcile.ok

    monkeypatch.setenv("RPG_PROJECT_ROOT", str(project_root))
    app = create_app()
    client = TestClient(app)

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

    r = client.get("/api/manifest")
    assert r.status_code == 200
    manifest = r.json()
    assert "files" in manifest
    assert "raw" in manifest["files"]

    r = client.get("/api/overview")
    assert r.status_code == 200
    overview = r.json()
    assert "ingest_summary" in overview
    assert "normalize_summary" in overview
    assert "reconcile_summary" in overview

    r = client.get("/api/final-summary")
    assert r.status_code == 200
    final_summary = r.json()
    assert "rows" in final_summary
    assert any(row["metric"] == "Business Expense Total (CAD)" for row in final_summary["rows"])

    # Validate one artifact fetch endpoint.
    r = client.get("/api/artifacts/raw/statement_duplicate_flags.json")
    assert r.status_code == 200
    duplicate_flags = r.json()
    assert "summary" in duplicate_flags

    # Validate review drilldown endpoint for one known metric.
    r = client.get("/api/final-summary/drilldown/potential_business_expense_total")
    assert r.status_code == 200
    drilldown = r.json()
    assert drilldown["drilldown_id"] == "potential_business_expense_total"
    assert "records" in drilldown
    assert "count" in drilldown

from __future__ import annotations

from pathlib import Path

import pytest

from rpg_backend import api_app


def _endpoint(app, path: str, method: str):
    method = method.upper()
    for route in app.router.routes:
        if getattr(route, "path", None) == path and method in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"Route not found: {method} {path}")


@pytest.fixture
def configured_app(monkeypatch):
    project_root = Path(__file__).resolve().parents[3]
    monkeypatch.setenv("RPG_PROJECT_ROOT", str(project_root))
    return api_app.create_app()


def test_health_endpoint(configured_app):
    fn = _endpoint(configured_app, "/api/health", "GET")
    payload = fn()
    assert payload == {"ok": True}


def test_manifest_endpoint(configured_app):
    fn = _endpoint(configured_app, "/api/manifest", "GET")
    payload = fn()
    assert "files" in payload
    assert "raw" in payload["files"]
    assert "normalized" in payload["files"]
    assert "reconciled" in payload["files"]


def test_read_artifact_endpoint_returns_json(configured_app):
    fn = _endpoint(configured_app, "/api/artifacts/{section}/{filename}", "GET")
    payload = fn("raw", "ingest_summary.json")
    assert "total_records" in payload
    assert "sources" in payload


def test_read_artifact_endpoint_rejects_unknown(configured_app):
    fn = _endpoint(configured_app, "/api/artifacts/{section}/{filename}", "GET")
    with pytest.raises(Exception):
        fn("unknown", "foo.json")


def test_overview_and_final_summary_endpoints(configured_app):
    overview_fn = _endpoint(configured_app, "/api/overview", "GET")
    final_fn = _endpoint(configured_app, "/api/final-summary", "GET")

    overview = overview_fn()
    final_summary = final_fn()

    assert "ingest_summary" in overview
    assert "normalize_summary" in overview
    assert "reconcile_summary" in overview

    assert "rows" in final_summary
    assert len(final_summary["rows"]) > 0
    assert any(row["metric"] == "Business Expense Total (CAD)" for row in final_summary["rows"])


def test_final_summary_drilldown_endpoint(configured_app):
    drilldown_fn = _endpoint(configured_app, "/api/final-summary/drilldown/{drilldown_id}", "GET")
    payload = drilldown_fn("potential_business_expense_total")
    assert payload["drilldown_id"] == "potential_business_expense_total"
    assert "records" in payload
    assert "count" in payload


def test_run_all_pipeline_endpoint_uses_subprocess(monkeypatch, configured_app):
    class DummyCompleted:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(*args, **kwargs):
        return DummyCompleted()

    ticks = iter([100.0, 100.2])
    monkeypatch.setattr(api_app.subprocess, "run", fake_run)
    monkeypatch.setattr(api_app.time, "time", lambda: next(ticks))

    fn = _endpoint(configured_app, "/api/run-all", "POST")
    payload = fn()
    assert payload["ok"] is True
    assert payload["returncode"] == 0
    assert payload["stdout"] == "ok"
    assert payload["elapsed_ms"] == 200
    assert "uv run rpg --project-root .. run-all" in payload["command"]

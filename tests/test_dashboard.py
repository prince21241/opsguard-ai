"""Dashboard tests use saved reports and loopback HTTP; no external services."""

import json
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from opsguard_dashboard.catalog import ReportCatalog
from opsguard_dashboard.server import make_server
from opsguard_eval.io import load_jsonl, write_report
from opsguard_eval.models import Document, EvaluationReport, GoldenExample, Prediction
from opsguard_incidents.engine import compare_runs
from opsguard_incidents.models import IncidentPolicy

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def workspace(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    for scenario in ("healthy", "broken"):
        folder = reports / scenario
        folder.mkdir()
        (folder / "report.json").write_bytes((ROOT / f"reports/{scenario}.json").read_bytes())
        (folder / "predictions.jsonl").write_bytes(
            (ROOT / f"data/predictions/{scenario}.jsonl").read_bytes()
        )
    golden = load_jsonl(ROOT / "data/golden/v1/questions.jsonl", GoldenExample)
    docs = load_jsonl(ROOT / "data/documents/v1/documents.jsonl", Document)
    before = EvaluationReport.model_validate_json((reports / "healthy/report.json").read_bytes())
    after = EvaluationReport.model_validate_json((reports / "broken/report.json").read_bytes())
    policy = IncidentPolicy.model_validate_json((ROOT / "configs/incidents.json").read_bytes())
    comparison = compare_runs(
        before,
        after,
        policy,
        golden,
        docs,
        load_jsonl(reports / "healthy/predictions.jsonl", Prediction),
        load_jsonl(reports / "broken/predictions.jsonl", Prediction),
    )
    write_report(reports / "regression/comparison.json", comparison)
    return reports


def catalog(root):
    return ReportCatalog(root, ROOT / "data/golden/v1/questions.jsonl")


def test_discovers_reports_and_enriched_incident(workspace):
    store = catalog(workspace)
    assert len(store.payload["runs"]) == 2
    assert len(store.payload["comparisons"]) == 1
    assert not store.payload["issues"]
    incident = store.payload["comparisons"][0]
    detail = store.detail(incident["id"], "comparison")
    question = detail["report"]["affected_questions"][0]
    assert question["question_id"] == "q001"
    assert question["baseline"]["answer"] == "Applicants must be at least 21 years old."
    expected = next(e for e in question["current"]["evidence"] if e["expected"])
    assert expected["retrieved"] is False
    assert expected["cited"] is False


def test_verified_predictions_and_missing_predictions(workspace):
    store = catalog(workspace)
    run = next(r for r in store.payload["runs"] if r["passed"])
    detail = store.detail(run["id"], "run")
    assert detail["questions"][0]["prediction"]["question_id"] == "q001"
    (workspace / "healthy/predictions.jsonl").unlink()
    detail = store.detail(run["id"], "run")
    assert detail["questions"][0]["prediction"] is None
    assert "unavailable" in detail["prediction_note"]


def test_wrong_predictions_are_not_displayed(workspace):
    (workspace / "healthy/predictions.jsonl").write_bytes(
        (workspace / "broken/predictions.jsonl").read_bytes()
    )
    store = catalog(workspace)
    run = next(r for r in store.payload["runs"] if r["passed"])
    detail = store.detail(run["id"], "run")
    assert all(q["prediction"] is None for q in detail["questions"])
    assert "could not be verified" in detail["prediction_note"]


def test_invalid_later_file_does_not_remove_valid_report(workspace):
    (workspace / "zzz-invalid.json").write_text('{"aggregate_scores": {}}')
    (workspace / "zzz-broken.json").write_text("not JSON")
    store = catalog(workspace)
    assert len(store.payload["runs"]) == 2
    assert len(store.payload["comparisons"]) == 1
    assert len(store.payload["issues"]) == 1
    # Unknown valid JSON is ignored; identified invalid evaluation schemas are flagged.
    (workspace / "zzz-invalid.json").write_text(
        '{"aggregate_scores": {}, "total_evaluated_questions": 1}'
    )
    assert len(store.refresh()["issues"]) == 2
    assert len(store.entries) == 3


def test_empty_workspace_and_refresh(tmp_path):
    root = tmp_path / "missing"
    store = catalog(root)
    assert store.payload["runs"] == []
    root.mkdir()
    (root / "report.json").write_bytes((ROOT / "reports/healthy.json").read_bytes())
    assert len(store.refresh()["runs"]) == 1
    assert store.detail("unknown", "run") is None


def test_inconsistent_report_is_skipped(workspace):
    path = workspace / "healthy/report.json"
    data = json.loads(path.read_text())
    data["aggregate_scores"]["retrieval_recall"] = 0.2
    path.write_text(json.dumps(data))
    store = catalog(workspace)
    assert len(store.payload["runs"]) == 1
    assert any(i["file"] == "healthy/report.json" for i in store.payload["issues"])


def test_hidden_and_nonreport_json_are_not_exposed(workspace):
    (workspace / ".secret.json").write_bytes((ROOT / "reports/healthy.json").read_bytes())
    (workspace / "manifest.json").write_text('{"private_value":"test-secret"}')
    store = catalog(workspace)
    payload = json.dumps(store.payload)
    assert "test-secret" not in payload
    assert ".secret" not in payload
    assert len(store.payload["runs"]) == 2


def test_symlink_escape_is_not_read(workspace, tmp_path):
    external = tmp_path / "outside.json"
    external.write_bytes((ROOT / "reports/healthy.json").read_bytes())
    try:
        (workspace / "escaped.json").symlink_to(external)
    except OSError:
        pytest.skip("symlink creation requires Windows developer mode or privileges")
    store = catalog(workspace)
    assert len(store.payload["runs"]) == 2
    with pytest.raises(ValueError):
        store.read(external)


@pytest.fixture
def http_server(workspace):
    server = make_server(catalog(workspace), 0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def request(server, path, method="GET", headers=None):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


def test_http_assets_catalog_and_download(http_server):
    assert http_server.server_address[0] == "127.0.0.1"
    status, headers, body = request(http_server, "/")
    assert status == 200 and b"OpsGuard" in body
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    for path in ("/app.js", "/style.css"):
        assert request(http_server, path)[0] == 200
    status, _, body = request(http_server, "/api/catalog")
    assert status == 200
    payload = json.loads(body)
    item_id = payload["comparisons"][0]["id"]
    status, _, body = request(http_server, f"/api/comparisons/{item_id}")
    assert status == 200 and json.loads(body)["report"]["incident"]
    status, headers, body = request(http_server, f"/api/comparisons/{item_id}/download")
    assert status == 200
    assert "attachment;" in headers["Content-Disposition"]
    assert json.loads(body)["incident"]["status"] == "open"
    assert request(http_server, f"/api/runs/{item_id}")[0] == 404


@pytest.mark.parametrize(
    "path",
    [
        "/.env",
        "/../.env",
        "/%2e%2e/.env",
        "/pyproject.toml",
        "/api/runs/unknown",
        "/api/comparisons/unknown/download",
    ],
)
def test_http_does_not_serve_workspace_files(http_server, path):
    assert request(http_server, path)[0] == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_http_is_read_only(http_server, method):
    assert request(http_server, "/api/catalog", method)[0] == 405


def test_reject_foreign_host_and_origin(http_server):
    assert request(http_server, "/api/catalog", headers={"Host": "attacker.example"})[0] == 403
    assert (
        request(http_server, "/api/catalog", headers={"Origin": "https://attacker.example"})[0]
        == 403
    )


@pytest.mark.parametrize("status", ["running", "failed"])
def test_incomplete_manifest_is_not_shown(workspace, status):
    report = json.loads((workspace / "healthy/report.json").read_text())
    (workspace / "healthy/manifest.json").write_text(
        json.dumps(
            {
                "run_id": report["run_id"],
                "status": status,
            }
        )
    )
    store = catalog(workspace)
    assert len(store.payload["runs"]) == 1
    assert len(store.payload["issues"]) == 1


def test_oversized_json_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr("opsguard_dashboard.catalog.MAX_BYTES", 100)
    (tmp_path / "huge.json").write_text(" " * 101)
    store = catalog(tmp_path)
    assert not store.payload["runs"]
    assert len(store.payload["issues"]) == 1


def test_nonfinite_comparison_is_skipped(workspace):
    path = workspace / "regression/comparison.json"
    data = json.loads(path.read_text())
    data["metric_changes"]["retrieval_recall"]["delta"] = float("nan")
    path.write_text(json.dumps(data))
    store = catalog(workspace)
    assert not store.payload["comparisons"]
    assert len(store.payload["issues"]) == 1

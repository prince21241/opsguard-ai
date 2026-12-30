"""The portfolio demo is reproducible, isolated, and never invokes a model."""

import json
from pathlib import Path
from urllib.request import OpenerDirector

import pytest

from opsguard_dashboard.catalog import ReportCatalog
from opsguard_dashboard.showcase import main, prepare_showcase

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("portfolio demo must not make network requests")

    monkeypatch.setattr(OpenerDirector, "open", deny)


def test_showcase_creates_measured_reports_and_verified_predictions(tmp_path):
    output = tmp_path / "showcase"
    summary = prepare_showcase(ROOT, output)
    assert summary["synthetic"] is True
    assert summary["generation_performed"] is False
    assert summary["evaluation_runs"] == 4
    assert summary["affected_questions"] == 30
    catalog = ReportCatalog(output, ROOT / "data/golden/v1/questions.jsonl")
    assert catalog.payload["showcase"] is True
    assert len(catalog.payload["runs"]) == 4
    assert len(catalog.payload["comparisons"]) == 2
    assert sum(r["passed"] for r in catalog.payload["runs"]) == 2
    assert sum(bool(c["incident_id"]) for c in catalog.payload["comparisons"]) == 1
    assert not catalog.payload["issues"]
    full = next(r for r in catalog.payload["runs"] if r["type"] == "full" and r["passed"])
    assert catalog.detail(full["id"], "run")["questions"][0]["prediction"]


def test_showcase_never_replaces_existing_output(tmp_path):
    marker = tmp_path / "preserve.txt"
    marker.write_text("keep")
    with pytest.raises(FileExistsError):
        prepare_showcase(ROOT, tmp_path)
    assert marker.read_text() == "keep"
    assert not (tmp_path / "showcase.json").exists()


def test_prepare_only_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    output = tmp_path / "demo"
    assert main(["--prepare-only", "--output-dir", str(output)]) == 0
    event = json.loads(capsys.readouterr().out)
    assert event["event"] == "showcase_ready"
    assert event["generation_performed"] is False


def test_invalid_project_does_not_leave_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "missing"
    assert main(["--prepare-only", "--output-dir", str(output)]) == 2
    assert not output.exists()

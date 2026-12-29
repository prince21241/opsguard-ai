"""Offline tests for run comparison, incident triggers, and investigation evidence."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from opsguard_eval.engine import evaluate
from opsguard_eval.io import load_config, load_jsonl, write_report
from opsguard_eval.models import Document, EvaluationReport, GoldenExample, Metrics, Prediction
from opsguard_incidents.cli import main, validate_manifest
from opsguard_incidents.engine import compare_runs
from opsguard_incidents.models import IncidentPolicy
from opsguard_incidents.render import cell, render_markdown

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def inputs():
    golden = load_jsonl(ROOT / "data/golden/v1/questions.jsonl", GoldenExample)
    documents = load_jsonl(ROOT / "data/documents/v1/documents.jsonl", Document)
    healthy = load_jsonl(ROOT / "data/predictions/healthy.jsonl", Prediction)
    broken = load_jsonl(ROOT / "data/predictions/broken.jsonl", Prediction)
    quality = load_config(ROOT / "configs/default.json")
    policy = IncidentPolicy.model_validate_json((ROOT / "configs/incidents.json").read_text())
    return golden, documents, healthy, broken, quality, policy


def comparison(inputs, before="healthy", after="broken", predictions=True, policy=None):
    golden, documents, healthy, broken, quality, default_policy = inputs
    predictions_by_name = {"healthy": healthy, "broken": broken}
    left, right = predictions_by_name[before], predictions_by_name[after]
    return compare_runs(
        evaluate(golden, left, quality),
        evaluate(golden, right, quality),
        policy or default_policy,
        golden,
        documents,
        left if predictions else None,
        right if predictions else None,
    )


def test_detects_regression_and_explains_evidence(inputs):
    result = comparison(inputs)
    assert result.incident
    assert len(result.incident.triggers) == 8
    assert len(result.affected_questions) == 30
    assert result.incident.affected_question_ids == [q.question_id for q in inputs[0]]
    recall = result.metric_changes["retrieval_recall"]
    assert recall.delta == -1.0
    assert recall.drop == 1.0
    assert not result.metric_changes["answer_exact_match"].monitored
    question = result.affected_questions[0]
    assert question.baseline.answer == inputs[2][0].answer
    assert question.current.answer == inputs[3][0].answer
    expected = next(c for c in question.current.evidence if c.chunk_id == "eligibility-01")
    assert expected.expected and not expected.retrieved and not expected.cited
    assert expected.text == "Applicants must be at least 21 years old."
    unknown = next(c for c in question.baseline.evidence if c.chunk_id == "unrelated-chunk")
    assert unknown.text is None and unknown.document_id is None
    assert unknown.retrieved and not unknown.expected


@pytest.mark.parametrize("before,after", [("healthy", "healthy"), ("broken", "healthy")])
def test_no_incident_for_stability_or_improvement(inputs, before, after):
    result = comparison(inputs, before, after)
    assert result.incident is None
    assert result.affected_questions == []


def test_existing_threshold_failure_still_triggers(inputs):
    result = comparison(inputs, "broken", "broken")
    assert result.incident
    assert all(t.reason == "threshold_breach" for t in result.incident.triggers)
    policy = inputs[5].model_copy(update={"trigger_on_threshold_failure": False})
    assert comparison(inputs, "broken", "broken", policy=policy).incident is None


def test_missing_predictions_remain_unknown(inputs):
    result = comparison(inputs, predictions=False)
    question = result.affected_questions[0]
    assert question.current.answer is None
    assert not question.current.prediction_available
    assert all(e.retrieved is None and e.cited is None for e in question.current.evidence)
    assert any("unavailable" in hint for hint in result.incident.investigation_hints)


def test_drop_boundary_and_diagnostic_metric_selection(inputs):
    golden, documents, healthy, broken, quality, policy = inputs
    allowed = policy.max_allowed_drop.model_copy(update={k: 1.0 for k in Metrics.model_fields})
    tolerant = policy.model_copy(
        update={"max_allowed_drop": allowed, "trigger_on_threshold_failure": False}
    )
    assert comparison(inputs, policy=tolerant).incident is None
    below = tolerant.model_copy(
        update={"max_allowed_drop": allowed.model_copy(update={"retrieval_recall": 0.999})}
    )
    assert len(comparison(inputs, policy=below).incident.triggers) == 1
    exact_only = policy.model_copy(update={"monitored_metrics": ["answer_exact_match"]})
    result = comparison(inputs, policy=exact_only)
    assert {t.metric for t in result.incident.triggers} == {"answer_exact_match"}


def test_threshold_equality_is_not_breach(inputs):
    golden, documents, healthy, _, quality, policy = inputs
    baseline = evaluate(golden, healthy, quality)
    relaxed = quality.model_copy(update={"thresholds": baseline.aggregate_scores})
    report = evaluate(golden, healthy, relaxed)
    result = compare_runs(report, report, policy, golden, documents, healthy, healthy)
    assert result.incident is None


@pytest.mark.parametrize(
    "mutation",
    [
        "version",
        "total",
        "duplicate",
        "aggregate",
        "gate",
        "overall",
        "question",
        "failures",
        "threshold_keys",
        "naive",
    ],
)
def test_inconsistent_reports_are_errors(inputs, mutation):
    golden, documents, healthy, broken, quality, policy = inputs
    baseline = evaluate(golden, healthy, quality)
    current = evaluate(golden, broken, quality)
    if mutation == "version":
        current.dataset_version = "v2"
    elif mutation == "total":
        current.total_evaluated_questions += 1
    elif mutation == "duplicate":
        current.per_question_scores[1] = current.per_question_scores[0]
    elif mutation == "aggregate":
        current.aggregate_scores.retrieval_recall = 0.2
    elif mutation == "gate":
        current.threshold_results["retrieval_recall"].actual = 0.3
    elif mutation == "overall":
        current.passed = True
    elif mutation == "question":
        current.per_question_scores[0].passed = True
    elif mutation == "failures":
        current.failed_question_ids = []
    elif mutation == "threshold_keys":
        del current.threshold_results["citation_grounding"]
    else:
        current.timestamp = current.timestamp.replace(tzinfo=None)
    with pytest.raises(ValueError):
        compare_runs(baseline, current, policy, golden, documents)


def test_incompatible_thresholds_and_predictions(inputs):
    golden, documents, healthy, broken, quality, policy = inputs
    baseline = evaluate(golden, healthy, quality)
    alternative = quality.model_copy(
        update={"thresholds": quality.thresholds.model_copy(update={"retrieval_recall": 0.5})}
    )
    with pytest.raises(ValueError, match="thresholds differ"):
        compare_runs(baseline, evaluate(golden, broken, alternative), policy, golden, documents)
    current = evaluate(golden, broken, quality)
    with pytest.raises(ValueError, match="reproduce"):
        compare_runs(baseline, current, policy, golden, documents, healthy, healthy)


@pytest.mark.parametrize(
    "key,value",
    [
        ("monitored_metrics", []),
        ("monitored_metrics", ["not-a-metric"]),
        ("monitored_metrics", ["retrieval_recall", "retrieval_recall"]),
    ],
)
def test_policy_validation(inputs, key, value):
    data = inputs[5].model_dump()
    data[key] = value
    with pytest.raises(ValidationError):
        IncidentPolicy.model_validate(data)


def test_markdown_contains_investigation(inputs):
    text = render_markdown(comparison(inputs))
    assert "Quality incident detected" in text
    assert "## q001" in text
    assert "Expected answer:" in text
    assert "eligibility" in text
    assert "percentage points" in text
    assert "not establish the cause" in text
    assert "No incident detected" in render_markdown(comparison(inputs, "healthy", "healthy"))
    escaped = cell("x|![link](https://example.test)\n<script>")
    assert "<script>" not in escaped and "![link]" not in escaped
    assert "<br>" in escaped


@pytest.fixture
def report_paths(inputs, tmp_path):
    golden, _, healthy, broken, quality, _ = inputs
    paths = {}
    for name, predictions in [("healthy", healthy), ("broken", broken)]:
        folder = tmp_path / name
        folder.mkdir()
        path = folder / "report.json"
        write_report(path, evaluate(golden, predictions, quality))
        (folder / "predictions.jsonl").write_text(
            "".join(p.model_dump_json() + "\n" for p in predictions), encoding="utf-8"
        )
        paths[name] = path
    return paths


@pytest.mark.parametrize("current,code", [("healthy", 0), ("broken", 1)])
def test_cli_and_autodiscovery(report_paths, tmp_path, monkeypatch, current, code):
    monkeypatch.chdir(ROOT)
    output = tmp_path / "out"
    assert (
        main(
            [
                "--baseline",
                str(report_paths["healthy"]),
                "--current",
                str(report_paths[current]),
                "--output-dir",
                str(output),
            ]
        )
        == code
    )
    result = json.loads((output / "comparison.json").read_text())
    assert (result["incident"] is not None) == (code == 1)
    assert (output / "incident.json").exists() == (code == 1)
    assert (output / "investigation.md").exists()
    assert len(result["source_sha256"]["golden"]) == 64
    if code == 1:
        assert result["affected_questions"][0]["current"]["prediction_available"]
    assert (
        main(
            [
                "--baseline",
                str(report_paths["healthy"]),
                "--current",
                str(report_paths[current]),
                "--output-dir",
                str(output),
            ]
        )
        == 2
    )


def test_cli_invalid_and_partial_reports(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    bad = tmp_path / "bad.json"
    for text in ["{}", "not JSON", '{"report_type": "retrieval_only"}']:
        bad.write_text(text)
        assert main(["--baseline", str(bad), "--current", str(bad)]) == 2
    assert main(["--baseline", str(tmp_path / "missing"), "--current", str(bad)]) == 2


def test_manifest_integrity(report_paths):
    path = report_paths["healthy"]
    report = EvaluationReport.model_validate_json(path.read_text())
    manifest = path.parent / "manifest.json"
    for data in [
        {"run_id": "wrong", "status": "completed"},
        {"run_id": report.run_id, "status": "failed"},
        {"run_id": report.run_id, "status": "completed", "input_sha256": {"golden": "changed"}},
    ]:
        manifest.write_text(json.dumps(data))
        with pytest.raises(ValueError):
            validate_manifest(path, report, {"golden": "original", "documents": "doc"})
    manifest.write_text(
        json.dumps(
            {"run_id": report.run_id, "status": "completed", "input_sha256": {"golden": "original"}}
        )
    )
    validate_manifest(path, report, {"golden": "original", "documents": "doc"})


def test_module_process_exit(report_paths, tmp_path):
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "opsguard_incidents",
            "--baseline",
            str(report_paths["healthy"]),
            "--current",
            str(report_paths["broken"]),
            "--output-dir",
            str(tmp_path / "process"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 1, process.stdout + process.stderr
    assert json.loads(process.stdout)["event"] == "incident_detected"


@pytest.mark.parametrize(
    "monitored,allowed,expected", [(False, 0.09, False), (True, 0.1, False), (True, 0.09, True)]
)
def test_exact_only_drop_policy_and_decimal_boundary(inputs, monitored, allowed, expected):
    golden, documents, healthy, _, quality, policy = inputs
    changed = [
        p.model_copy(update={"answer": "Changed answer"}) if i in {2, 3, 4} else p
        for i, p in enumerate(healthy)
    ]
    policy = policy.model_copy(
        update={
            "monitored_metrics": ["answer_exact_match"] if monitored else policy.monitored_metrics,
            "trigger_on_threshold_failure": False,
            "max_allowed_drop": policy.max_allowed_drop.model_copy(
                update={"answer_exact_match": allowed}
            ),
        }
    )
    result = compare_runs(
        evaluate(golden, healthy, quality),
        evaluate(golden, changed, quality),
        policy,
        golden,
        documents,
        healthy,
        changed,
    )
    assert (result.incident is not None) is expected


def test_regression_detected_while_evaluation_still_passes(inputs):
    golden, documents, healthy, _, quality, policy = inputs
    changed = [
        p.model_copy(update={"cited_chunk_ids": ["unknown-citation"]}) if i == 2 else p
        for i, p in enumerate(healthy)
    ]
    before, after = evaluate(golden, healthy, quality), evaluate(golden, changed, quality)
    assert before.passed and after.passed
    policy = policy.model_copy(
        update={
            "max_allowed_drop": policy.max_allowed_drop.model_copy(
                update={"citation_grounding": 0.01}
            )
        }
    )
    result = compare_runs(before, after, policy, golden, documents, healthy, changed)
    assert result.incident and len(result.incident.triggers) == 1
    assert result.incident.triggers[0].reason == "metric_drop"
    assert result.incident.affected_question_ids == ["q003"]
    unknown = next(
        e for e in result.affected_questions[0].current.evidence if e.chunk_id == "unknown-citation"
    )
    assert unknown.cited and not unknown.retrieved and unknown.text is None

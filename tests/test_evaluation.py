import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from opsguard_eval.cli import main
from opsguard_eval.engine import evaluate, normalize_answer, score_question
from opsguard_eval.io import load_config, load_jsonl, validate_golden, write_report
from opsguard_eval.models import Document, GoldenExample, Prediction

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def inputs():
    return (
        load_jsonl(ROOT / "data/golden/v1/questions.jsonl", GoldenExample),
        load_jsonl(ROOT / "data/predictions/healthy.jsonl", Prediction),
        load_config(ROOT / "configs/default.json"),
    )


def test_dataset(inputs):
    golden = inputs[0]
    docs = load_jsonl(ROOT / "data/documents/v1/documents.jsonl", Document)
    validate_golden(golden, docs)
    assert len(golden) == 30
    assert len({q.category for q in golden}) == 6
    chunks = {c.chunk_id: c.text for d in docs for c in d.chunks}
    for q in golden:
        assert q.expected_answer == " ".join(chunks[c] for c in q.expected_chunk_ids)


@pytest.mark.parametrize(
    "kind",
    ["duplicate", "chunks", "source", "synthetic", "empty", "evidence", "version", "document"],
)
def test_corpus_integrity(inputs, kind):
    golden = inputs[0]
    docs = load_jsonl(ROOT / "data/documents/v1/documents.jsonl", Document)
    if kind == "duplicate":
        golden = golden + [golden[0]]
    elif kind == "chunks":
        docs[0] = docs[0].model_copy(update={"chunks": docs[0].chunks + [docs[0].chunks[0]]})
    elif kind == "source":
        golden = [golden[0].model_copy(update={"source_document_id": "missing"})]
    elif kind == "synthetic":
        docs[0] = docs[0].model_copy(update={"synthetic": False})
    elif kind == "empty":
        docs = []
    elif kind == "evidence":
        golden = [golden[0].model_copy(update={"expected_chunk_ids": ["unknown"]})]
    elif kind == "version":
        golden = [golden[0].model_copy(update={"dataset_version": "v2"}), *golden[1:]]
    else:
        docs = docs + [docs[0]]
    with pytest.raises(ValueError):
        validate_golden(golden, docs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("question_id", ""),
        ("answer", 1),
        ("retrieved_chunk_ids", "a"),
        ("cited_chunk_ids", None),
        ("cited_chunk_ids", [""]),
        ("unknown", True),
    ],
)
def test_prediction_validation(inputs, field, value):
    data = inputs[1][0].model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        Prediction.model_validate(data)


def test_missing_citations(inputs):
    data = inputs[1][0].model_dump()
    del data["cited_chunk_ids"]
    with pytest.raises(ValidationError):
        Prediction.model_validate(data)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_chunk_ids", []),
        ("expected_chunk_ids", ["a", "a"]),
        ("question", " "),
    ],
)
def test_golden_validation(inputs, field, value):
    data = inputs[0][0].model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        GoldenExample.model_validate(data)


@pytest.mark.parametrize(
    "left,right",
    [
        ("8.5 percent", "8 5 percent"),
        ("1,000 credits", "1 000 credits"),
        ("-5 credits", "5 credits"),
        ("660-739", "660 739"),
        ("8%", "8"),
    ],
)
def test_financial_punctuation(left, right):
    assert normalize_answer(left) != normalize_answer(right)


def test_normalization():
    assert normalize_answer("  HELLO, World! ") == "hello, world!"
    assert normalize_answer("\uff21\uff22\uff23  Stra\u00dfe\n policy") == "abc strasse policy"


@pytest.mark.parametrize(
    "retrieved,cited,expected",
    [
        (["a", "b"], ["a", "b"], (1, 1, 1, 1)),
        (["a", "x"], ["a", "x"], (0.5, 0.5, 1, 0.5)),
        ([], [], (0, 0, 0, 0)),
        (["x"], ["x"], (0, 0, 0, 0)),
        (["a"], ["b"], (0.5, 1, 1, 0)),
        (["a"], [], (0.5, 1, 1, 0)),
        (["a", "a"], ["a", "a"], (0.5, 1, 1, 1)),
    ],
)
def test_metrics(inputs, retrieved, cited, expected):
    q = inputs[0][0].model_copy(update={"expected_chunk_ids": ["a", "b"]})
    p = Prediction(
        question_id=q.question_id,
        answer=q.expected_answer.upper(),
        retrieved_chunk_ids=retrieved,
        cited_chunk_ids=cited,
    )
    s = score_question(q, p)
    assert s.answer_exact_match == 1
    assert (
        s.retrieval_recall,
        s.retrieval_precision,
        s.chunk_hit_rate,
        s.citation_grounding,
    ) == expected
    assert score_question(q, p.model_copy(update={"answer": "wrong"})).answer_exact_match == 0


def test_direct_scoring_id(inputs):
    with pytest.raises(ValueError, match="different question ID"):
        score_question(inputs[0][0], inputs[1][1])


@pytest.mark.parametrize(
    "kind", ["missing", "duplicate", "extra", "golden_duplicate", "empty", "version"]
)
def test_id_validation(inputs, kind):
    golden, predictions, config = inputs
    if kind == "missing":
        predictions = predictions[:-1]
    elif kind == "duplicate":
        predictions = predictions + [predictions[0]]
    elif kind == "extra":
        predictions = predictions + [predictions[0].model_copy(update={"question_id": "extra"})]
    elif kind == "golden_duplicate":
        golden = golden + [golden[0]]
    elif kind == "version":
        golden = [golden[0].model_copy(update={"dataset_version": "v2"}), *golden[1:]]
    else:
        golden = []
    with pytest.raises(ValueError):
        evaluate(golden, predictions, config)


def test_reports_thresholds(inputs, tmp_path):
    golden, predictions, config = inputs
    report = evaluate(golden, predictions, config)
    assert report.passed
    assert report.aggregate_scores.answer_exact_match == pytest.approx(29 / 30)
    assert report.aggregate_scores.retrieval_precision == pytest.approx(29.5 / 30)
    assert report.failed_question_ids == ["q001", "q002"]
    assert len(report.per_question_scores) == 30
    assert report.timestamp.tzinfo is not None
    path = tmp_path / "nested/report.json"
    write_report(path, report)
    data = json.loads(path.read_text())
    assert data["passed"] is True
    assert data["run_id"]
    assert set(data["threshold_results"]) == set(config.thresholds.model_dump())
    broken = load_jsonl(ROOT / "data/predictions/broken.jsonl", Prediction)
    failed = evaluate(golden, broken, config)
    assert not failed.passed
    assert all(v == 0 for v in failed.aggregate_scores.model_dump().values())
    equal = config.model_copy(update={"thresholds": report.aggregate_scores})
    assert evaluate(golden, predictions, equal).passed
    strict = config.model_copy(
        update={"thresholds": config.thresholds.model_copy(update={"answer_exact_match": 1.0})}
    )
    assert not evaluate(golden, predictions, strict).passed


@pytest.mark.parametrize("text", ["{", "{}", "", "[]"])
def test_bad_input(tmp_path, monkeypatch, text):
    monkeypatch.chdir(ROOT)
    path = tmp_path / "bad.jsonl"
    path.write_text(text)
    with pytest.raises(ValueError):
        load_jsonl(path, Prediction)
    assert main(["--predictions", str(path)]) == 2
    assert main(["--golden", str(tmp_path / "missing")]) == 2


@pytest.mark.parametrize("value", [-0.1, 1.1, float("nan")])
def test_invalid_threshold(inputs, value):
    data = inputs[2].model_dump()
    data["thresholds"]["retrieval_recall"] = value
    with pytest.raises(ValidationError):
        type(inputs[2]).model_validate(data)


@pytest.mark.parametrize(
    "option,relative",
    [
        ("--golden", "data/golden/v1/questions.jsonl"),
        ("--documents", "data/documents/v1/documents.jsonl"),
        ("--predictions", "data/predictions/healthy.jsonl"),
        ("--config", "configs/default.json"),
    ],
)
def test_cli_protects_inputs(tmp_path, monkeypatch, option, relative):
    monkeypatch.chdir(ROOT)
    path = tmp_path / "input.json"
    path.write_bytes((ROOT / relative).read_bytes())
    before = path.read_bytes()
    assert main([option, str(path), "--output", str(path)]) == 2
    assert path.read_bytes() == before


def test_custom_output_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    predictions = tmp_path / "candidate.jsonl"
    predictions.write_bytes((ROOT / "data/predictions/healthy.jsonl").read_bytes())
    assert (
        main(
            [
                "--golden",
                str(ROOT / "data/golden/v1/questions.jsonl"),
                "--documents",
                str(ROOT / "data/documents/v1/documents.jsonl"),
                "--config",
                str(ROOT / "configs/default.json"),
                "--predictions",
                str(predictions),
            ]
        )
        == 0
    )
    assert (tmp_path / "reports/candidate.json").exists()
    assert not (tmp_path / "reports/healthy.json").exists()


def test_atomic_failure(inputs, tmp_path, monkeypatch):
    report = evaluate(*inputs)
    path = tmp_path / "report.json"
    path.write_text("previous report")

    def fail_replace(self, target):
        raise OSError("simulated write failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated write failure"):
        write_report(path, report)
    assert path.read_text() == "previous report"
    assert list(tmp_path.iterdir()) == [path]


def test_output_error(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    directory = tmp_path / "directory"
    directory.mkdir()
    assert main(["--output", str(directory)]) == 2
    assert list(directory.iterdir()) == []


def test_invalid_encoding(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    path = tmp_path / "bad.jsonl"
    path.write_bytes(bytes([255, 254]))
    assert main(["--predictions", str(path)]) == 2


@pytest.mark.parametrize("fixture,code", [("healthy", 0), ("broken", 1)])
def test_module_process_exit(tmp_path, fixture, code):
    path = tmp_path / "report.json"
    process = subprocess.run(
        [sys.executable, "-m", "opsguard_eval", "--fixture", fixture, "--output", str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == code, process.stderr
    event = json.loads(process.stderr)
    assert event["event"] == "evaluation_complete"
    assert event["passed"] == (code == 0)
    assert json.loads(path.read_text())["passed"] == (code == 0)


def test_fixture_and_custom_predictions_are_exclusive():
    with pytest.raises(SystemExit) as error:
        main(["--fixture", "broken", "--predictions", "candidate.jsonl"])
    assert error.value.code == 2


def test_hardlink_input_protection(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    source = tmp_path / "predictions.jsonl"
    source.write_bytes((ROOT / "data/predictions/healthy.jsonl").read_bytes())
    alias = tmp_path / "report.json"
    alias.hardlink_to(source)
    before = source.read_bytes()
    assert main(["--predictions", str(source), "--output", str(alias)]) == 2
    assert source.read_bytes() == alias.read_bytes() == before


def test_invalid_input_process_exit(tmp_path):
    process = subprocess.run(
        [sys.executable, "-m", "opsguard_eval", "--golden", str(tmp_path / "missing")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 2
    assert json.loads(process.stderr)["event"] == "evaluation_error"
    assert "Traceback" not in process.stderr

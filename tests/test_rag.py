"""Phase 2 tests use mocked provider responses; no credentials or network needed."""

import io
import json
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import OpenerDirector

import pytest
from pydantic import ValidationError

from opsguard_eval.io import load_config, load_jsonl
from opsguard_eval.models import Document, GoldenExample, Prediction
from opsguard_rag.benchmark import run_benchmark
from opsguard_rag.cli import main
from opsguard_rag.generation import GenerationError, HostedGenerator, NoRedirect
from opsguard_rag.models import (
    GeneratedAnswer,
    GenerationResult,
    Question,
    RagConfig,
    RetrievalConfig,
)
from opsguard_rag.pipeline import RagPipeline
from opsguard_rag.retrieval import BM25Retriever
from opsguard_rag.retrieval_evaluation import evaluate_retrieval

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("unmocked network request")

    monkeypatch.setattr(OpenerDirector, "open", deny)
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")


@pytest.fixture
def config():
    return RagConfig.model_validate_json((ROOT / "configs/rag_healthy.json").read_text())


@pytest.fixture
def documents():
    return load_jsonl(ROOT / "data/documents/v1/documents.jsonl", Document)


@pytest.fixture
def golden():
    return load_jsonl(ROOT / "data/golden/v1/questions.jsonl", GoldenExample)


class TestGenerator:
    __test__ = False

    def __init__(self):
        self.questions = []

    def generate(self, question, chunks):
        self.questions.append(question)
        return GenerationResult(
            response=GeneratedAnswer(
                answer=chunks[0].text if chunks else "Insufficient evidence.",
                cited_chunk_ids=[chunks[0].chunk_id] if chunks else [],
                abstained=not chunks,
            ),
            model="test-double",
            prompt_version="test-only",
            latency_ms=0.0,
        )


def provider_reply(answer=None):
    return {
        "status": "completed",
        "model": "model-snapshot",
        "output": [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": json.dumps(
                            answer
                            or {
                                "answer": "Applicants must be at least 21 years old.",
                                "cited_chunk_ids": ["eligibility-01"],
                                "abstained": False,
                            }
                        ),
                    }
                ],
            }
        ],
        "usage": {
            "input_tokens": 20,
            "output_tokens": 30,
            "total_tokens": 50,
            "input_tokens_details": {"cached_tokens": 0},
        },
    }


def mock_response(monkeypatch, generator, payload):
    requests = []

    def respond(request, timeout):
        requests.append((request, timeout))
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(generator.opener, "open", respond)
    return requests


def test_retrieve_real_documents(documents):
    r = BM25Retriever(documents)
    chunks = r.retrieve("How old must an applicant be?", RetrievalConfig())
    assert chunks[0].chunk_id == "eligibility-01"
    assert all(c.score > 0 for c in chunks)
    assert len(chunks) <= 3
    assert chunks == r.retrieve("How old must an applicant be?", RetrievalConfig())
    assert r.retrieve("zzzzunmatched", RetrievalConfig()) == []
    assert r.retrieve("the and what", RetrievalConfig()) == []
    assert r.retrieve("How old?", RetrievalConfig(document_ids=[])) == []
    with pytest.raises(ValueError):
        r.retrieve(" ", RetrievalConfig())
    with pytest.raises(ValueError, match="unknown document"):
        r.retrieve("age", RetrievalConfig(document_ids=["missing"]))


def test_deterministic_ties():
    d = Document(
        document_id="doc",
        title="test",
        synthetic=True,
        chunks=[{"chunk_id": "b", "text": "same text"}, {"chunk_id": "a", "text": "same text"}],
    )
    assert [c.chunk_id for c in BM25Retriever([d]).retrieve("same", RetrievalConfig())] == [
        "a",
        "b",
    ]


@pytest.mark.parametrize("kind", ["empty", "duplicate_document", "duplicate_chunk", "real"])
def test_index_validation(documents, kind):
    if kind == "empty":
        documents = []
    elif kind == "duplicate_document":
        documents = documents + [documents[0]]
    elif kind == "duplicate_chunk":
        documents[0] = documents[0].model_copy(update={"chunks": documents[0].chunks * 2})
    else:
        documents[0] = documents[0].model_copy(update={"synthetic": False})
    with pytest.raises(ValueError):
        BM25Retriever(documents)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://user:password@api.test/v1",
        "https://api.test/v1?key=secret",
        "not-a-url",
    ],
)
def test_endpoint_validation(config, url):
    data = config.model_dump()
    data["generation"]["base_url"] = url
    with pytest.raises(ValidationError):
        RagConfig.model_validate(data)


def test_pipeline_no_golden_leakage(documents, config):
    generator = TestGenerator()
    result = RagPipeline(BM25Retriever(documents), generator, config.retrieval).answer(
        Question(question_id="q", question="How old must an applicant be?")
    )
    assert result.prediction.question_id == "q"
    assert result.prediction.answer == result.retrieved_chunks[0].text
    assert set(generator.questions[0].model_dump()) == {"question_id", "question"}
    assert result.prediction.cited_chunk_ids == ["eligibility-01"]


def test_empty_evidence(documents):
    result = RagPipeline(
        BM25Retriever(documents), TestGenerator(), RetrievalConfig(document_ids=[])
    ).answer(Question(question_id="q", question="How old?"))
    assert result.generation.response.abstained
    assert result.prediction.retrieved_chunk_ids == result.prediction.cited_chunk_ids == []


def test_hosted_request(monkeypatch, config, documents):
    generator = HostedGenerator(config.generation)
    requests = mock_response(monkeypatch, generator, provider_reply())
    chunks = BM25Retriever(documents).retrieve("How old must an applicant be?", config.retrieval)
    result = generator.generate(Question(question_id="q", question="How old?"), chunks)
    request, timeout = requests[0]
    payload = json.loads(request.data)
    assert request.full_url == "https://api.openai.com/v1/responses"
    assert timeout == config.generation.timeout_seconds
    assert payload["store"] is False
    assert payload["text"]["format"]["strict"] is True
    assert payload["max_output_tokens"] == config.generation.max_tokens
    context = json.loads(payload["input"][1]["content"])
    assert set(context) == {"question", "evidence"}
    assert context["evidence"][0]["text"] == chunks[0].text
    assert "test-not-a-real-key" not in request.data.decode()
    assert result.response.cited_chunk_ids == ["eligibility-01"]
    assert result.model == "model-snapshot"
    assert result.usage == {"input_tokens": 20, "output_tokens": 30, "total_tokens": 50}


def test_model_citations_preserved(monkeypatch, config):
    generator = HostedGenerator(config.generation)
    mock_response(
        monkeypatch,
        generator,
        provider_reply(
            {"answer": "Unverified answer", "cited_chunk_ids": ["invented"], "abstained": False}
        ),
    )
    result = generator.generate(Question(question_id="q", question="How old?"), [])
    assert result.response.cited_chunk_ids == ["invented"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"status": "incomplete"},
        {"status": "completed", "output": []},
        {
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}],
        },
        {
            "status": "completed",
            "output": [
                {"type": "message", "content": [{"type": "output_text", "text": "not JSON"}]}
            ],
        },
        {
            "status": "completed",
            "output": [
                {"type": "message", "content": [{"type": "output_text", "text": '{"answer": " "}'}]}
            ],
        },
    ],
)
def test_invalid_provider_responses(monkeypatch, config, payload):
    generator = HostedGenerator(config.generation)
    mock_response(monkeypatch, generator, payload)
    with pytest.raises(GenerationError):
        generator.generate(Question(question_id="q", question="How old?"), [])


@pytest.mark.parametrize(
    "error",
    [
        HTTPError("https://api.test", 401, "private response", {}, None),
        HTTPError("https://api.test", 429, "private response", {}, None),
        URLError("private connection details"),
        TimeoutError(),
    ],
)
def test_provider_failures(monkeypatch, config, error):
    generator = HostedGenerator(config.generation)

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(generator.opener, "open", fail)
    with pytest.raises(GenerationError) as exc:
        generator.generate(Question(question_id="q", question="age"), [])
    assert "test-not-a-real-key" not in str(exc.value)
    assert "private" not in str(exc.value)


def test_missing_key(monkeypatch, config):
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(GenerationError, match="missing API key"):
        HostedGenerator(config.generation)


def test_redirect_does_not_forward_credentials():
    assert NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://other") is None


def test_retrieval_regression(golden, documents, config):
    quality = load_config(ROOT / "configs/rag_quality.json")
    broken = RagConfig.model_validate_json((ROOT / "configs/rag_broken.json").read_text())
    r = BM25Retriever(documents)
    healthy_report = evaluate_retrieval(golden, r, config, quality.thresholds.model_dump())
    broken_report = evaluate_retrieval(golden, r, broken, quality.thresholds.model_dump())
    assert healthy_report.passed
    assert not broken_report.passed
    assert (
        healthy_report.aggregate_scores.retrieval_recall
        > broken_report.aggregate_scores.retrieval_recall
    )
    assert healthy_report.generation_performed is False
    assert config.generation == broken.generation


def test_benchmark_artifacts(golden, documents, config, tmp_path):
    output = tmp_path / "run"
    quality = load_config(ROOT / "configs/rag_quality.json")
    report = run_benchmark(golden, documents, config, quality, TestGenerator(), output)
    predictions = load_jsonl(output / "predictions.jsonl", Prediction)
    assert len(predictions) == len(golden)
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["status"] == "completed"
    assert manifest["completed_questions"] == 30
    assert manifest["run_id"] == report.run_id
    assert len(manifest["prompt_sha256"]) == 64
    assert "test-not-a-real-key" not in (output / "manifest.json").read_text()
    assert json.loads((output / "report.json").read_text())["passed"] == report.passed
    with pytest.raises(FileExistsError):
        run_benchmark(golden, documents, config, quality, TestGenerator(), output)


def test_partial_failure(golden, documents, config, tmp_path):
    class FailingGenerator(TestGenerator):
        def generate(self, question, chunks):
            if self.questions:
                raise GenerationError("provider failed")
            return super().generate(question, chunks)

    output = tmp_path / "failed"
    with pytest.raises(GenerationError):
        run_benchmark(
            golden,
            documents,
            config,
            load_config(ROOT / "configs/rag_quality.json"),
            FailingGenerator(),
            output,
        )
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["completed_questions"] == 1
    assert len(load_jsonl(output / "predictions.jsonl", Prediction)) == 1
    assert not (output / "report.json").exists()


def test_cli_retrieve_no_key(monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    monkeypatch.delenv("OPENAI_API_KEY")
    assert main(["retrieve", "--question", "How old must an applicant be?"]) == 0
    assert (
        json.loads(capsys.readouterr().out)["retrieved_chunks"][0]["chunk_id"] == "eligibility-01"
    )


def test_cli_ask(monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr("opsguard_rag.cli.HostedGenerator", lambda config: TestGenerator())
    assert main(["ask", "--question", "How old must an applicant be?"]) == 0
    assert json.loads(capsys.readouterr().out)["prediction"]["cited_chunk_ids"] == [
        "eligibility-01"
    ]


@pytest.mark.parametrize("scenario,expected", [("healthy", 0), ("broken", 1)])
def test_retrieval_cli_process(tmp_path, scenario, expected):
    output = tmp_path / "run"
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "opsguard_rag",
            "retrieval-benchmark",
            "--config",
            f"configs/rag_{scenario}.json",
            "--output-dir",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == expected, process.stderr
    report = json.loads((output / "report.json").read_text())
    assert report["generation_performed"] is False
    assert report["passed"] == (expected == 0)


def test_cli_missing_key(monkeypatch, tmp_path, caplog):
    monkeypatch.chdir(ROOT)
    monkeypatch.delenv("OPENAI_API_KEY")
    assert (
        main(
            [
                "benchmark",
                "--env-file",
                str(tmp_path / "none"),
                "--output-dir",
                str(tmp_path / "run"),
            ]
        )
        == 2
    )
    assert "missing API key" in caplog.text
    assert not (tmp_path / "run").exists()


def test_env_precedence(monkeypatch, tmp_path):
    monkeypatch.chdir(ROOT)
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=local-test-key")
    observed = []

    def capture(config):
        import os

        observed.append(os.environ.get("OPENAI_API_KEY"))
        return TestGenerator()

    monkeypatch.setattr("opsguard_rag.cli.HostedGenerator", capture)
    assert main(["ask", "--question", "age", "--env-file", str(env_file)]) == 0
    assert observed == ["test-not-a-real-key"]


@pytest.mark.parametrize("passed,expected", [(True, 0), (False, 1)])
def test_benchmark_cli_exit(monkeypatch, tmp_path, passed, expected):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr("opsguard_rag.cli.HostedGenerator", lambda config: TestGenerator())
    quality = load_config(ROOT / "configs/rag_quality.json")
    thresholds = quality.thresholds.model_dump()
    thresholds = {key: 0.0 if passed else 1.0 for key in thresholds}
    config_path = tmp_path / "quality.json"
    config_path.write_text(json.dumps({"name": "test", "thresholds": thresholds}))
    assert (
        main(
            ["benchmark", "--eval-config", str(config_path), "--output-dir", str(tmp_path / "run")]
        )
        == expected
    )


def test_benchmark_rejects_existing_output(monkeypatch, tmp_path):
    monkeypatch.chdir(ROOT)
    (tmp_path / "keep.txt").write_text("keep")
    assert main(["benchmark", "--output-dir", str(tmp_path)]) == 2
    assert (tmp_path / "keep.txt").read_text() == "keep"
    assert not (tmp_path / "manifest.json").exists()


def test_answer_no_gold_lookup(golden, documents, config):
    retriever = BM25Retriever(documents)
    pipeline = RagPipeline(retriever, TestGenerator(), config.retrieval)
    original = golden[0]
    changed = original.model_copy(update={"expected_answer": "deliberately changed reference"})
    outputs = [
        pipeline.answer(Question(question_id=q.question_id, question=q.question)).prediction
        for q in [original, changed]
    ]
    assert outputs[0] == outputs[1]


def test_cancelled_run_manifest(golden, documents, config, tmp_path):
    class CancelledGenerator(TestGenerator):
        def generate(self, question, chunks):
            raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        run_benchmark(
            golden,
            documents,
            config,
            load_config(ROOT / "configs/rag_quality.json"),
            CancelledGenerator(),
            tmp_path / "cancelled",
        )
    manifest = json.loads((tmp_path / "cancelled/manifest.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["completed_questions"] == 0


def test_invalid_json_body(monkeypatch, config):
    generator = HostedGenerator(config.generation)
    monkeypatch.setattr(generator.opener, "open", lambda *args, **kwargs: io.BytesIO(b"not JSON"))
    with pytest.raises(GenerationError, match="invalid JSON"):
        generator.generate(Question(question_id="q", question="age"), [])


def test_schema_error_does_not_echo_key(monkeypatch, tmp_path, caplog):
    monkeypatch.chdir(ROOT)
    config_file = tmp_path / "bad.json"
    config_file.write_text('{"accidentally_pasted_key": "test-not-a-real-key"}')
    assert main(["ask", "--question", "age", "--config", str(config_file)]) == 2
    assert "test-not-a-real-key" not in caplog.text

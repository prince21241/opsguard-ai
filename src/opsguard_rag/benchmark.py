"""Capture actual pipeline outputs and evaluate them with the Phase 1 engine."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from opsguard_eval.engine import evaluate
from opsguard_eval.io import validate_golden, write_report
from opsguard_eval.models import Document, EvaluationConfig, EvaluationReport, GoldenExample, Model

from .generation import PROMPT_VERSION, SYSTEM_PROMPT, AnswerGenerator
from .models import Question, RagConfig
from .pipeline import RagPipeline
from .retrieval import BM25Retriever


class RunManifest(Model):
    run_id: str
    status: Literal["running", "completed", "failed"]
    started_at: datetime
    completed_at: datetime | None = None
    dataset_version: str
    rag_config: RagConfig
    evaluation_config: EvaluationConfig
    input_sha256: dict[str, str]
    prompt_version: str = PROMPT_VERSION
    prompt_sha256: str
    total_questions: int
    completed_questions: int = 0
    error: str | None = None


def run_benchmark(
    golden: list[GoldenExample],
    documents: list[Document],
    config: RagConfig,
    quality: EvaluationConfig,
    generator: AnswerGenerator,
    output_dir: Path,
    input_sha256: dict[str, str] | None = None,
) -> EvaluationReport:
    validate_golden(golden, documents)
    retriever = BM25Retriever(documents)
    # Validate filters before reserving a run directory or spending tokens.
    retriever.retrieve(golden[0].question, config.retrieval)
    pipeline = RagPipeline(retriever, generator, config.retrieval)
    output_dir.mkdir(parents=True, exist_ok=False)
    manifest = RunManifest(
        run_id=str(uuid4()),
        status="running",
        started_at=datetime.now(UTC),
        dataset_version=golden[0].dataset_version,
        rag_config=config,
        evaluation_config=quality,
        input_sha256=input_sha256 or {},
        prompt_sha256=hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
        total_questions=len(golden),
    )
    write_report(output_dir / "manifest.json", manifest)
    predictions = []
    try:
        with (
            (output_dir / "predictions.jsonl").open("w", encoding="utf-8") as prediction_file,
            (output_dir / "traces.jsonl").open("w", encoding="utf-8") as trace_file,
        ):
            for example in golden:
                # Only these two fields are passed into retrieval and generation.
                question = Question(question_id=example.question_id, question=example.question)
                trace = pipeline.answer(question)
                prediction_file.write(trace.prediction.model_dump_json() + "\n")
                prediction_file.flush()
                trace_file.write(trace.model_dump_json() + "\n")
                trace_file.flush()
                predictions.append(trace.prediction)
                manifest.completed_questions = len(predictions)
                write_report(output_dir / "manifest.json", manifest)
        evaluation_config = quality.model_copy(update={"name": f"{quality.name}/{config.name}"})
        report = evaluate(golden, predictions, evaluation_config)
        report = report.model_copy(update={"run_id": manifest.run_id})
        write_report(output_dir / "report.json", report)
        manifest.status = "completed"
        manifest.completed_at = datetime.now(UTC)
        write_report(output_dir / "manifest.json", manifest)
        return report
    except (ValueError, OSError, KeyboardInterrupt):
        manifest.status = "failed"
        manifest.completed_at = datetime.now(UTC)
        # Never persist raw exceptions, provider bodies, or authentication details.
        manifest.error = "Run failed; partial predictions are not a complete evaluation."
        write_report(output_dir / "manifest.json", manifest)
        raise


def fingerprint(paths: dict[str, Path]) -> dict[str, str]:
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}

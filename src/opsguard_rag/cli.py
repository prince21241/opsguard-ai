"""Phase 2 local retrieval, hosted question answering, and evaluation CLI."""

import argparse
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from opsguard_eval.io import load_config, load_jsonl, validate_golden, write_report
from opsguard_eval.models import Document, GoldenExample

from .bedrock import BedrockGenerator
from .benchmark import fingerprint, run_benchmark
from .generation import AnswerGenerator, GenerationError, HostedGenerator
from .models import BedrockGenerationConfig, GenerationConfig, Question, RagConfig
from .pipeline import RagPipeline
from .retrieval import BM25Retriever
from .retrieval_evaluation import evaluate_retrieval

logger = logging.getLogger("opsguard_rag")


def make_generator(config: GenerationConfig | BedrockGenerationConfig) -> AnswerGenerator:
    if isinstance(config, BedrockGenerationConfig):
        return BedrockGenerator(config)
    return HostedGenerator(config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("retrieve", "ask", "benchmark", "retrieval-benchmark"):
        sub = commands.add_parser(command)
        sub.add_argument("--config", type=Path, default=Path("configs/rag_healthy.json"))
        sub.add_argument(
            "--documents", type=Path, default=Path("data/documents/v1/documents.jsonl")
        )
        sub.add_argument("--env-file", type=Path, default=Path(".env"))
        if command in {"retrieve", "ask"}:
            sub.add_argument("--question", required=True)
        else:
            sub.add_argument("--golden", type=Path, default=Path("data/golden/v1/questions.jsonl"))
            sub.add_argument("--eval-config", type=Path, default=Path("configs/rag_quality.json"))
            sub.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        load_dotenv(dotenv_path=args.env_file, override=False, interpolate=False)
        config = RagConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        documents = load_jsonl(args.documents, Document)
        retriever = BM25Retriever(documents)
        if args.command == "retrieve":
            chunks = retriever.retrieve(args.question, config.retrieval)
            print(
                json.dumps(
                    {
                        "synthetic": True,
                        "configuration": config.name,
                        "question": args.question,
                        "retrieved_chunks": [c.model_dump() for c in chunks],
                    },
                    indent=2,
                )
            )
            return 0
        if args.command == "ask":
            question = Question(question_id="interactive", question=args.question)
            retriever.retrieve(question.question, config.retrieval)
            pipeline = RagPipeline(retriever, make_generator(config.generation), config.retrieval)
            trace = pipeline.answer(question)
            print(trace.model_dump_json(indent=2))
            return 0
        golden = load_jsonl(args.golden, GoldenExample)
        validate_golden(golden, documents)
        retriever.retrieve(golden[0].question, config.retrieval)
        quality = load_config(args.eval_config)
        run_name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
        output = args.output_dir or Path("reports/phase2") / run_name
        if output.exists():
            raise ValueError("output directory already exists; use a fresh run directory")
        hashes = fingerprint(
            {
                "documents": args.documents,
                "golden": args.golden,
                "rag_config": args.config,
                "evaluation_config": args.eval_config,
            }
        )
        if args.command == "retrieval-benchmark":
            report = evaluate_retrieval(golden, retriever, config, quality.thresholds.model_dump())
            output.mkdir(parents=True, exist_ok=False)
            write_report(output / "report.json", report)
        else:
            report = run_benchmark(
                golden,
                documents,
                config,
                quality,
                make_generator(config.generation),
                output,
                hashes,
            )
    except KeyboardInterrupt:
        logger.error(json.dumps({"event": "rag_cancelled", "message": "Run cancelled."}))
        return 130
    except (ValueError, OSError) as exc:
        # Validation text may echo invalid user input; don't print config contents or secrets.
        message = (
            str(exc)
            if isinstance(exc, GenerationError)
            else ("RAG run failed; check inputs and whether the output directory already exists.")
        )
        logger.error(
            json.dumps({"event": "rag_error", "error_type": type(exc).__name__, "message": message})
        )
        return 2
    logger.info(
        json.dumps(
            {
                "event": "rag_evaluation_complete",
                "run_id": report.run_id,
                "configuration": config.name,
                "passed": report.passed,
                "report": str(output / "report.json"),
                "scores": report.aggregate_scores.model_dump(),
            }
        )
    )
    return 0 if report.passed else 1

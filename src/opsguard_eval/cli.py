"""Command line quality gate: 0 pass, 1 regression, 2 invalid input."""

import argparse
import json
import logging
from pathlib import Path

from .engine import evaluate
from .io import load_config, load_jsonl, validate_golden, write_report
from .models import Document, GoldenExample, Prediction

logger = logging.getLogger("opsguard_eval")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fixture", choices=["healthy", "broken"], default="healthy")
    parser.add_argument("--golden", type=Path, default=Path("data/golden/v1/questions.jsonl"))
    parser.add_argument("--documents", type=Path, default=Path("data/documents/v1/documents.jsonl"))
    source.add_argument("--predictions", type=Path)
    parser.add_argument("--config", type=Path, default=Path("configs/default.json"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        prediction_path = args.predictions or Path(f"data/predictions/{args.fixture}.jsonl")
        scenario = prediction_path.stem
        output = args.output or Path(f"reports/{scenario}.json")
        for input_path in (args.golden, args.documents, prediction_path, args.config):
            if output.resolve() == input_path.resolve() or (
                output.exists() and input_path.exists() and output.samefile(input_path)
            ):
                raise ValueError(f"report output would overwrite input: {input_path}")
        golden = load_jsonl(args.golden, GoldenExample)
        validate_golden(golden, load_jsonl(args.documents, Document))
        predictions = load_jsonl(prediction_path, Prediction)
        config = load_config(args.config)
        config = config.model_copy(update={"name": f"{config.name}/{scenario}"})
        report = evaluate(golden, predictions, config)
        write_report(output, report)
    except (ValueError, OSError) as exc:
        logger.error(json.dumps({"event": "evaluation_error", "error": str(exc)}))
        return 2
    logger.info(
        json.dumps(
            {
                "event": "evaluation_complete",
                "run_id": report.run_id,
                "passed": report.passed,
                "report": str(output),
                "scores": report.aggregate_scores.model_dump(),
            }
        )
    )
    return 0 if report.passed else 1

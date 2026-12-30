"""Prepare and optionally serve a clean, credential-free portfolio demonstration."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from opsguard_eval.engine import evaluate
from opsguard_eval.io import load_config, load_jsonl, validate_golden, write_report
from opsguard_eval.models import Document, GoldenExample, Prediction
from opsguard_incidents.engine import compare_runs
from opsguard_incidents.models import IncidentPolicy
from opsguard_incidents.render import render_markdown
from opsguard_rag.models import RagConfig
from opsguard_rag.retrieval import BM25Retriever
from opsguard_rag.retrieval_evaluation import evaluate_retrieval

from .server import main as serve_dashboard


def prepare_showcase(project: Path, output: Path) -> dict[str, object]:
    """Generate real evaluation artifacts from synthetic fixtures and local retrieval."""
    golden = load_jsonl(project / "data/golden/v1/questions.jsonl", GoldenExample)
    documents = load_jsonl(project / "data/documents/v1/documents.jsonl", Document)
    validate_golden(golden, documents)
    quality = load_config(project / "configs/default.json")
    retrieval_quality = load_config(project / "configs/rag_quality.json")
    policy = IncidentPolicy.model_validate_json(
        (project / "configs/incidents.json").read_text(encoding="utf-8")
    )
    retriever = BM25Retriever(documents)
    fixtures, evaluations, retrieval = {}, {}, {}
    for scenario in ("healthy", "broken"):
        fixtures[scenario] = load_jsonl(project / f"data/predictions/{scenario}.jsonl", Prediction)
        profile = quality.model_copy(update={"name": f"Synthetic fixtures / {scenario}"})
        evaluations[scenario] = evaluate(golden, fixtures[scenario], profile)
        config = RagConfig.model_validate_json(
            (project / f"configs/rag_{scenario}.json").read_text(encoding="utf-8")
        )
        retrieval[scenario] = evaluate_retrieval(
            golden, retriever, config, retrieval_quality.thresholds.model_dump()
        )
    comparison = compare_runs(
        evaluations["healthy"],
        evaluations["broken"],
        policy,
        golden,
        documents,
        fixtures["healthy"],
        fixtures["broken"],
    )
    stable = compare_runs(
        evaluations["healthy"],
        evaluations["healthy"],
        policy,
        golden,
        documents,
        fixtures["healthy"],
        fixtures["healthy"],
    )
    # Reserve a fresh folder after validating and computing everything. Never replace user runs.
    output.mkdir(parents=True, exist_ok=False)
    for scenario in ("healthy", "broken"):
        fixture_dir = output / f"fixture-{scenario}"
        write_report(fixture_dir / "report.json", evaluations[scenario])
        (fixture_dir / "predictions.jsonl").write_text(
            "".join(p.model_dump_json() + "\n" for p in fixtures[scenario]), encoding="utf-8"
        )
        write_report(output / f"retrieval-{scenario}/report.json", retrieval[scenario])
    for name, result in (("regression", comparison), ("stable", stable)):
        folder = output / name
        write_report(folder / "comparison.json", result)
        if result.incident:
            write_report(folder / "incident.json", result.incident)
        (folder / "investigation.md").write_text(render_markdown(result), encoding="utf-8")
    summary = {
        "demo_version": 1,
        "synthetic": True,
        "generation_performed": False,
        "created_at": datetime.now(UTC).isoformat(),
        "description": (
            "Synthetic prediction fixtures and real local BM25 retrieval; no model requests."
        ),
        "dataset_version": golden[0].dataset_version,
        "question_count": len(golden),
        "evaluation_runs": 4,
        "incident_count": int(comparison.incident is not None),
        "affected_questions": len(comparison.affected_questions),
    }
    (output / "showcase.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--prepare-only", action="store_true", help="Generate artifacts without starting HTTP"
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    output = args.output_dir or Path("reports/showcase") / stamp
    try:
        summary = prepare_showcase(Path.cwd(), output)
    except (ValueError, OSError):
        print(
            "Could not prepare the showcase. Run from the project root "
            "and use a fresh output directory."
        )
        return 2
    print(json.dumps({"event": "showcase_ready", "reports": str(output), **summary}), flush=True)
    if args.prepare_only:
        return 0
    return serve_dashboard(["--reports", str(output), "--port", str(args.port)])


if __name__ == "__main__":
    raise SystemExit(main())

"""Compare saved full evaluations without network access or model calls."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from opsguard_eval.io import load_jsonl, write_report
from opsguard_eval.models import Document, EvaluationReport, GoldenExample, Prediction

from .engine import compare_runs
from .models import IncidentPolicy
from .render import render_markdown


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_report(path: Path) -> EvaluationReport:
    try:
        return EvaluationReport.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise ValueError(
            f"{path}: expected a full Phase 1 or Phase 2 evaluation report; "
            "retrieval-only and partial reports are not supported"
        ) from exc


def prediction_path(explicit: Path | None, report_path: Path) -> Path | None:
    if explicit is not None:
        return explicit
    sibling = report_path.parent / "predictions.jsonl"
    return sibling if sibling.is_file() else None


def validate_manifest(report_path: Path, report: EvaluationReport, hashes: dict[str, str]) -> None:
    path = report_path.parent / "manifest.json"
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("run_id") != report.run_id:
        raise ValueError("run manifest does not belong to its report")
    if data.get("status") != "completed":
        raise ValueError("only completed run manifests can be compared")
    recorded = data.get("input_sha256", {})
    if not isinstance(recorded, dict):
        raise ValueError("run manifest contains invalid input hashes")
    for name in ("documents", "golden"):
        if name in recorded and recorded[name] != hashes[name]:
            raise ValueError(f"supplied {name} does not match the run manifest fingerprint")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--policy", type=Path, default=Path("configs/incidents.json"))
    parser.add_argument("--golden", type=Path, default=Path("data/golden/v1/questions.jsonl"))
    parser.add_argument("--documents", type=Path, default=Path("data/documents/v1/documents.jsonl"))
    parser.add_argument("--baseline-predictions", type=Path)
    parser.add_argument("--current-predictions", type=Path)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        baseline, current = load_report(args.baseline), load_report(args.current)
        policy = IncidentPolicy.model_validate_json(args.policy.read_text(encoding="utf-8"))
        golden = load_jsonl(args.golden, GoldenExample)
        documents = load_jsonl(args.documents, Document)
        paths = {
            "baseline_report": args.baseline,
            "current_report": args.current,
            "policy": args.policy,
            "golden": args.golden,
            "documents": args.documents,
        }
        before_path = prediction_path(args.baseline_predictions, args.baseline)
        after_path = prediction_path(args.current_predictions, args.current)
        before = load_jsonl(before_path, Prediction) if before_path else None
        after = load_jsonl(after_path, Prediction) if after_path else None
        if before_path:
            paths["baseline_predictions"] = before_path
        if after_path:
            paths["current_predictions"] = after_path
        hashes = {name: digest(path) for name, path in paths.items()}
        validate_manifest(args.baseline, baseline, hashes)
        validate_manifest(args.current, current, hashes)
        comparison = compare_runs(baseline, current, policy, golden, documents, before, after)
        comparison.source_sha256 = hashes
        name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
        output = args.output_dir or Path("reports/incidents") / name
        output.mkdir(parents=True, exist_ok=False)
        write_report(output / "comparison.json", comparison)
        if comparison.incident:
            write_report(output / "incident.json", comparison.incident)
        (output / "investigation.md").write_text(render_markdown(comparison), encoding="utf-8")
    except (ValueError, OSError) as exc:
        # Pydantic can echo invalid input; summarize schema errors rather than dumping values.
        message = (
            "invalid incident policy or input schema"
            if isinstance(exc, ValidationError)
            else str(exc)
        )
        print(json.dumps({"event": "incident_error", "message": message}))
        return 2
    incident = comparison.incident
    print(
        json.dumps(
            {
                "event": "incident_detected" if incident else "no_incident",
                "incident_id": incident.incident_id if incident else None,
                "affected_questions": len(comparison.affected_questions),
                "triggered_metrics": sorted({t.metric for t in incident.triggers})
                if incident
                else [],
                "comparison": str(output / "comparison.json"),
                "investigation": str(output / "investigation.md"),
            }
        )
    )
    return 1 if incident else 0

"""Discover typed saved reports, never expose arbitrary workspace files."""

import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

from opsguard_eval.io import load_jsonl
from opsguard_eval.models import EvaluationReport, GoldenExample, Prediction
from opsguard_incidents.models import ComparisonReport
from opsguard_incidents.validation import validate_run
from opsguard_rag.retrieval_evaluation import RetrievalReport

MAX_BYTES = 5 * 1024 * 1024
MAX_FILES = 5000


def finite(value: Any) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(finite(v) for v in value.values())
    if isinstance(value, list):
        return all(finite(v) for v in value)
    return True


class ReportCatalog:
    def __init__(self, root: Path, golden_path: Path | None = None) -> None:
        self.root = root.resolve()
        self.golden_path = golden_path
        self.lock = RLock()
        self.entries: dict[str, dict[str, Any]] = {}
        self.paths: dict[str, Path] = {}
        self.golden: list[GoldenExample] = []
        self.payload: dict[str, Any] = {}
        self.refresh()

    def read(self, path: Path) -> bytes:
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("report is outside the configured report folder")
        with path.open("rb") as handle:
            content = handle.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError("report exceeds the 5 MiB display limit")
        return content

    def refresh(self) -> dict[str, Any]:
        with self.lock:
            runs, comparisons, issues = [], [], []
            showcase = False
            entries, paths = {}, {}
            self.golden = []
            if self.golden_path and self.golden_path.is_file():
                try:
                    self.golden = load_jsonl(self.golden_path, GoldenExample)
                except (ValueError, OSError):
                    issues.append(
                        {"file": "golden dataset", "message": "Reference questions unavailable."}
                    )
            files = sorted(self.root.rglob("*.json")) if self.root.is_dir() else []
            if len(files) > MAX_FILES:
                issues.append({"file": "reports", "message": "Showing the first 5000 JSON files."})
            for path in files[:MAX_FILES]:
                relative = path.relative_to(self.root).as_posix()
                if any(part.startswith(".") for part in Path(relative).parts):
                    continue
                if not path.resolve().is_relative_to(self.root):
                    continue
                item_id = hashlib.sha256(relative.encode()).hexdigest()[:24]
                try:
                    content = self.read(path)
                    data = json.loads(content)
                    if not isinstance(data, dict):
                        continue
                    if path == self.root / "showcase.json":
                        showcase = (
                            data.get("demo_version") == 1
                            and data.get("synthetic") is True
                            and data.get("generation_performed") is False
                        )
                        continue
                    if "comparison_id" in data:
                        report = ComparisonReport.model_validate_json(content)
                        kind = "comparison"
                    elif "aggregate_scores" in data and "total_evaluated_questions" in data:
                        schema = (
                            RetrievalReport
                            if data.get("report_type") == "retrieval_only"
                            else EvaluationReport
                        )
                        report = schema.model_validate_json(content)
                        kind = "run"
                    else:
                        continue  # Manifests, summaries, and standalone incident records.
                    if kind == "run":
                        manifest_path = path.parent / "manifest.json"
                        if manifest_path.is_file():
                            manifest = json.loads(self.read(manifest_path))
                            if not isinstance(manifest, dict) or (
                                manifest.get("run_id") != report.run_id
                                or manifest.get("status") != "completed"
                            ):
                                raise ValueError("report manifest is incomplete or mismatched")
                    record = report.model_dump(mode="json")
                    if not finite(record):
                        raise ValueError("nonfinite report value")
                    if report.timestamp.utcoffset() is None:
                        raise ValueError("report timestamp has no timezone")
                    entries[item_id] = {"kind": kind, "source": relative, "report": record}
                    paths[item_id] = path
                    if kind == "run":
                        ids = [q.question_id for q in report.per_question_scores]
                        if len(ids) != report.total_evaluated_questions or len(ids) != len(
                            set(ids)
                        ):
                            raise ValueError("report question count is inconsistent")
                        if (
                            isinstance(report, EvaluationReport)
                            and self.golden
                            and (
                                {q.dataset_version for q in self.golden} == {report.dataset_version}
                            )
                        ):
                            validate_run(report, self.golden, None)
                        runs.append(
                            {
                                "id": item_id,
                                "run_id": report.run_id,
                                "source": relative,
                                "name": report.configuration_name,
                                "timestamp": record["timestamp"],
                                "dataset_version": report.dataset_version,
                                "question_count": report.total_evaluated_questions,
                                "passed": report.passed,
                                "scores": record["aggregate_scores"],
                                "type": "retrieval_only"
                                if isinstance(report, RetrievalReport)
                                else "full",
                            }
                        )
                    else:
                        incident = report.incident
                        comparisons.append(
                            {
                                "id": item_id,
                                "comparison_id": report.comparison_id,
                                "source": relative,
                                "timestamp": record["timestamp"],
                                "baseline": report.baseline.configuration_name,
                                "current": report.current.configuration_name,
                                "dataset_version": report.dataset_version,
                                "incident_id": incident.incident_id if incident else None,
                                "affected_count": len(report.affected_questions),
                                "metrics": sorted({t.metric for t in incident.triggers})
                                if incident
                                else [],
                            }
                        )
                except (ValueError, OSError, TypeError, RecursionError):
                    entries.pop(item_id, None)
                    paths.pop(item_id, None)
                    issues.append(
                        {
                            "file": relative,
                            "message": "Unreadable, invalid, or oversized report skipped.",
                        }
                    )
            runs.sort(key=lambda r: datetime.fromisoformat(r["timestamp"]), reverse=True)
            comparisons.sort(key=lambda r: datetime.fromisoformat(r["timestamp"]), reverse=True)
            self.entries, self.paths = entries, paths
            self.payload = {
                "runs": runs,
                "comparisons": comparisons,
                "issues": issues,
                "refreshed_at": datetime.now(UTC).isoformat(),
                "showcase": showcase,
            }
            return self.payload

    def detail(self, item_id: str, kind: str) -> dict[str, Any] | None:
        with self.lock:
            item = self.entries.get(item_id)
            if not item or item["kind"] != kind:
                return None
            result = dict(item)
            if kind != "run":
                return result
            report = item["report"]
            golden = {
                q.question_id: q
                for q in self.golden
                if q.dataset_version == report["dataset_version"]
            }
            predictions = {}
            note = "Prediction file not attached; generated answers are unavailable."
            candidate = self.paths[item_id].parent / "predictions.jsonl"
            if report.get("report_type") != "retrieval_only" and candidate.is_file():
                try:
                    rows = (
                        load_jsonl(candidate, Prediction)
                        if len(self.read(candidate)) <= MAX_BYTES
                        else []
                    )
                    validate_run(
                        EvaluationReport.model_validate_json(json.dumps(report)),
                        list(golden.values()),
                        rows,
                    )
                    predictions = {p.question_id: p.model_dump() for p in rows}
                    note = "Attached predictions reproduce this report's scores."
                except (ValueError, OSError):
                    note = "Sibling predictions could not be verified; answers are not displayed."
            result["prediction_note"] = note
            result["questions"] = [
                {
                    **row,
                    "question": golden[row["question_id"]].question
                    if row["question_id"] in golden
                    else None,
                    "category": golden[row["question_id"]].category
                    if row["question_id"] in golden
                    else None,
                    "expected_answer": golden[row["question_id"]].expected_answer
                    if row["question_id"] in golden
                    else None,
                    "prediction": predictions.get(row["question_id"]),
                }
                for row in report["per_question_scores"]
            ]
            return result

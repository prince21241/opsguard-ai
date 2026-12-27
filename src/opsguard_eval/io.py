"""JSONL loading and cross-record integrity checks."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel

from .models import Document, EvaluationConfig, GoldenExample


def load_jsonl[T: BaseModel](path: Path, schema: type[T]) -> list[T]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(schema.model_validate_json(line))
        except ValueError as exc:
            raise ValueError(f"{path}:{number}: {exc}") from exc
    if not rows:
        raise ValueError(f"{path}: no records")
    return rows


def validate_golden(golden: list[GoldenExample], documents: list[Document]) -> None:
    if not golden or not documents:
        raise ValueError("golden dataset and documents must not be empty")
    if len({d.document_id for d in documents}) != len(documents):
        raise ValueError("duplicate document IDs")
    all_chunks = [c.chunk_id for d in documents for c in d.chunks]
    if len(set(all_chunks)) != len(all_chunks):
        raise ValueError("duplicate chunk IDs")
    if any(not d.synthetic for d in documents):
        raise ValueError("Phase 1 documents must be marked synthetic")
    if len({q.question_id for q in golden}) != len(golden):
        raise ValueError("duplicate golden question IDs")
    if len({q.dataset_version for q in golden}) != 1:
        raise ValueError("mixed dataset versions")
    evidence = {d.document_id: {c.chunk_id for c in d.chunks} for d in documents}
    for row in golden:
        if not set(row.expected_chunk_ids) <= evidence.get(row.source_document_id, set()):
            raise ValueError(f"{row.question_id}: unknown document or supporting chunk")


def write_report(path: Path, report: BaseModel) -> None:
    # Serialize first so invalid reports cannot damage existing files.
    payload = report.model_dump_json(indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_config(path: Path) -> EvaluationConfig:
    return EvaluationConfig.model_validate_json(path.read_text(encoding="utf-8"))

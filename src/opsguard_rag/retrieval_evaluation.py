"""Measure retrieval alone without producing or scoring model answers."""

from datetime import UTC, datetime
from statistics import mean
from typing import Literal
from uuid import uuid4

from opsguard_eval.models import GoldenExample, Model, ThresholdResult

from .models import RagConfig
from .retrieval import BM25Retriever


class RetrievalScores(Model):
    retrieval_recall: float
    retrieval_precision: float
    chunk_hit_rate: float


class RetrievalQuestionResult(Model):
    question_id: str
    retrieved_chunk_ids: list[str]
    scores: RetrievalScores


class RetrievalReport(Model):
    report_type: Literal["retrieval_only"] = "retrieval_only"
    generation_performed: Literal[False] = False
    run_id: str
    configuration_name: str
    dataset_version: str
    timestamp: datetime
    total_evaluated_questions: int
    aggregate_scores: RetrievalScores
    per_question_scores: list[RetrievalQuestionResult]
    threshold_results: dict[str, ThresholdResult]
    passed: bool


def evaluate_retrieval(
    golden: list[GoldenExample],
    retriever: BM25Retriever,
    config: RagConfig,
    thresholds: dict[str, float],
) -> RetrievalReport:
    if not golden or len({q.dataset_version for q in golden}) != 1:
        raise ValueError("retrieval evaluation needs a nonempty, single-version dataset")
    rows = []
    for q in golden:
        chunks = retriever.retrieve(q.question, config.retrieval)
        retrieved = {c.chunk_id for c in chunks}
        expected = set(q.expected_chunk_ids)
        relevant = retrieved & expected
        rows.append(
            RetrievalQuestionResult(
                question_id=q.question_id,
                retrieved_chunk_ids=[c.chunk_id for c in chunks],
                scores=RetrievalScores(
                    retrieval_recall=len(relevant) / len(expected),
                    retrieval_precision=len(relevant) / len(retrieved) if retrieved else 0.0,
                    chunk_hit_rate=float(bool(relevant)),
                ),
            )
        )
    keys = RetrievalScores.model_fields
    aggregate = RetrievalScores(**{key: mean(getattr(r.scores, key) for r in rows) for key in keys})
    gates = {
        key: ThresholdResult(
            minimum=thresholds[key],
            actual=getattr(aggregate, key),
            passed=getattr(aggregate, key) >= thresholds[key],
        )
        for key in keys
    }
    return RetrievalReport(
        run_id=str(uuid4()),
        configuration_name=config.name,
        dataset_version=golden[0].dataset_version,
        timestamp=datetime.now(UTC),
        total_evaluated_questions=len(golden),
        aggregate_scores=aggregate,
        per_question_scores=rows,
        threshold_results=gates,
        passed=all(g.passed for g in gates.values()),
    )

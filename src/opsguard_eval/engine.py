"""Deterministic scoring with macro aggregation and configurable gates."""

import re
import unicodedata
from datetime import UTC, datetime
from statistics import mean
from typing import Protocol
from uuid import uuid4

from .models import (
    EvaluationConfig,
    EvaluationReport,
    GoldenExample,
    Metrics,
    Prediction,
    QuestionResult,
    ThresholdResult,
)


def normalize_answer(answer: str) -> str:
    """Normalize Unicode, case, and whitespace; retain meaningful punctuation."""
    text = unicodedata.normalize("NFKC", answer).casefold()
    return re.sub(r"\s+", " ", text).strip()


def score_question(golden: GoldenExample, prediction: Prediction) -> Metrics:
    if golden.question_id != prediction.question_id:
        raise ValueError("cannot score a prediction for a different question ID")
    expected = set(golden.expected_chunk_ids)
    retrieved = set(prediction.retrieved_chunk_ids)
    cited = set(prediction.cited_chunk_ids)
    relevant = retrieved & expected
    return Metrics(
        answer_exact_match=float(
            normalize_answer(golden.expected_answer) == normalize_answer(prediction.answer)
        ),
        retrieval_recall=len(relevant) / len(expected),
        retrieval_precision=len(relevant) / len(retrieved) if retrieved else 0.0,
        chunk_hit_rate=float(bool(relevant)),
        citation_grounding=len(cited & retrieved & expected) / len(cited) if cited else 0.0,
    )


def evaluate(
    golden: list[GoldenExample], predictions: list[Prediction], config: EvaluationConfig
) -> EvaluationReport:
    if not golden:
        raise ValueError("golden dataset must not be empty")
    golden_ids = [q.question_id for q in golden]
    prediction_ids = [p.question_id for p in predictions]
    if len(set(golden_ids)) != len(golden_ids):
        raise ValueError("duplicate golden question IDs")
    if len(set(prediction_ids)) != len(prediction_ids):
        raise ValueError("duplicate prediction question IDs")
    if set(golden_ids) != set(prediction_ids):
        missing = sorted(set(golden_ids) - set(prediction_ids))
        extra = sorted(set(prediction_ids) - set(golden_ids))
        raise ValueError(f"prediction question IDs mismatch: missing={missing}, extra={extra}")
    versions = {q.dataset_version for q in golden}
    if len(versions) != 1:
        raise ValueError("mixed dataset versions")
    by_id = {p.question_id: p for p in predictions}
    thresholds = config.thresholds.model_dump()
    results = []
    for question in golden:
        scores = score_question(question, by_id[question.question_id])
        passed = all(v >= thresholds[k] for k, v in scores.model_dump().items())
        results.append(
            QuestionResult(question_id=question.question_id, scores=scores, passed=passed)
        )
    aggregate = Metrics(
        **{key: mean(getattr(row.scores, key) for row in results) for key in thresholds}
    )
    gates = {
        key: ThresholdResult(
            minimum=minimum,
            actual=getattr(aggregate, key),
            passed=getattr(aggregate, key) >= minimum,
        )
        for key, minimum in thresholds.items()
    }
    return EvaluationReport(
        run_id=str(uuid4()),
        dataset_version=next(iter(versions)),
        configuration_name=config.name,
        timestamp=datetime.now(UTC),
        total_evaluated_questions=len(results),
        aggregate_scores=aggregate,
        per_question_scores=results,
        failed_question_ids=[r.question_id for r in results if not r.passed],
        threshold_results=gates,
        passed=all(g.passed for g in gates.values()),
    )


class JudgeResult(Protocol):
    """Future judge results must expose a score and rationale."""

    score: float
    rationale: str


class AnswerJudge(Protocol):
    """Optional future extension; Phase 1 never invokes an external model."""

    def judge(
        self, question: GoldenExample, prediction: Prediction, evidence: dict[str, str]
    ) -> JudgeResult: ...

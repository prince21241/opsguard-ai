"""Reject inconsistent reports and predictions before incident detection."""

from math import isclose
from statistics import mean

from opsguard_eval.engine import evaluate
from opsguard_eval.models import (
    EvaluationConfig,
    EvaluationReport,
    GoldenExample,
    Metrics,
    Prediction,
)


def equal(left: float, right: float) -> bool:
    return isclose(left, right, rel_tol=0.0, abs_tol=1e-12)


def validate_run(
    report: EvaluationReport,
    golden: list[GoldenExample],
    predictions: list[Prediction] | None,
) -> None:
    if not golden:
        raise ValueError("golden dataset must not be empty")
    if not report.run_id.strip() or not report.configuration_name.strip():
        raise ValueError("report run ID and configuration name must not be blank")
    if report.timestamp.utcoffset() is None:
        raise ValueError("report timestamp must include a timezone")
    if {q.dataset_version for q in golden} != {report.dataset_version}:
        raise ValueError("report and golden dataset versions differ")
    ids = [q.question_id for q in report.per_question_scores]
    if len(set(ids)) != len(ids) or set(ids) != {q.question_id for q in golden}:
        raise ValueError("report question IDs must be unique and exactly match the golden dataset")
    if report.total_evaluated_questions != len(ids):
        raise ValueError("report total does not match its per-question records")
    keys = Metrics.model_fields
    if set(report.threshold_results) != set(keys):
        raise ValueError("report must contain all five metric thresholds")
    for key in keys:
        score = getattr(report.aggregate_scores, key)
        gate = report.threshold_results[key]
        if not equal(score, mean(getattr(row.scores, key) for row in report.per_question_scores)):
            raise ValueError(f"report aggregate does not match question scores: {key}")
        if not equal(gate.actual, score) or gate.passed != (score >= gate.minimum):
            raise ValueError(f"report threshold result is inconsistent: {key}")
    if report.passed != all(g.passed for g in report.threshold_results.values()):
        raise ValueError("report overall status does not match its threshold results")
    failures = []
    for row in report.per_question_scores:
        passed = all(getattr(row.scores, k) >= report.threshold_results[k].minimum for k in keys)
        if row.passed != passed:
            raise ValueError(f"report question status is inconsistent: {row.question_id}")
        if not passed:
            failures.append(row.question_id)
    if len(set(report.failed_question_ids)) != len(report.failed_question_ids) or (
        set(failures) != set(report.failed_question_ids)
    ):
        raise ValueError("report failed question IDs are inconsistent")
    if predictions is not None:
        config = EvaluationConfig(
            name=report.configuration_name,
            thresholds=Metrics(**{k: report.threshold_results[k].minimum for k in keys}),
        )
        rescored = evaluate(golden, predictions, config)
        expected = {r.question_id: r.scores for r in rescored.per_question_scores}
        for row in report.per_question_scores:
            if any(
                not equal(getattr(row.scores, k), getattr(expected[row.question_id], k))
                for k in keys
            ):
                raise ValueError(f"predictions do not reproduce report scores: {row.question_id}")

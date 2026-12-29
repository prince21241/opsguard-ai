"""Deterministic run comparison; evidence supports investigation, not proven cause."""

from datetime import UTC, datetime
from uuid import uuid4

from opsguard_eval.io import validate_golden
from opsguard_eval.models import Document, EvaluationReport, GoldenExample, Metrics, Prediction

from .models import (
    ChunkEvidence,
    ComparisonReport,
    IncidentPolicy,
    IncidentRecord,
    MetricChange,
    QuestionInvestigation,
    QuestionSnapshot,
    RunReference,
    Trigger,
)
from .validation import equal, validate_run


def snapshot(
    question: GoldenExample,
    scores: Metrics,
    prediction: Prediction | None,
    chunks: dict[str, tuple[str, str]],
) -> QuestionSnapshot:
    expected = set(question.expected_chunk_ids)
    retrieved = set(prediction.retrieved_chunk_ids) if prediction else set()
    cited = set(prediction.cited_chunk_ids) if prediction else set()
    evidence = []
    for chunk_id in sorted(expected | retrieved | cited):
        doc_id, text = chunks.get(chunk_id, (None, None))
        evidence.append(
            ChunkEvidence(
                chunk_id=chunk_id,
                document_id=doc_id,
                text=text,
                expected=chunk_id in expected,
                retrieved=chunk_id in retrieved if prediction else None,
                cited=chunk_id in cited if prediction else None,
            )
        )
    return QuestionSnapshot(
        scores=scores,
        prediction_available=prediction is not None,
        answer=prediction.answer if prediction else None,
        evidence=evidence,
    )


def compare_runs(
    baseline: EvaluationReport,
    current: EvaluationReport,
    policy: IncidentPolicy,
    golden: list[GoldenExample],
    documents: list[Document],
    baseline_predictions: list[Prediction] | None = None,
    current_predictions: list[Prediction] | None = None,
) -> ComparisonReport:
    validate_golden(golden, documents)
    validate_run(baseline, golden, baseline_predictions)
    validate_run(current, golden, current_predictions)
    for key in Metrics.model_fields:
        if baseline.threshold_results[key].minimum != current.threshold_results[key].minimum:
            raise ValueError("run thresholds differ; compare evaluations using the same thresholds")
    changes = {}
    triggers = []
    for key in Metrics.model_fields:
        before = getattr(baseline.aggregate_scores, key)
        after = getattr(current.aggregate_scores, key)
        drop = max(0.0, before - after)
        allowed = getattr(policy.max_allowed_drop, key)
        minimum = current.threshold_results[key].minimum
        monitored = key in policy.monitored_metrics
        drop_triggered = monitored and drop > allowed and not equal(drop, allowed)
        threshold_triggered = monitored and policy.trigger_on_threshold_failure and after < minimum
        changes[key] = MetricChange(
            baseline=before,
            current=after,
            delta=after - before,
            drop=drop,
            max_allowed_drop=allowed,
            minimum=minimum,
            monitored=monitored,
            drop_triggered=drop_triggered,
            threshold_triggered=threshold_triggered,
        )
        if drop_triggered:
            triggers.append(Trigger(metric=key, reason="metric_drop", observed=drop, limit=allowed))
        if threshold_triggered:
            triggers.append(
                Trigger(metric=key, reason="threshold_breach", observed=after, limit=minimum)
            )
    before_scores = {q.question_id: q.scores for q in baseline.per_question_scores}
    after_scores = {q.question_id: q.scores for q in current.per_question_scores}
    before_predictions = {p.question_id: p for p in baseline_predictions or []}
    after_predictions = {p.question_id: p for p in current_predictions or []}
    chunks = {c.chunk_id: (d.document_id, c.text) for d in documents for c in d.chunks}
    affected = []
    for question in golden:
        qid = question.question_id
        before, after = before_scores[qid], after_scores[qid]
        regressed = [
            key
            for key, change in changes.items()
            if change.drop_triggered
            and getattr(after, key) < getattr(before, key)
            and not equal(getattr(after, key), getattr(before, key))
        ]
        breached = [
            key
            for key, change in changes.items()
            if change.threshold_triggered and getattr(after, key) < change.minimum
        ]
        if not regressed and not breached:
            continue
        affected.append(
            QuestionInvestigation(
                question_id=qid,
                question=question.question,
                category=question.category,
                expected_answer=question.expected_answer,
                expected_chunk_ids=question.expected_chunk_ids,
                regressed_metrics=regressed,
                breached_metrics=breached,
                baseline=snapshot(question, before, before_predictions.get(qid), chunks),
                current=snapshot(question, after, after_predictions.get(qid), chunks),
            )
        )
    now = datetime.now(UTC)
    hints = []
    triggered_metrics = {t.metric for t in triggers}
    if triggered_metrics & {"retrieval_recall", "retrieval_precision", "chunk_hit_rate"}:
        hints.append(
            "Inspect corpus, index, document filters, and query matching; "
            "retrieval scores regressed or breached thresholds."
        )
    if "citation_grounding" in triggered_metrics:
        hints.append(
            "Compare cited IDs with retrieved and expected IDs; "
            "review alternate valid evidence before concluding a citation is false."
        )
    if "answer_exact_match" in triggered_metrics:
        hints.append(
            "Review answer meaning and factual details; "
            "exact-match differences can be valid paraphrases."
        )
    if triggers and (baseline_predictions is None or current_predictions is None):
        hints.append(
            "Prediction data is unavailable for at least one run; "
            "attach predictions to inspect actual answers and evidence IDs."
        )
    incident = (
        IncidentRecord(
            incident_id=str(uuid4()),
            detected_at=now,
            triggers=triggers,
            affected_question_ids=[q.question_id for q in affected],
            investigation_hints=hints,
        )
        if triggers
        else None
    )
    return ComparisonReport(
        comparison_id=str(uuid4()),
        timestamp=now,
        dataset_version=current.dataset_version,
        baseline=RunReference(
            run_id=baseline.run_id,
            configuration_name=baseline.configuration_name,
            timestamp=baseline.timestamp,
        ),
        current=RunReference(
            run_id=current.run_id,
            configuration_name=current.configuration_name,
            timestamp=current.timestamp,
        ),
        policy=policy,
        metric_changes=changes,
        affected_questions=affected,
        incident=incident,
    )

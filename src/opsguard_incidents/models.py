"""Incident policy, observed metric changes, and investigation contracts."""

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from opsguard_eval.models import Identifier, Metrics, Model, Score

MetricName = Literal[
    "answer_exact_match",
    "retrieval_recall",
    "retrieval_precision",
    "chunk_hit_rate",
    "citation_grounding",
]


class IncidentPolicy(Model):
    name: Identifier
    monitored_metrics: list[MetricName] = Field(min_length=1)
    max_allowed_drop: Metrics
    trigger_on_threshold_failure: bool = True

    @field_validator("monitored_metrics")
    @classmethod
    def unique_metrics(cls, value: list[MetricName]) -> list[MetricName]:
        if len(value) != len(set(value)):
            raise ValueError("monitored metrics must be unique")
        return value


class RunReference(Model):
    run_id: Identifier
    configuration_name: Identifier
    timestamp: datetime


class MetricChange(Model):
    baseline: Score
    current: Score
    delta: float
    drop: Score
    max_allowed_drop: Score
    minimum: Score
    monitored: bool
    drop_triggered: bool
    threshold_triggered: bool


class Trigger(Model):
    metric: MetricName
    reason: Literal["metric_drop", "threshold_breach"]
    observed: Score
    limit: Score


class ChunkEvidence(Model):
    chunk_id: Identifier
    document_id: str | None
    text: str | None
    expected: bool
    retrieved: bool | None
    cited: bool | None


class QuestionSnapshot(Model):
    scores: Metrics
    prediction_available: bool
    answer: str | None
    evidence: list[ChunkEvidence]


class QuestionInvestigation(Model):
    question_id: Identifier
    question: Identifier
    category: Identifier
    expected_answer: Identifier
    expected_chunk_ids: list[Identifier]
    regressed_metrics: list[MetricName]
    breached_metrics: list[MetricName]
    baseline: QuestionSnapshot
    current: QuestionSnapshot


class IncidentRecord(Model):
    incident_id: Identifier
    status: Literal["open"] = "open"
    detected_at: datetime
    triggers: list[Trigger]
    affected_question_ids: list[Identifier]
    investigation_hints: list[str]
    comparison_file: str = "comparison.json"
    investigation_file: str = "investigation.md"


class ComparisonReport(Model):
    comparison_id: Identifier
    timestamp: datetime
    dataset_version: Identifier
    baseline: RunReference
    current: RunReference
    policy: IncidentPolicy
    metric_changes: dict[str, MetricChange]
    affected_questions: list[QuestionInvestigation]
    incident: IncidentRecord | None
    source_sha256: dict[str, str] = Field(default_factory=dict)

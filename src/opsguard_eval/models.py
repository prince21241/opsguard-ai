"""Strict input and report contracts."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Chunk(Model):
    chunk_id: Identifier
    text: Identifier


class Document(Model):
    document_id: Identifier
    title: Identifier
    synthetic: bool
    chunks: list[Chunk] = Field(min_length=1)


class GoldenExample(Model):
    question_id: Identifier
    question: Identifier
    expected_answer: Identifier
    source_document_id: Identifier
    expected_chunk_ids: list[Identifier] = Field(min_length=1)
    category: Identifier
    dataset_version: Identifier

    @field_validator("expected_chunk_ids")
    @classmethod
    def unique_evidence(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("expected chunk IDs must be unique")
        return value


class Prediction(Model):
    question_id: Identifier
    answer: str
    retrieved_chunk_ids: list[Identifier]
    cited_chunk_ids: list[Identifier]


class Metrics(Model):
    answer_exact_match: Score
    retrieval_recall: Score
    retrieval_precision: Score
    chunk_hit_rate: Score
    citation_grounding: Score


class EvaluationConfig(Model):
    name: Identifier
    thresholds: Metrics


class QuestionResult(Model):
    question_id: Identifier
    scores: Metrics
    passed: bool


class ThresholdResult(Model):
    minimum: Score
    actual: Score
    passed: bool


class EvaluationReport(Model):
    run_id: str
    dataset_version: str
    configuration_name: str
    timestamp: datetime
    total_evaluated_questions: int
    aggregate_scores: Metrics
    per_question_scores: list[QuestionResult]
    failed_question_ids: list[str]
    threshold_results: dict[str, ThresholdResult]
    passed: bool

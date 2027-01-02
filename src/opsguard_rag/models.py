"""Phase 2 contracts; golden answers never enter the generation interface."""

from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, field_validator

from opsguard_eval.models import Identifier, Model

PositiveFloat = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class RetrievalConfig(Model):
    top_k: int = Field(default=3, ge=1, le=50)
    document_ids: list[Identifier] | None = None
    min_score: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class GenerationConfig(Model):
    provider: Literal["openai"] = "openai"
    model: Identifier
    base_url: Identifier
    api_key_env: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")] = (
        "OPENAI_API_KEY"
    )
    timeout_seconds: PositiveFloat = 60.0
    max_tokens: int = Field(default=512, ge=64, le=4096)
    reasoning_effort: Literal["none", "low", "medium", "high"] = "none"

    @field_validator("base_url")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        url = urlsplit(value)
        # Accessing port validates malformed or out-of-range port values.
        _ = url.port
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("base_url must be an API base URL without credentials or query")
        if url.scheme != "https" and not (
            url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("hosted API endpoints require HTTPS")
        return value.rstrip("/")


class BedrockGenerationConfig(Model):
    provider: Literal["bedrock"]
    model: Literal["amazon.nova-micro-v1:0"] = "amazon.nova-micro-v1:0"
    region: Literal["us-east-1"] = "us-east-1"
    profile: Identifier | None = None
    timeout_seconds: PositiveFloat = 60.0
    max_tokens: int = Field(default=256, ge=64, le=512)
    budget_usd: float = Field(default=1.0, gt=0, le=1, allow_inf_nan=False)
    ledger_path: Identifier = "reports/bedrock/spending.json"
    max_requests: int = Field(default=100, ge=1, le=100)


class RagConfig(Model):
    name: Identifier
    retrieval: RetrievalConfig
    generation: GenerationConfig | BedrockGenerationConfig


class Question(Model):
    question_id: Identifier
    question: Identifier


class RetrievedChunk(Model):
    document_id: Identifier
    chunk_id: Identifier
    text: Identifier
    score: float = Field(ge=0, allow_inf_nan=False)


class GeneratedAnswer(Model):
    answer: Identifier
    cited_chunk_ids: list[Identifier]
    abstained: bool


class GenerationResult(Model):
    response: GeneratedAnswer
    model: Identifier
    prompt_version: Identifier
    latency_ms: float = Field(ge=0, allow_inf_nan=False)
    usage: dict[str, int] = Field(default_factory=dict)

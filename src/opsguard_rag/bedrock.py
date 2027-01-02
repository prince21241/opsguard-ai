"""Optional Bedrock Converse adapter and fail-closed local estimated spending guard."""

import json
import os
import tempfile
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path
from time import perf_counter

from pydantic import Field

from opsguard_eval.models import Model

from .generation import PROMPT_VERSION, SYSTEM_PROMPT, GenerationError
from .models import (
    BedrockGenerationConfig,
    GeneratedAnswer,
    GenerationResult,
    Question,
    RetrievedChunk,
)

# US East Nova Micro on-demand rates: $0.035/M input, $0.14/M output.
# Integer nanodollars avoid rounding down individual requests. Reserve twice
# one token per UTF-8 byte plus 2,048 overhead tokens and the full output limit.
INPUT_NANODOLLARS = 35
OUTPUT_NANODOLLARS = 140
MAX_INPUT_BYTES = 16_384


class SpendingLedger(Model):
    version: int = Field(ge=1, le=1)
    reserved_nanodollars: int = Field(ge=0, le=1_000_000_000)
    requests: int = Field(ge=0, le=100)


def reserve(config: BedrockGenerationConfig, input_bytes: int) -> None:
    """Persist the entire reservation before allowing any SDK activity."""
    if input_bytes > MAX_INPUT_BYTES:
        raise GenerationError("Bedrock input exceeds the 16 KiB local limit")
    cost = 2 * ((input_bytes + 2048) * INPUT_NANODOLLARS + config.max_tokens * OUTPUT_NANODOLLARS)
    budget = int(
        (Decimal(str(config.budget_usd)) * 1_000_000_000).to_integral_value(rounding=ROUND_FLOOR)
    )
    path = Path(config.ledger_path).resolve()
    lock = path.with_name(path.name + ".lock")
    temporary = None
    acquired = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        acquired = True
        os.close(fd)
        ledger = (
            SpendingLedger.model_validate_json(path.read_text(encoding="utf-8"))
            if path.exists()
            else SpendingLedger(version=1, reserved_nanodollars=0, requests=0)
        )
        if ledger.requests >= config.max_requests:
            raise GenerationError("Bedrock local request limit reached; no request sent")
        if ledger.reserved_nanodollars + cost > budget:
            raise GenerationError("Bedrock estimated spending budget exhausted; no request sent")
        ledger = SpendingLedger(
            version=1,
            reserved_nanodollars=ledger.reserved_nanodollars + cost,
            requests=ledger.requests + 1,
        )
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(ledger.model_dump_json(indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except GenerationError:
        raise
    except (OSError, ValueError):
        raise GenerationError("Bedrock spending ledger unavailable, locked, or invalid") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if acquired:
            lock.unlink(missing_ok=True)


class BedrockGenerator:
    def __init__(self, config: BedrockGenerationConfig, *, client=None) -> None:
        self.config = config
        self.client = client

    def _client(self):
        if self.client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError:
                raise GenerationError(
                    "Bedrock requires the optional bedrock dependency; see docs/bedrock.md"
                ) from None
            self.client = boto3.Session(profile_name=self.config.profile).client(
                "bedrock-runtime",
                region_name=self.config.region,
                config=Config(
                    connect_timeout=self.config.timeout_seconds,
                    read_timeout=self.config.timeout_seconds,
                    retries={"total_max_attempts": 1, "mode": "standard"},
                ),
            )
        return self.client

    def generate(self, question: Question, chunks: list[RetrievedChunk]) -> GenerationResult:
        content = json.dumps(
            {
                "question": question.question,
                "evidence": [
                    {"chunk_id": c.chunk_id, "document_id": c.document_id, "text": c.text}
                    for c in chunks
                ],
            },
            ensure_ascii=False,
        )
        size = len((SYSTEM_PROMPT + content).encode("utf-8"))
        reserve(self.config, size)
        started = perf_counter()
        try:
            data = self._client().converse(
                modelId=self.config.model,
                system=[{"text": SYSTEM_PROMPT}],
                messages=[{"role": "user", "content": [{"text": content}]}],
                inferenceConfig={"maxTokens": self.config.max_tokens, "temperature": 0},
            )
        except GenerationError:
            raise
        except Exception:
            # SDK errors can contain request details; do not expose them.
            raise GenerationError(
                "Bedrock request failed; reservation retained; no retry"
            ) from None
        try:
            if data["stopReason"] != "end_turn":
                raise ValueError("incomplete or refused response")
            message = data["output"]["message"]
            if message["role"] != "assistant":
                raise ValueError("unexpected role")
            parts = message["content"]
            if not parts or any(set(part) != {"text"} for part in parts):
                raise ValueError("unexpected content")
            result = GeneratedAnswer.model_validate_json("".join(p["text"] for p in parts))
            usage = {
                target: data.get("usage", {}).get(source)
                for source, target in (
                    ("inputTokens", "input_tokens"),
                    ("outputTokens", "output_tokens"),
                    ("totalTokens", "total_tokens"),
                )
                if type(data.get("usage", {}).get(source)) is int and data["usage"][source] >= 0
            }
            return GenerationResult(
                response=result,
                model=self.config.model,
                prompt_version=PROMPT_VERSION,
                latency_ms=(perf_counter() - started) * 1000,
                usage=usage,
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            raise GenerationError("Bedrock returned an invalid or incomplete answer") from None

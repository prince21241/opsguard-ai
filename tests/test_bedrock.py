"""All Bedrock responses are mocked; no AWS SDK or credentials required."""

import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from opsguard_rag.bedrock import BedrockGenerator, SpendingLedger
from opsguard_rag.cli import make_generator
from opsguard_rag.generation import GenerationError
from opsguard_rag.models import BedrockGenerationConfig, Question, RagConfig, RetrievedChunk


@pytest.fixture
def config(tmp_path):
    return BedrockGenerationConfig(provider="bedrock", ledger_path=str(tmp_path / "cost.json"))


@pytest.fixture
def response():
    return {
        "stopReason": "end_turn",
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "text": json.dumps(
                            {
                                "answer": "No prepayment penalty.",
                                "cited_chunk_ids": ["invented-id"],
                                "abstained": False,
                            }
                        )
                    }
                ],
            }
        },
        "usage": {"inputTokens": 100, "outputTokens": 20, "totalTokens": 120},
    }


def question():
    return Question(question_id="q-test", question="Is there a prepayment penalty?")


def ledger(config):
    from pathlib import Path

    return SpendingLedger.model_validate_json(Path(config.ledger_path).read_text())


def test_converse_contract_and_reservation(config, response):
    client = Mock()
    client.converse.return_value = response
    generator = BedrockGenerator(config, client=client)
    chunks = [RetrievedChunk(document_id="policy", chunk_id="p1", text="No penalty.", score=1.0)]
    result = generator.generate(question(), chunks)
    assert result.response.cited_chunk_ids == ["invented-id"]  # evaluator must see bad IDs
    assert result.usage == {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    payload = client.converse.call_args.kwargs
    assert payload["modelId"] == "amazon.nova-micro-v1:0"
    assert payload["inferenceConfig"]["maxTokens"] == 256
    content = json.loads(payload["messages"][0]["content"][0]["text"])
    assert set(content) == {"question", "evidence"}
    assert content["evidence"][0]["chunk_id"] == "p1"
    assert ledger(config).requests == 1
    assert ledger(config).reserved_nanodollars > 0


@pytest.mark.parametrize("kind", ["timeout", "truncated", "json", "schema", "tool"])
def test_failure_keeps_reservation_and_never_retries(config, response, kind):
    client = Mock()
    if kind == "timeout":
        client.converse.side_effect = TimeoutError("secret provider details")
    else:
        if kind == "truncated":
            response["stopReason"] = "max_tokens"
        elif kind == "json":
            response["output"]["message"]["content"] = [{"text": "not json"}]
        elif kind == "schema":
            response["output"]["message"]["content"] = [{"text": '{"answer":"wrong"}'}]
        else:
            response["output"]["message"]["content"] = [{"toolUse": {}}]
        client.converse.return_value = response
    with pytest.raises(GenerationError) as error:
        BedrockGenerator(config, client=client).generate(question(), [])
    assert "secret" not in str(error.value)
    assert client.converse.call_count == 1
    assert ledger(config).requests == 1


@pytest.mark.parametrize("reason", ["budget", "requests", "corrupt", "lock", "input"])
def test_guard_blocks_before_client_creation(config, monkeypatch, reason):
    from pathlib import Path

    path = Path(config.ledger_path)
    if reason == "budget":
        path.write_text(
            SpendingLedger(
                version=1, reserved_nanodollars=999_999_999, requests=0
            ).model_dump_json()
        )
    elif reason == "requests":
        path.write_text(
            SpendingLedger(version=1, reserved_nanodollars=0, requests=100).model_dump_json()
        )
    elif reason == "corrupt":
        path.write_text('{"reserved_nanodollars": -1}')
    elif reason == "lock":
        path.with_name(path.name + ".lock").touch()
    generator = BedrockGenerator(config)
    factory = Mock(side_effect=AssertionError("SDK must not be used"))
    monkeypatch.setattr(generator, "_client", factory)
    q = Question(question_id="q", question="x" * 17000) if reason == "input" else question()
    with pytest.raises(GenerationError):
        generator.generate(q, [])
    factory.assert_not_called()
    if reason == "lock":
        assert path.with_name(path.name + ".lock").exists()


def test_persistent_cumulative_guard(config, response):
    client = Mock()
    client.converse.return_value = response
    BedrockGenerator(config, client=client).generate(question(), [])
    first = ledger(config).reserved_nanodollars
    BedrockGenerator(config, client=client).generate(question(), [])
    assert ledger(config).reserved_nanodollars == first * 2
    assert ledger(config).requests == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("budget_usd", 1.01),
        ("budget_usd", float("nan")),
        ("max_requests", 101),
        ("model", "unpriced-model"),
        ("region", "us-west-2"),
        ("max_tokens", 513),
    ],
)
def test_unsupported_settings_fail_closed(field, value):
    with pytest.raises(ValidationError):
        BedrockGenerationConfig(provider="bedrock", **{field: value})


def test_configuration_routing_without_sdk():
    from pathlib import Path

    old = RagConfig.model_validate_json(Path("configs/rag_healthy.json").read_text())
    assert old.generation.provider == "openai"
    new = RagConfig.model_validate_json(Path("configs/rag_bedrock.json").read_text())
    assert isinstance(make_generator(new.generation), BedrockGenerator)


def test_disk_failure_prevents_request(config, monkeypatch):
    monkeypatch.setattr("opsguard_rag.bedrock.os.replace", Mock(side_effect=OSError("disk full")))
    client = Mock()
    with pytest.raises(GenerationError):
        BedrockGenerator(config, client=client).generate(question(), [])
    client.converse.assert_not_called()


def test_sdk_profile_region_timeouts_and_no_retries(config, response, monkeypatch):
    import sys
    from types import SimpleNamespace

    client = Mock()
    client.converse.side_effect = lambda **kwargs: (
        response if ledger(config).requests == 1 else pytest.fail("reservation missing")
    )
    session = Mock()
    session.return_value.client.return_value = client
    sdk_config = Mock()
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(Session=session))
    monkeypatch.setitem(sys.modules, "botocore.config", SimpleNamespace(Config=sdk_config))
    BedrockGenerator(config).generate(question(), [])
    session.assert_called_once_with(profile_name=None)
    assert session.return_value.client.call_args.kwargs["region_name"] == "us-east-1"
    assert sdk_config.call_args.kwargs["retries"]["total_max_attempts"] == 1
    assert sdk_config.call_args.kwargs["read_timeout"] == 60.0


def test_cli_benchmark_stops_at_limit_and_preserves_partial_artifacts(
    config,
    response,
    tmp_path,
    monkeypatch,
):
    from pathlib import Path

    from opsguard_rag.cli import main

    client = Mock()
    client.converse.return_value = response
    config = config.model_copy(update={"max_requests": 1})
    monkeypatch.setattr(
        "opsguard_rag.cli.BedrockGenerator", lambda c: BedrockGenerator(c, client=client)
    )
    rag = RagConfig.model_validate_json(Path("configs/rag_bedrock.json").read_text())
    rag.generation = config
    config_path = tmp_path / "config.json"
    config_path.write_text(rag.model_dump_json())
    output = tmp_path / "run"
    assert (
        main(
            [
                "benchmark",
                "--config",
                str(config_path),
                "--output-dir",
                str(output),
                "--env-file",
                str(tmp_path / "no-env"),
            ]
        )
        == 2
    )
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["completed_questions"] == 1
    assert not (output / "report.json").exists()
    assert client.converse.call_count == 1


def test_empty_ledger_is_not_treated_as_new(config):
    from pathlib import Path

    Path(config.ledger_path).write_text("{}")
    client = Mock()
    with pytest.raises(GenerationError):
        BedrockGenerator(config, client=client).generate(question(), [])
    client.converse.assert_not_called()

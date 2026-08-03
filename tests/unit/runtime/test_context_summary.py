import json

import pytest

from insightflow.runtime.context import ContextManager
from insightflow.runtime.context_types import ContextBudgetPolicy
from insightflow.runtime.messages import Message, Role, ToolCall, Usage
from insightflow.runtime.summary import ContextSummary, SummaryResponse
from tests.fakes.summary_model import FakeSummaryModel


def summary_response(*, evidence_ids: list[str] | None = None) -> SummaryResponse:
    return SummaryResponse(
        summary=ContextSummary(
            objective="Research agent memory",
            completed_steps=["Searched primary sources"],
            key_decisions=["Prefer verified evidence"],
            evidence_ids=evidence_ids or ["ev-1"],
        ),
        usage=Usage(input_tokens=120, output_tokens=30),
    )


def pressured_messages() -> list[Message]:
    messages = [
        Message(role=Role.SYSTEM, content="system policy"),
        Message(role=Role.USER, content="Research agent memory"),
    ]
    for index in range(4):
        call_id = f"call-{index}"
        messages.extend(
            [
                Message(
                    role=Role.ASSISTANT,
                    tool_calls=[
                        ToolCall(
                            id=call_id,
                            name="search_web",
                            arguments={"query": f"memory {index}"},
                        )
                    ],
                ),
                Message(
                    role=Role.TOOL,
                    name="search_web",
                    tool_call_id=call_id,
                    content=json.dumps(
                        {
                            "evidence_id": "ev-1" if index < 2 else f"ev-{index}",
                            "url": f"https://example.com/{index}",
                            "published_at": "2026-08-03T10:00:00Z",
                            "authorization": "Bearer secret",
                            "headers": {"cookie": "private"},
                            "body": "research body",
                        }
                    ),
                ),
            ]
        )
    return messages


def semantic_policy() -> ContextBudgetPolicy:
    return ContextBudgetPolicy(model_context_window=1_000, output_reserve_tokens=100)


@pytest.mark.asyncio
async def test_summary_model_never_receives_secrets_or_headers() -> None:
    fake = FakeSummaryModel(summary_response())
    manager = ContextManager(policy=semantic_policy(), summary_model=fake)

    result = await manager.compact(pressured_messages(), last_input_tokens=800)
    request_json = fake.requests[0].model_dump_json()

    assert result.strategy == "semantic"
    assert "secret" not in request_json
    assert "private" not in request_json
    assert "headers" not in request_json.lower()


@pytest.mark.asyncio
async def test_unknown_summary_evidence_uses_deterministic_fallback() -> None:
    fake = FakeSummaryModel(summary_response(evidence_ids=["invented"]))
    manager = ContextManager(policy=semantic_policy(), summary_model=fake)

    result = await manager.compact(pressured_messages(), last_input_tokens=800)
    serialized = "\n".join(message.content or "" for message in result.messages)

    assert result.strategy == "fallback"
    assert "invented" not in serialized
    assert "ev-1" in serialized


@pytest.mark.asyncio
async def test_identical_safe_transcript_uses_summary_cache() -> None:
    fake = FakeSummaryModel(summary_response())
    manager = ContextManager(policy=semantic_policy(), summary_model=fake)
    messages = pressured_messages()

    first = await manager.compact(messages, last_input_tokens=800)
    second = await manager.compact(messages, last_input_tokens=800)

    assert first.cache_hit is False
    assert second.cache_hit is True
    assert len(fake.requests) == 1


@pytest.mark.asyncio
async def test_summary_provider_failure_uses_deterministic_fallback() -> None:
    fake = FakeSummaryModel(RuntimeError("provider leaked secret"))
    manager = ContextManager(policy=semantic_policy(), summary_model=fake)

    result = await manager.compact(pressured_messages(), last_input_tokens=800)

    assert result.strategy == "fallback"

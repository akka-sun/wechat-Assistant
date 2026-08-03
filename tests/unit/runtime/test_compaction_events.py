from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from pydantic import BaseModel

from insightflow.domain.models import AgentRequest
from insightflow.runtime.context import ContextManager
from insightflow.runtime.context_types import ContextBudgetPolicy
from insightflow.runtime.errors import ContextBudgetExceeded
from insightflow.runtime.events import InMemoryEventSink
from insightflow.runtime.loop import AgentRuntime
from insightflow.runtime.messages import Message, ModelResponse, Role, ToolCall, Usage
from insightflow.runtime.summary import ContextSummary, SummaryResponse
from insightflow.runtime.tools import ToolRegistry, ToolSpec
from tests.fakes.model import FakeModel
from tests.fakes.summary_model import FakeSummaryModel


class SearchInput(BaseModel):
    query: str


def tool_response(call_id: str) -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=Role.ASSISTANT,
            tool_calls=[
                ToolCall(id=call_id, name="search_items", arguments={"query": "memory"})
            ],
        ),
        usage=Usage(input_tokens=800, output_tokens=20),
        finish_reason="tool_calls",
    )


def final_response() -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=Role.ASSISTANT,
            content='{"title":"Update","summary":"Found",'
            '"claims":[],"output_type":"digest"}',
        ),
        usage=Usage(input_tokens=500, output_tokens=30),
        finish_reason="stop",
    )


def summary_model() -> FakeSummaryModel:
    return FakeSummaryModel(
        SummaryResponse(
            summary=ContextSummary(
                objective="Find updates",
                completed_steps=["Searched local items"],
                evidence_ids=["ev-1"],
            ),
            usage=Usage(input_tokens=100, output_tokens=25),
        )
    )


def registry(*, large: bool = False) -> ToolRegistry:
    async def search(arguments: SearchInput) -> dict[str, Any]:
        return {
            "evidence_id": "ev-1",
            "url": "https://example.com/ev-1",
            "published_at": "2026-08-03T10:00:00Z",
            "body": arguments.query + ("x" * 10_000 if large else " result"),
        }

    tools = ToolRegistry()
    tools.register(
        ToolSpec(
            name="search_items",
            description="Search items",
            input_model=SearchInput,
            handler=search,
        )
    )
    return tools


def request() -> AgentRequest:
    return AgentRequest(run_id="trace-compact", user_id="user-1", objective="Find updates")


class FakeArtifactStore:
    async def persist(
        self,
        trace_id: str,
        tool_name: str,
        content: str,
        evidence_ids: list[str],
    ) -> SimpleNamespace:
        return SimpleNamespace(
            id=uuid4(),
            size_bytes=len(content.encode()),
            evidence_ids=evidence_ids,
        )


@pytest.mark.asyncio
async def test_summary_call_does_not_consume_primary_model_turn() -> None:
    primary = FakeModel([tool_response("call-1"), final_response()])
    summarizer = summary_model()
    events = InMemoryEventSink()
    context = ContextManager(
        policy=ContextBudgetPolicy(model_context_window=1_000, output_reserve_tokens=100),
        summary_model=summarizer,
    )
    runtime = AgentRuntime(
        model=primary,
        tools=registry(),
        context_manager=context,
        event_sink=events,
    )

    result = await runtime.run(request())
    event_json = "\n".join(event.model_dump_json() for event in events.events)

    assert result.title == "Update"
    assert len(primary.requests) == 2
    assert len(summarizer.requests) == 1
    assert "context_compaction_started" in event_json
    assert "context_compaction_completed" in event_json
    assert "memory result" not in event_json


@pytest.mark.asyncio
async def test_two_semantic_compactions_still_over_budget_raise() -> None:
    primary = FakeModel([tool_response("call-1"), tool_response("call-2")])
    summarizer = summary_model()
    context = ContextManager(
        policy=ContextBudgetPolicy(model_context_window=1_000, output_reserve_tokens=100),
        summary_model=summarizer,
    )
    runtime = AgentRuntime(
        model=primary,
        tools=registry(large=True),
        context_manager=context,
    )

    with pytest.raises(ContextBudgetExceeded, match="after two semantic compactions"):
        await runtime.run(request())

    assert len(primary.requests) == 2
    assert len(summarizer.requests) == 2


@pytest.mark.asyncio
async def test_runtime_emits_artifact_count_without_artifact_content() -> None:
    primary = FakeModel([tool_response("call-1"), final_response()])
    events = InMemoryEventSink()
    context = ContextManager(
        policy=ContextBudgetPolicy(
            model_context_window=1_000,
            output_reserve_tokens=100,
            artifact_threshold_bytes=100,
        ),
        summary_model=summary_model(),
        artifact_store=FakeArtifactStore(),
    )
    runtime = AgentRuntime(
        model=primary,
        tools=registry(large=True),
        context_manager=context,
        event_sink=events,
    )

    await runtime.run(request())
    artifact_events = [
        event for event in events.events if event.event_type == "context_artifact_persisted"
    ]

    assert artifact_events[0].payload == {"count": 1}
    assert "xxxxx" not in artifact_events[0].model_dump_json()

from typing import Any

import pytest
from pydantic import BaseModel

from insightflow.domain.models import AgentRequest
from insightflow.runtime.events import InMemoryEventSink
from insightflow.runtime.loop import AgentRuntime
from insightflow.runtime.messages import Message, ModelResponse, Role, ToolCall
from insightflow.runtime.tools import ToolRegistry, ToolSpec
from tests.fakes.model import FakeModel


class SearchInput(BaseModel):
    query: str


def request() -> AgentRequest:
    return AgentRequest(run_id="trace-loop", user_id="user-1", objective="Find updates")


def tool_response(call_id: str = "call-1") -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=Role.ASSISTANT,
            tool_calls=[
                ToolCall(id=call_id, name="search_items", arguments={"query": "agent memory"})
            ],
        ),
        finish_reason="tool_calls",
    )


def final_response(content: str | None = None) -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=Role.ASSISTANT,
            content=content
            or '{"title":"Update","summary":"Found one","claims":[],"output_type":"digest"}',
        ),
        finish_reason="stop",
    )


def registry() -> ToolRegistry:
    async def search(arguments: SearchInput) -> dict[str, Any]:
        return {"items": [{"title": arguments.query, "evidence_id": "ev-1"}]}

    tools = ToolRegistry()
    tools.register(
        ToolSpec(
            name="search_items",
            description="Search local items",
            input_model=SearchInput,
            handler=search,
        )
    )
    return tools


@pytest.mark.asyncio
async def test_loop_executes_tool_then_returns_valid_result() -> None:
    model = FakeModel([tool_response(), final_response()])
    events = InMemoryEventSink()
    runtime = AgentRuntime(model=model, tools=registry(), event_sink=events)

    result = await runtime.run(request())

    assert result.title == "Update"
    assert len(model.requests) == 2
    second_messages = model.requests[1][0]
    assert second_messages[-1].role == Role.TOOL
    assert second_messages[-1].tool_call_id == "call-1"
    assert "ev-1" in (second_messages[-1].content or "")
    assert [event.event_type for event in events.events] == [
        "run_started",
        "model_started",
        "model_completed",
        "tool_started",
        "tool_completed",
        "model_started",
        "model_completed",
        "run_completed",
    ]


@pytest.mark.asyncio
async def test_loop_emits_complete_model_and_tool_content_when_opted_in() -> None:
    model = FakeModel([tool_response(), final_response()])
    events = InMemoryEventSink()
    runtime = AgentRuntime(
        model=model,
        tools=registry(),
        event_sink=events,
        emit_content=True,
    )
    seed_messages = [
        Message(role=Role.SYSTEM, content='Memory: {"content":"偏好 Python"}'),
        Message(role=Role.USER, content="完整问题"),
    ]

    await runtime.run(request(), seed_messages)

    first_model_started = next(
        event for event in events.events if event.event_type == "model_started"
    )
    assert first_model_started.payload["messages"] == [
        {"role": "system", "content": 'Memory: {"content":"偏好 Python"}'},
        {"role": "user", "content": "完整问题"},
    ]
    tool_started = next(event for event in events.events if event.event_type == "tool_started")
    assert tool_started.payload["arguments"] == {"query": "agent memory"}
    tool_completed = next(
        event for event in events.events if event.event_type == "tool_completed"
    )
    assert tool_completed.payload["result"]["output"]["items"][0]["evidence_id"] == "ev-1"
    model_completed = [
        event for event in events.events if event.event_type == "model_completed"
    ][-1]
    assert '"title":"Update"' in model_completed.payload["message"]["content"]


@pytest.mark.asyncio
async def test_last_model_turn_forces_synthesis_without_tools() -> None:
    model = FakeModel(
        [tool_response(f"call-{index}") for index in range(5)] + [final_response()]
    )
    runtime = AgentRuntime(model=model, tools=registry(), max_steps=6)

    result = await runtime.run(request())

    assert result.title == "Update"
    assert len(model.requests) == 6
    final_messages, final_tools, _timeout = model.requests[-1]
    assert final_tools == []
    assert "Do not call tools" in (final_messages[-1].content or "")


@pytest.mark.asyncio
async def test_loop_repairs_invalid_structured_output_once() -> None:
    model = FakeModel(
        [
            final_response("not-json"),
            final_response(
                '{"title":"Repaired","summary":"Valid",'
                '"claims":[],"output_type":"alert"}'
            ),
        ]
    )
    runtime = AgentRuntime(model=model, tools=registry())

    result = await runtime.run(request())

    assert result.title == "Repaired"
    assert len(model.requests) == 2
    assert "valid AgentResult JSON" in (model.requests[1][0][-1].content or "")
    assert '"output_type"' in (model.requests[1][0][-1].content or "")
    assert "json_invalid" in (model.requests[1][0][-1].content or "")


@pytest.mark.asyncio
async def test_loop_initial_prompt_contains_exact_result_contract() -> None:
    model = FakeModel([final_response()])
    runtime = AgentRuntime(model=model, tools=registry())

    await runtime.run(request())

    system_prompt = model.requests[0][0][0].content or ""
    assert "Return only one JSON object" in system_prompt
    assert '"output_type"' in system_prompt
    assert '"digest"' in system_prompt
    assert "search_web" in system_prompt
    assert "search_github_repositories" in system_prompt
    assert "current or recent information" in system_prompt

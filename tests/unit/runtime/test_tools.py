from typing import Any

import pytest
from pydantic import BaseModel, Field

from insightflow.runtime.events import InMemoryEventSink
from insightflow.runtime.tools import ToolRegistry, ToolSpec


class SearchInput(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=20)


@pytest.mark.asyncio
async def test_registry_rejects_unknown_tool() -> None:
    registry = ToolRegistry()

    result = await registry.execute("drop_database", {})

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "unknown_tool"
    assert result.error.model_dump() == {
        "code": "unknown_tool",
        "message": "Tool 'drop_database' is not registered",
        "retryable": False,
    }


def test_registry_rejects_duplicate_names() -> None:
    async def handler(arguments: SearchInput) -> dict[str, Any]:
        return {"query": arguments.query}

    registry = ToolRegistry()
    spec = ToolSpec(
        name="search_items",
        description="Search collected items",
        input_model=SearchInput,
        handler=handler,
    )
    registry.register(spec)

    with pytest.raises(ValueError, match="duplicate tool: search_items"):
        registry.register(spec)


@pytest.mark.asyncio
async def test_registry_validates_arguments_before_running_handler() -> None:
    handler_called = False

    async def handler(arguments: SearchInput) -> dict[str, Any]:
        nonlocal handler_called
        handler_called = True
        return {"query": arguments.query}

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="search_items",
            description="Search collected items",
            input_model=SearchInput,
            handler=handler,
        )
    )

    result = await registry.execute("search_items", {"query": "", "limit": 99})

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "invalid_arguments"
    assert result.error.retryable is False
    assert handler_called is False


@pytest.mark.asyncio
async def test_registry_sanitizes_handler_errors_and_emits_lifecycle_events() -> None:
    async def handler(arguments: SearchInput) -> dict[str, Any]:
        raise RuntimeError(f"upstream rejected api_key=secret for {arguments.query}")

    sink = InMemoryEventSink()
    registry = ToolRegistry(event_sink=sink, trace_id="trace-5", step=2)
    registry.register(
        ToolSpec(
            name="search_items",
            description="Search collected items",
            input_model=SearchInput,
            handler=handler,
        )
    )

    result = await registry.execute(
        "search_items", {"query": "agent memory", "api_key": "secret"}
    )

    assert result.ok is False
    assert result.error is not None
    assert result.error.model_dump() == {
        "code": "tool_execution_failed",
        "message": "Tool execution failed",
        "retryable": True,
    }
    assert [event.event_type for event in sink.events] == ["tool_started", "tool_failed"]
    assert sink.events[0].payload == {
        "tool": "search_items",
        "arguments": {"query": "agent memory", "api_key": "[REDACTED]"},
    }
    assert "secret" not in str(sink.events)


@pytest.mark.asyncio
async def test_registry_returns_handler_output_and_completion_event() -> None:
    async def handler(arguments: SearchInput) -> dict[str, Any]:
        return {"items": [arguments.query], "limit": arguments.limit}

    sink = InMemoryEventSink()
    registry = ToolRegistry(event_sink=sink, trace_id="trace-6")
    registry.register(
        ToolSpec(
            name="search_items",
            description="Search collected items",
            input_model=SearchInput,
            handler=handler,
        )
    )

    result = await registry.execute("search_items", {"query": "agent", "limit": 3})

    assert result.ok is True
    assert result.output == {"items": ["agent"], "limit": 3}
    assert [event.event_type for event in sink.events] == [
        "tool_started",
        "tool_completed",
    ]


@pytest.mark.asyncio
async def test_registry_truncates_long_arguments_in_event_summary() -> None:
    async def handler(arguments: SearchInput) -> dict[str, Any]:
        return {"query": arguments.query}

    sink = InMemoryEventSink()
    registry = ToolRegistry(event_sink=sink)
    registry.register(
        ToolSpec(
            name="search_items",
            description="Search collected items",
            input_model=SearchInput,
            handler=handler,
        )
    )

    await registry.execute("search_items", {"query": "x" * 300})

    summary = sink.events[0].payload["arguments"]["query"]
    assert summary == "x" * 197 + "..."

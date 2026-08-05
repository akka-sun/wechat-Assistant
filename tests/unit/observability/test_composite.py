import pytest

from insightflow.config import Settings
from insightflow.observability.composite import CompositeEventSink
from insightflow.observability.factory import build_observability_sink
from insightflow.observability.langfuse_sink import LangfuseEventSink
from insightflow.runtime.events import InMemoryEventSink, RuntimeEvent


class FailingSink:
    async def emit(self, event: RuntimeEvent) -> None:
        raise RuntimeError("Langfuse is unavailable")


@pytest.mark.asyncio
async def test_optional_sink_failure_does_not_block_or_replace_local_event() -> None:
    local_sink = InMemoryEventSink()
    sink = CompositeEventSink(local_sink, [FailingSink()])
    event = RuntimeEvent(trace_id="run-42", event_type="tool_completed", step=2)

    await sink.emit(event)

    assert [record.event_type for record in local_sink.events] == [
        "tool_completed",
        "observability_sink_failed",
    ]
    assert local_sink.events[0].trace_id == "run-42"
    assert local_sink.events[1].payload == {
        "sink": "FailingSink",
        "event_type": "tool_completed",
    }


@pytest.mark.asyncio
async def test_primary_sink_failure_is_not_hidden() -> None:
    sink = CompositeEventSink(FailingSink())

    with pytest.raises(RuntimeError, match="Langfuse is unavailable"):
        await sink.emit(RuntimeEvent(trace_id="run-42", event_type="run_started"))


@pytest.mark.asyncio
async def test_optional_sdk_initialization_failure_is_recorded_locally() -> None:
    local_sink = InMemoryEventSink()

    def fail_client():
        raise RuntimeError("invalid Langfuse credentials")

    remote = LangfuseEventSink(enabled=True, client_factory=fail_client)
    sink = CompositeEventSink(local_sink, [remote])

    await sink.emit(RuntimeEvent(trace_id="run-42", event_type="run_started"))

    assert [event.event_type for event in local_sink.events] == [
        "run_started",
        "observability_sink_failed",
    ]


@pytest.mark.asyncio
async def test_factory_adds_best_effort_langfuse_when_enabled() -> None:
    local_sink = InMemoryEventSink()
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
        langfuse_enabled=True,
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
    )

    sink = build_observability_sink(
        local_sink,
        settings,
        langfuse_client_factory=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    await sink.emit(RuntimeEvent(trace_id="trace-factory", event_type="run_started"))

    assert [event.event_type for event in local_sink.events] == [
        "run_started",
        "observability_sink_failed",
    ]

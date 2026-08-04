import pytest

from insightflow.observability.composite import CompositeEventSink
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

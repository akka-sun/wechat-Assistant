from collections.abc import Sequence

from insightflow.runtime.events import EventSink, RuntimeEvent


class CompositeEventSink:
    """Persists events locally before best-effort optional exports."""

    def __init__(self, primary: EventSink, optional: Sequence[EventSink] = ()) -> None:
        self._primary = primary
        self._optional = optional

    async def emit(self, event: RuntimeEvent) -> None:
        await self._primary.emit(event)

        for sink in self._optional:
            try:
                await sink.emit(event)
            except Exception:
                await self._primary.emit(
                    RuntimeEvent(
                        trace_id=event.trace_id,
                        run_id=event.run_id,
                        event_type="observability_sink_failed",
                        step=event.step,
                        payload={
                            "sink": type(sink).__name__,
                            "event_type": event.event_type,
                        },
                    )
                )

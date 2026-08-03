from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import RuntimeEventRow
from insightflow.runtime.events import RuntimeEvent, redact_sensitive


class PostgresEventSink:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def emit(self, event: RuntimeEvent) -> None:
        self._session.add(
            RuntimeEventRow(
                trace_id=event.trace_id,
                run_id=event.run_id,
                event_type=event.event_type,
                step=event.step,
                payload=redact_sensitive(event.payload),
            )
        )
        await self._session.commit()

import os
from uuid import uuid4

import pytest
from sqlalchemy import select

from insightflow.db.session import create_session_factory
from insightflow.db.tables import RuntimeEventRow
from insightflow.observability.postgres_sink import PostgresEventSink
from insightflow.runtime.events import RuntimeEvent


@pytest.mark.asyncio
async def test_postgres_sink_appends_event_and_redacts_nested_secrets() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    trace_id = f"task-5-{uuid4()}"
    event = RuntimeEvent(
        trace_id=trace_id,
        event_type="tool_started",
        step=1,
        payload={
            "tool": "web_search",
            "authorization": "Bearer private-token",
            "request": {
                "api_key": "private-key",
                "webhook": "https://secret.example/hook",
                "query": "agent memory",
            },
        },
    )

    async with factory() as session:
        await PostgresEventSink(session).emit(event)
        stored = (
            await session.execute(
                select(RuntimeEventRow).where(RuntimeEventRow.trace_id == trace_id)
            )
        ).scalar_one()

    assert stored.event_type == "tool_started"
    assert stored.step == 1
    assert stored.payload == {
        "tool": "web_search",
        "authorization": "[REDACTED]",
        "request": {
            "api_key": "[REDACTED]",
            "webhook": "[REDACTED]",
            "query": "agent memory",
        },
    }

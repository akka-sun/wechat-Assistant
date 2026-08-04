import os
from uuid import uuid4

import pytest

from insightflow.db.session import create_session_factory
from insightflow.db.tables import ResearchRunRow
from insightflow.memory.curator import MemoryCurator
from insightflow.memory.episodes import EpisodeRecorder, MemoryContextBuilder
from insightflow.memory.models import EpisodeInput
from insightflow.memory.repository import MemoryRepository


@pytest.mark.asyncio
async def test_day_two_context_uses_active_memory_and_safe_episode_summary() -> None:
    user_id = f"cross-turn-{uuid4()}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        run = ResearchRunRow(
            user_id=user_id, objective="research agent memory", status="completed",
            trace_id=f"trace-{uuid4()}", usage_json={},
        )
        session.add(run)
        await session.commit()
        repository = MemoryRepository(session)
        curator = MemoryCurator(repository)
        candidate = await curator.propose(
            user_id, "prefers evidence-first answers", ["message-1"], source="explicit_user"
        )
        await curator.activate(candidate.id)
        episodes = EpisodeRecorder(session)
        await episodes.record(EpisodeInput(
            run_id=run.id, user_id=user_id,
            summary="Researched agent memory with evidence-first reporting",
            trajectory={
                "tool_names": ["search_web"], "evidence_ids": ["e1"],
                "decisions": [{
                    "reason": "use primary sources",
                    "raw_tool_payload": {"body": "must never enter future context"},
                }],
            },
            feedback_summary={
                "rating": "useful",
                "raw_tool_payload": {"body": "feedback payload must also stay out"},
            },
        ))

        context = await MemoryContextBuilder(repository, episodes).build(
            user_id, "agent memory evidence", limit=5
        )

    assert context.memories[0].content["text"] == "prefers evidence-first answers"
    assert context.episodes[0].summary.startswith("Researched agent memory")
    assert "raw_tool_payload" not in context.model_dump_json()
    assert "must never enter future context" not in context.model_dump_json()
    assert "feedback payload must also stay out" not in context.model_dump_json()

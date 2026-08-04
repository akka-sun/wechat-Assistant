from datetime import UTC, datetime, timedelta
from uuid import uuid4

from insightflow.memory.models import Memory
from insightflow.memory.ranking import rank_memories


def test_ranking_excludes_candidates_and_rewards_relevant_recent_memory() -> None:
    now = datetime(2026, 8, 4, tzinfo=UTC)
    relevant = Memory(
        id=uuid4(), user_id="u1", memory_type="preference", status="active",
        content={"text": "prefers RAG research", "usage_count": 2}, confidence=0.9,
        evidence_ids=["e1"], updated_at=now,
    )
    stale = Memory(
        id=uuid4(), user_id="u1", memory_type="preference", status="active",
        content={"text": "prefers short reports"}, confidence=0.9,
        evidence_ids=["e2"], updated_at=now - timedelta(days=60),
    )
    candidate = Memory(
        id=uuid4(), user_id="u1", memory_type="preference", status="candidate",
        content={"text": "prefers RAG research"}, confidence=1.0,
        evidence_ids=["e3"], updated_at=now,
    )

    ranked = rank_memories([stale, candidate, relevant], query="RAG", now=now)

    assert [item.memory.id for item in ranked] == [relevant.id, stale.id]
    assert all(item.memory.status == "active" for item in ranked)
    assert ranked[0].score == 0.89

import os
from uuid import uuid4

import pytest

from insightflow.db.session import create_session_factory
from insightflow.memory.curator import MemoryCurator, MemoryEvidenceRequired, MemoryNotActivatable
from insightflow.memory.repository import MemoryRepository


@pytest.mark.asyncio
async def test_candidate_is_hidden_until_confident_activation() -> None:
    user_id = f"memory-{uuid4()}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = MemoryRepository(session)
        curator = MemoryCurator(repository)
        candidate = await curator.propose(
            user_id=user_id, text="likes RAG", evidence_ids=["message-1"], source="inference"
        )

        assert await repository.search(user_id, "RAG", limit=5) == []
        with pytest.raises(MemoryNotActivatable):
            await curator.activate(candidate.id)

        activated = await curator.activate(candidate.id, user_confirmed=True)
        recalled = await repository.search(user_id, "RAG", limit=5)

    assert activated.status == "active"
    assert [item.id for item in recalled] == [candidate.id]


@pytest.mark.asyncio
async def test_curator_requires_evidence_merges_duplicates_and_marks_conflicts() -> None:
    user_id = f"curator-{uuid4()}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = MemoryRepository(session)
        curator = MemoryCurator(repository)
        with pytest.raises(MemoryEvidenceRequired):
            await curator.propose(user_id, "likes Python", [], source="explicit_user")

        first = await curator.propose(
            user_id, " Likes   Python ", ["m1"], source="explicit_user", conflict_key="language"
        )
        duplicate = await curator.propose(
            user_id, "likes python", ["m2"], source="explicit_user", conflict_key="language"
        )
        merged = await repository.get(first.id)
        await curator.activate(first.id)
        with pytest.raises(MemoryNotActivatable):
            await curator.activate(first.id)
        conflict = await curator.propose(
            user_id, "likes Rust", ["m3"], source="explicit_user", conflict_key="language"
        )
        active = await repository.get(first.id)

    assert duplicate.id == first.id
    assert merged is not None and merged.evidence_ids == ["m1", "m2"]
    assert active is not None and active.status == "active"
    assert conflict.status == "candidate"
    assert conflict.content["conflict_memory_ids"] == [str(first.id)]

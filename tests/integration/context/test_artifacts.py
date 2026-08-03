import os
from uuid import uuid4

import pytest

from insightflow.db.repositories.context_artifacts import ContextArtifactRepository
from insightflow.db.session import create_session_factory


@pytest.mark.asyncio
async def test_persist_deduplicates_sanitized_content() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    trace_id = f"artifact-{uuid4()}"
    async with factory() as session:
        repository = ContextArtifactRepository(session)
        first = await repository.persist(trace_id, "search_web", "body", ["ev-1"])
        second = await repository.persist(trace_id, "search_web", "body", ["ev-1"])

    assert first.id == second.id
    assert first.size_bytes == 4
    assert first.evidence_ids == ["ev-1"]


@pytest.mark.asyncio
async def test_persist_never_stores_secret_fields() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    trace_id = f"artifact-{uuid4()}"
    async with factory() as session:
        repository = ContextArtifactRepository(session)
        reference = await repository.persist(
            trace_id,
            "search_web",
            '{"api_key":"secret","body":"safe"}',
            [],
        )
        stored = await repository.get(reference.id)

    assert stored is not None
    assert "secret" not in stored.content
    assert "[REDACTED]" in stored.content

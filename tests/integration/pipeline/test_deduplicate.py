import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from insightflow.collectors.base import CollectedItem
from insightflow.db.repositories.items import ItemRepository
from insightflow.db.session import create_session_factory
from insightflow.pipeline.deduplicate import Deduplicator


def collected_item(
    *,
    source: str,
    external_id: str,
    title: str = "Agent memory framework releases version two",
    topic: str = "agent-memory",
) -> CollectedItem:
    return CollectedItem(
        source=source,
        external_id=external_id,
        canonical_url=f"https://example.com/{external_id}?utm_source=test",
        title=title,
        body="Adds controlled episodic and procedural memory.",
        published_at=datetime(2026, 8, 2, 10, 0, tzinfo=UTC),
        metadata={"topic": topic},
    )


@pytest.mark.asyncio
async def test_upsert_same_external_item_is_idempotent() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    source = f"rss:test-{uuid4()}"
    item = collected_item(source=source, external_id="post-1")

    async with factory() as session:
        repository = ItemRepository(session)
        first = await repository.upsert_batch([item])
        second = await repository.upsert_batch([item])

    assert first.inserted == 1
    assert first.unchanged == 0
    assert second.inserted == 0
    assert second.unchanged == 1
    assert second.item_ids == first.item_ids


@pytest.mark.asyncio
async def test_same_story_from_two_sources_forms_one_cluster() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    suffix = uuid4()
    first_item = collected_item(source=f"rss:first-{suffix}", external_id="post-1")
    second_item = collected_item(source=f"rss:second-{suffix}", external_id="post-2")

    async with factory() as session:
        repository = ItemRepository(session)
        summary = await repository.upsert_batch([first_item, second_item])
        clusters = await Deduplicator(session).cluster(summary.item_ids)

    assert len(clusters) == 1
    assert set(clusters[0].item_ids) == {str(item_id) for item_id in summary.item_ids}


@pytest.mark.asyncio
async def test_identical_titles_with_different_topics_stay_separate() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    suffix = uuid4()
    first_item = collected_item(
        source=f"rss:first-{suffix}", external_id="post-1", topic="agent-memory"
    )
    second_item = collected_item(
        source=f"rss:second-{suffix}", external_id="post-2", topic="database-memory"
    )

    async with factory() as session:
        repository = ItemRepository(session)
        summary = await repository.upsert_batch([first_item, second_item])
        clusters = await Deduplicator(session).cluster(summary.item_ids)

    assert len(clusters) == 2

from datetime import UTC, datetime

import pytest

from insightflow.collectors.base import CollectBatch, CollectedItem
from insightflow.tools.collector_web_search import CollectorWebSearch


class FakeCollector:
    def __init__(self, items=None, error: Exception | None = None) -> None:
        self._items = items or []
        self._error = error

    async def collect(self, cursor):
        assert cursor is None
        if self._error:
            raise self._error
        return CollectBatch(items=self._items, next_cursor=None)


def item(source: str, external_id: str, title: str, body: str) -> CollectedItem:
    return CollectedItem(
        source=source,
        external_id=external_id,
        canonical_url=f"https://example.com/{external_id}",
        title=title,
        body=body,
        published_at=datetime(2026, 8, 5, tzinfo=UTC),
        metadata={},
    )


@pytest.mark.asyncio
async def test_live_search_filters_and_normalizes_collector_results() -> None:
    search = CollectorWebSearch([
        FakeCollector([item("rss:agents", "1", "Agent memory update", "new design")]),
        FakeCollector([item("github:org/repo", "2", "Unrelated release", "bug fixes")]),
    ])

    results = await search.search_web("agent memory", limit=5)

    assert len(results) == 1
    assert results[0].source_kind == "rss"
    assert results[0].url.host == "example.com"
    assert "Agent memory update" in results[0].excerpt


@pytest.mark.asyncio
async def test_live_search_keeps_other_sources_when_one_fails() -> None:
    search = CollectorWebSearch([
        FakeCollector(error=RuntimeError("feed unavailable")),
        FakeCollector([item("arxiv:cs.AI", "2", "Agent planning", "reasoning")]),
    ])

    results = await search.search_web("agent", limit=5)

    assert [result.source_kind for result in results] == ["arxiv"]

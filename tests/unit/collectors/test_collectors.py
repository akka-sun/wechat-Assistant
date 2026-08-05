from pathlib import Path

import httpx
import pytest
import respx

from insightflow.collectors.arxiv import ArxivCollector
from insightflow.collectors.github import GitHubCollector
from insightflow.collectors.rss import RSSCollector

FIXTURES = Path(__file__).parents[2] / "fixtures"


@pytest.mark.asyncio
@respx.mock
async def test_rss_collector_maps_valid_entries_and_skips_malformed() -> None:
    route = respx.get("https://example.com/feed.xml").mock(
        return_value=httpx.Response(200, content=(FIXTURES / "rss.xml").read_bytes())
    )
    async with httpx.AsyncClient() as client:
        batch = await RSSCollector(client, "https://example.com/feed.xml", "ai-blog").collect(None)

    assert route.called
    assert len(batch.items) == 1
    assert batch.items[0].external_id == "post-101"
    assert batch.items[0].title == "Building Agent Memory"
    assert batch.items[0].metadata == {"author": "Alice", "feed": "AI Engineering"}
    assert batch.next_cursor == "2026-08-02T10:00:00Z"


@pytest.mark.asyncio
@respx.mock
async def test_rss_collector_returns_only_entries_newer_than_cursor() -> None:
    respx.get("https://example.com/feed.xml").mock(
        return_value=httpx.Response(200, content=(FIXTURES / "rss.xml").read_bytes())
    )
    async with httpx.AsyncClient() as client:
        batch = await RSSCollector(client, "https://example.com/feed.xml", "ai-blog").collect(
            "2026-08-02T10:00:00Z"
        )

    assert batch.items == []
    assert batch.next_cursor == "2026-08-02T10:00:00Z"


@pytest.mark.asyncio
@respx.mock
async def test_github_collector_maps_release_and_cursor() -> None:
    route = respx.get("https://api.github.com/repos/acme/agent/releases").mock(
        return_value=httpx.Response(
            200,
            content=(FIXTURES / "github_release.json").read_bytes(),
            headers={"content-type": "application/json"},
        )
    )
    async with httpx.AsyncClient() as client:
        batch = await GitHubCollector(client, owner="acme", repo="agent").collect(
            "2026-08-01T00:00:00Z"
        )

    assert route.called
    assert len(batch.items) == 1
    assert batch.items[0].external_id == "release:42"
    assert batch.items[0].canonical_url.endswith("/releases/tag/v2.0.0")
    assert batch.items[0].metadata["prerelease"] is False
    assert batch.next_cursor == "2026-08-02T10:00:00Z"


@pytest.mark.asyncio
@respx.mock
async def test_github_collector_preserves_cursor_on_not_modified() -> None:
    route = respx.get("https://api.github.com/repos/acme/agent/releases").mock(
        return_value=httpx.Response(304)
    )
    async with httpx.AsyncClient() as client:
        batch = await GitHubCollector(client, owner="acme", repo="agent").collect(
            "2026-08-02T10:00:00Z"
        )

    assert route.calls.last.request.headers["if-modified-since"] == "2026-08-02T10:00:00Z"
    assert batch.items == []
    assert batch.next_cursor == "2026-08-02T10:00:00Z"


@pytest.mark.asyncio
@respx.mock
async def test_arxiv_collector_searches_all_research_fields() -> None:
    route = respx.get("https://export.arxiv.org/api/query").mock(
        return_value=httpx.Response(200, content=(FIXTURES / "arxiv.xml").read_bytes())
    )
    async with httpx.AsyncClient() as client:
        batch = await ArxivCollector(client).collect(None)

    assert route.called
    assert route.calls.last.request.url.params["search_query"] == "all:*"
    assert batch.items[0].external_id == "2608.00001v1"
    assert batch.items[0].canonical_url == "https://arxiv.org/abs/2608.00001"
    assert batch.items[0].metadata["categories"] == ["cs.AI", "cs.LG"]
    assert batch.next_cursor == "2026-08-02T11:00:00Z"

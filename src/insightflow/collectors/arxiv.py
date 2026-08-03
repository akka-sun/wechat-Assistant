from calendar import timegm
from datetime import UTC, datetime

import feedparser
import httpx

from insightflow.collectors.base import (
    CollectBatch,
    CollectedItem,
    format_cursor,
    newer_than_cursor,
)


class ArxivCollector:
    def __init__(self, client: httpx.AsyncClient, category: str, max_results: int = 100) -> None:
        self._client = client
        self._category = category
        self._max_results = max_results

    async def collect(self, cursor: str | None) -> CollectBatch:
        response = await self._client.get(
            "https://export.arxiv.org/api/query",
            params={
                "search_query": f"cat:{self._category}",
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": self._max_results,
            },
            timeout=10.0,
        )
        response.raise_for_status()
        feed = feedparser.parse(response.content)
        items: list[CollectedItem] = []

        for entry in feed.entries:
            published = self._published_at(entry)
            entry_id = str(entry.get("id", ""))
            if not published or not entry_id or not newer_than_cursor(published, cursor):
                continue
            external_id = entry_id.rsplit("/", maxsplit=1)[-1]
            canonical_url = self._canonical_link(entry, entry_id)
            items.append(
                CollectedItem(
                    source=f"arxiv:{self._category}",
                    external_id=external_id,
                    canonical_url=canonical_url,
                    title=" ".join(str(entry.get("title", "")).split()),
                    body=" ".join(str(entry.get("summary", "")).split()),
                    published_at=published,
                    metadata={
                        "authors": [author.get("name", "") for author in entry.get("authors", [])],
                        "categories": [tag.get("term", "") for tag in entry.get("tags", [])],
                    },
                )
            )

        newest = max((item.published_at for item in items), default=None)
        return CollectBatch(items=items, next_cursor=format_cursor(newest) if newest else cursor)

    @staticmethod
    def _published_at(entry: object) -> datetime | None:
        parsed = entry.get("published_parsed")
        if parsed is None:
            return None
        return datetime.fromtimestamp(timegm(parsed), tz=UTC)

    @staticmethod
    def _canonical_link(entry: object, fallback: str) -> str:
        for link in entry.get("links", []):
            if link.get("rel") == "alternate":
                return str(link.get("href"))
        return fallback.replace("http://", "https://").replace("abs/", "abs/")

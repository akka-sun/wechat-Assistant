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


class RSSCollector:
    def __init__(self, client: httpx.AsyncClient, feed_url: str, source_name: str) -> None:
        self._client = client
        self._feed_url = feed_url
        self._source_name = source_name

    async def collect(self, cursor: str | None) -> CollectBatch:
        response = await self._client.get(self._feed_url, timeout=10.0)
        response.raise_for_status()
        feed = feedparser.parse(response.content)
        items: list[CollectedItem] = []

        for entry in feed.entries:
            published = self._published_at(entry)
            external_id = entry.get("id") or entry.get("guid")
            link = entry.get("link")
            title = entry.get("title")
            if not published or not external_id or not link or not title:
                continue
            if not newer_than_cursor(published, cursor):
                continue
            items.append(
                CollectedItem(
                    source=self._source_name,
                    external_id=str(external_id),
                    canonical_url=str(link),
                    title=self._clean_text(str(title)),
                    body=self._clean_text(str(entry.get("summary", ""))),
                    published_at=published,
                    metadata={
                        "author": str(entry.get("author", "")),
                        "feed": str(feed.feed.get("title", "")),
                    },
                )
            )

        newest = max((item.published_at for item in items), default=None)
        return CollectBatch(items=items, next_cursor=format_cursor(newest) if newest else cursor)

    @staticmethod
    def _published_at(entry: object) -> datetime | None:
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        if parsed is None:
            return None
        return datetime.fromtimestamp(timegm(parsed), tz=UTC)

    @staticmethod
    def _clean_text(value: str) -> str:
        return " ".join(value.split())


import asyncio
import logging
from hashlib import sha256

from insightflow.collectors.base import CollectedItem, Collector
from insightflow.tools.models import EvidenceRecord

logger = logging.getLogger(__name__)


class CollectorWebSearch:
    """Run configured source collectors on demand and expose normalized evidence."""

    def __init__(self, collectors: list[Collector]) -> None:
        self._collectors = collectors

    async def search_web(self, query: str, limit: int) -> list[EvidenceRecord]:
        batches = await asyncio.gather(
            *(collector.collect(None) for collector in self._collectors),
            return_exceptions=True,
        )
        items: list[CollectedItem] = []
        for batch in batches:
            if isinstance(batch, BaseException):
                logger.warning("Live source collection failed: %s", batch)
                continue
            items.extend(batch.items)

        terms = [term for term in query.casefold().split() if len(term) > 1]
        matches = [item for item in items if self._matches(item, terms)]
        matches.sort(key=lambda item: item.published_at, reverse=True)
        return [self._evidence(item) for item in matches[:limit]]

    @staticmethod
    def _matches(item: CollectedItem, terms: list[str]) -> bool:
        if not terms:
            return True
        content = f"{item.title} {item.body}".casefold()
        return any(term in content for term in terms)

    @staticmethod
    def _evidence(item: CollectedItem) -> EvidenceRecord:
        identity = f"{item.source}:{item.external_id}"
        excerpt = " ".join(f"{item.title}. {item.body}".split())[:2_000]
        return EvidenceRecord(
            id=sha256(identity.encode("utf-8")).hexdigest()[:24],
            url=item.canonical_url,
            excerpt=excerpt,
            published_at=item.published_at,
            source_kind=item.source.split(":", maxsplit=1)[0][:32],
        )

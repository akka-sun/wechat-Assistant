import hashlib
import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import EventClusterRow, RawItemRow

TOKEN_PATTERN = re.compile(r"[\w]+", re.UNICODE)


@dataclass(frozen=True, slots=True)
class EventCluster:
    id: UUID
    topic: str
    title: str
    item_ids: list[str]


class Deduplicator:
    def __init__(self, session: AsyncSession, similarity_threshold: float = 0.82) -> None:
        self._session = session
        self._similarity_threshold = similarity_threshold

    async def cluster(self, item_ids: list[UUID]) -> list[EventCluster]:
        if not item_ids:
            return []
        rows = list(
            (
                await self._session.execute(
                    select(RawItemRow).where(RawItemRow.id.in_(item_ids))
                )
            ).scalars()
        )
        groups: list[list[RawItemRow]] = []

        for row in rows:
            matching_group = next(
                (group for group in groups if self._belongs_to_group(row, group[0])),
                None,
            )
            if matching_group is None:
                groups.append([row])
            else:
                matching_group.append(row)

        clusters = [await self._persist_group(group) for group in groups]
        await self._session.commit()
        return clusters

    def _belongs_to_group(self, candidate: RawItemRow, representative: RawItemRow) -> bool:
        candidate_topic = str(candidate.metadata_json.get("topic", "unclassified"))
        representative_topic = str(representative.metadata_json.get("topic", "unclassified"))
        if candidate_topic != representative_topic:
            return False
        return self._jaccard(candidate.title, representative.title) >= self._similarity_threshold

    async def _persist_group(self, group: list[RawItemRow]) -> EventCluster:
        item_ids = sorted(str(row.id) for row in group)
        topic = str(group[0].metadata_json.get("topic", "unclassified"))
        fingerprint = hashlib.sha256(f"{topic}:{','.join(item_ids)}".encode()).hexdigest()
        existing = (
            await self._session.execute(
                select(EventClusterRow).where(EventClusterRow.fingerprint == fingerprint)
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = EventClusterRow(
                topic=topic,
                title=group[0].title,
                item_ids=item_ids,
                fingerprint=fingerprint,
            )
            self._session.add(existing)
            await self._session.flush()
        return EventCluster(
            id=existing.id,
            topic=existing.topic,
            title=existing.title,
            item_ids=list(existing.item_ids),
        )

    @staticmethod
    def _jaccard(left: str, right: str) -> float:
        left_tokens = set(TOKEN_PATTERN.findall(left.lower()))
        right_tokens = set(TOKEN_PATTERN.findall(right.lower()))
        if not left_tokens and not right_tokens:
            return 1.0
        if not left_tokens or not right_tokens:
            return 0.0
        return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)

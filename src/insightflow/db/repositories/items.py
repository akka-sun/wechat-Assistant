from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.collectors.base import CollectedItem
from insightflow.db.tables import RawItemRow, SourceRow
from insightflow.pipeline.normalize import content_fingerprint, normalize_url


@dataclass(frozen=True, slots=True)
class UpsertSummary:
    inserted: int
    unchanged: int
    item_ids: list[UUID]


class ItemRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert_batch(self, items: list[CollectedItem]) -> UpsertSummary:
        inserted_count = 0
        unchanged_count = 0
        item_ids: list[UUID] = []

        for item in items:
            source = await self._get_or_create_source(item.source)
            statement = (
                insert(RawItemRow)
                .values(
                    source_id=source.id,
                    external_id=item.external_id,
                    canonical_url=normalize_url(item.canonical_url),
                    title=item.title,
                    body=item.body,
                    content_hash=content_fingerprint(item.title, item.body),
                    published_at=item.published_at,
                    metadata_json=item.metadata,
                )
                .on_conflict_do_nothing(constraint="uq_raw_item_source_external")
                .returning(RawItemRow.id)
            )
            inserted_id = (await self._session.execute(statement)).scalar_one_or_none()
            if inserted_id is not None:
                inserted_count += 1
                item_ids.append(inserted_id)
                continue

            unchanged_count += 1
            existing_id = (
                await self._session.execute(
                    select(RawItemRow.id).where(
                        RawItemRow.source_id == source.id,
                        RawItemRow.external_id == item.external_id,
                    )
                )
            ).scalar_one()
            item_ids.append(existing_id)

        await self._session.commit()
        return UpsertSummary(
            inserted=inserted_count,
            unchanged=unchanged_count,
            item_ids=item_ids,
        )

    async def _get_or_create_source(self, name: str) -> SourceRow:
        existing = (
            await self._session.execute(select(SourceRow).where(SourceRow.name == name))
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        source = SourceRow(
            kind=name.split(":", maxsplit=1)[0],
            name=name,
            config={},
            trust_score=0.5,
        )
        self._session.add(source)
        await self._session.flush()
        return source


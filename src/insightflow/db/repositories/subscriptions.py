from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import SubscriptionRow
from insightflow.domain.models import SubscriptionCreate, SubscriptionRead


class SubscriptionRepositoryProtocol(Protocol):
    async def create(self, command: SubscriptionCreate) -> SubscriptionRead | dict: ...
    async def get(self, subscription_id: str) -> SubscriptionRead | dict | None: ...


class SubscriptionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, command: SubscriptionCreate) -> SubscriptionRead:
        row = SubscriptionRow(**command.model_dump())
        self._session.add(row)
        await self._session.commit()
        await self._session.refresh(row)
        return self._to_model(row)

    async def get(self, subscription_id: str) -> SubscriptionRead | None:
        row = await self._session.get(SubscriptionRow, UUID(subscription_id))
        return self._to_model(row) if row else None

    @staticmethod
    def _to_model(row: SubscriptionRow) -> SubscriptionRead:
        return SubscriptionRead(
            id=row.id,
            user_id=row.user_id,
            topics=row.topics,
            negative_keywords=row.negative_keywords,
            sources=row.sources,
            digest_cron=row.digest_cron,
            alert_threshold=row.alert_threshold,
        )


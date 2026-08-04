from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import DeliveryAttemptRow


class DeliveryClient(Protocol):
    async def send(self, payload: dict[str, object]) -> None: ...


class DeliveryCommand(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    event_cluster_id: UUID
    delivery_type: Literal["digest", "alert", "skill_candidate"]
    payload: dict[str, object]


class DeliveryOutcome(BaseModel):
    status: Literal["sent", "duplicate", "failed"]
    attempt_id: UUID


class DeliveryService:
    """Lease-based at-least-once delivery; ambiguous provider success may be retried."""

    def __init__(
        self,
        session: AsyncSession,
        client: DeliveryClient,
        lease_seconds: int = 300,
        max_attempts: int = 3,
    ) -> None:
        self._session = session
        self._client = client
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts

    async def deliver(self, command: DeliveryCommand) -> DeliveryOutcome:
        statement = (
            insert(DeliveryAttemptRow)
            .values(
                user_id=command.user_id,
                event_cluster_id=command.event_cluster_id,
                delivery_type=command.delivery_type,
                status="pending",
                attempts=1,
                last_error=None,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    DeliveryAttemptRow.user_id,
                    DeliveryAttemptRow.event_cluster_id,
                    DeliveryAttemptRow.delivery_type,
                ]
            )
            .returning(DeliveryAttemptRow.id)
        )
        attempt_id = (await self._session.execute(statement)).scalar_one_or_none()
        if attempt_id is None:
            existing = (
                await self._session.execute(
                    select(DeliveryAttemptRow).where(
                        DeliveryAttemptRow.user_id == command.user_id,
                        DeliveryAttemptRow.event_cluster_id == command.event_cluster_id,
                        DeliveryAttemptRow.delivery_type == command.delivery_type,
                    ).with_for_update()
                )
            ).scalar_one()
            lease_expired = existing.updated_at <= (
                datetime.now(UTC) - timedelta(seconds=self._lease_seconds)
            )
            reclaimable = existing.status == "failed" or (
                existing.status == "pending" and lease_expired
            )
            if not reclaimable or existing.attempts >= self._max_attempts:
                status = "failed" if existing.status == "failed" else "duplicate"
                existing_id = existing.id
                await self._session.rollback()
                return DeliveryOutcome(status=status, attempt_id=existing_id)
            existing.status = "pending"
            existing.attempts += 1
            existing.last_error = None
            existing.updated_at = datetime.now(UTC)
            row = existing
        else:
            row = await self._session.get(DeliveryAttemptRow, attempt_id)
            assert row is not None
        await self._session.commit()
        try:
            await self._client.send(command.payload)
        except Exception as exc:
            row.status = "failed"
            row.last_error = type(exc).__name__
            await self._session.commit()
            return DeliveryOutcome(status="failed", attempt_id=row.id)
        row.status = "sent"
        await self._session.commit()
        return DeliveryOutcome(status="sent", attempt_id=row.id)

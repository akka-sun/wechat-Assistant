from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import (
    WeixinConversationMessageRow,
    WeixinConversationRow,
)
from insightflow.runtime.messages import Message, Role


class ConversationRepository:
    def __init__(
        self,
        session: AsyncSession,
        idle_timeout: timedelta = timedelta(hours=24),
    ) -> None:
        self._session = session
        self._idle_timeout = idle_timeout

    async def get_or_create(
        self, account_id: str, user_id: str, *, now: datetime | None = None
    ) -> WeixinConversationRow:
        current = now or datetime.now(UTC)
        conversation = await self._active(account_id, user_id)
        if conversation and current - conversation.last_active_at <= self._idle_timeout:
            return conversation
        if conversation:
            conversation.status = "closed"
        return await self._create(account_id, user_id, current)

    async def start_new(
        self, account_id: str, user_id: str, *, now: datetime | None = None
    ) -> WeixinConversationRow:
        current = now or datetime.now(UTC)
        await self._session.execute(
            update(WeixinConversationRow)
            .where(
                WeixinConversationRow.account_id == account_id,
                WeixinConversationRow.user_id == user_id,
                WeixinConversationRow.status == "active",
            )
            .values(status="closed")
        )
        return await self._create(account_id, user_id, current)

    async def append_message(
        self,
        conversation_id: UUID,
        role: Role,
        content: str,
        trace_id: str,
        *,
        now: datetime | None = None,
    ) -> None:
        current = now or datetime.now(UTC)
        self._session.add(
            WeixinConversationMessageRow(
                conversation_id=conversation_id,
                role=role.value,
                content=content,
                trace_id=trace_id,
            )
        )
        await self._session.execute(
            update(WeixinConversationRow)
            .where(WeixinConversationRow.id == conversation_id)
            .values(last_active_at=current)
        )
        await self._session.commit()

    async def history(self, conversation_id: UUID, limit: int = 50) -> list[Message]:
        rows = list(
            (
                await self._session.execute(
                    select(WeixinConversationMessageRow)
                    .where(
                        WeixinConversationMessageRow.conversation_id == conversation_id
                    )
                    .order_by(WeixinConversationMessageRow.created_at.desc())
                    .limit(limit)
                )
            ).scalars()
        )
        rows.reverse()
        return [Message(role=Role(row.role), content=row.content) for row in rows]

    async def _active(
        self, account_id: str, user_id: str
    ) -> WeixinConversationRow | None:
        return (
            await self._session.execute(
                select(WeixinConversationRow)
                .where(
                    WeixinConversationRow.account_id == account_id,
                    WeixinConversationRow.user_id == user_id,
                    WeixinConversationRow.status == "active",
                )
                .order_by(WeixinConversationRow.last_active_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def _create(
        self, account_id: str, user_id: str, now: datetime
    ) -> WeixinConversationRow:
        conversation = WeixinConversationRow(
            account_id=account_id,
            user_id=user_id,
            status="active",
            last_active_at=now,
        )
        self._session.add(conversation)
        await self._session.commit()
        await self._session.refresh(conversation)
        return conversation

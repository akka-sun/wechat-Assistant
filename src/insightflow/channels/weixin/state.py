from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.channels.weixin.models import WeixinUpdate
from insightflow.db.tables import WeixinAccountRow, WeixinMessageRow


class OwnerAlreadyPaired(RuntimeError):
    pass


class WeixinStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def ensure_account(self, account_id: str) -> WeixinAccountRow:
        await self._session.execute(
            insert(WeixinAccountRow).values(account_id=account_id).on_conflict_do_nothing(
                index_elements=[WeixinAccountRow.account_id]
            )
        )
        await self._session.commit()
        return await self.get_account(account_id)

    async def get_account(self, account_id: str) -> WeixinAccountRow:
        row = (
            await self._session.execute(
                select(WeixinAccountRow)
                .where(WeixinAccountRow.account_id == account_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None:
            raise LookupError(f"unknown Weixin account: {account_id}")
        return row

    async def pair_owner(self, account_id: str, owner_id: str) -> None:
        row = (
            await self._session.execute(
                select(WeixinAccountRow)
                .where(WeixinAccountRow.account_id == account_id)
                .with_for_update()
            )
        ).scalar_one()
        if row.owner_id and row.owner_id != owner_id:
            await self._session.rollback()
            raise OwnerAlreadyPaired("Weixin account already has an owner")
        row.owner_id = owner_id
        await self._session.commit()

    async def accept_update(
        self, account_id: str, update: WeixinUpdate, trace_id: str
    ) -> bool:
        inserted = (
            await self._session.execute(
                insert(WeixinMessageRow)
                .values(
                    account_id=account_id,
                    message_id=update.message.message_id,
                    peer_id=update.message.peer_id,
                    direction="inbound",
                    status="accepted",
                    trace_id=trace_id,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        WeixinMessageRow.account_id,
                        WeixinMessageRow.message_id,
                    ]
                )
                .returning(WeixinMessageRow.id)
            )
        ).scalar_one_or_none()
        if inserted is None:
            await self._session.rollback()
            return False
        account = await self.get_account(account_id)
        account.cursor = update.cursor
        account.context_token = update.context_token
        await self._session.commit()
        return True

    async def latest_context_token(self, account_id: str) -> str | None:
        return (await self.get_account(account_id)).context_token

    async def save_cursor(self, account_id: str, cursor: str) -> None:
        row = await self.get_account(account_id)
        if row.cursor != cursor:
            row.cursor = cursor
            await self._session.commit()

    async def set_status(self, account_id: str, status: str) -> None:
        row = await self.get_account(account_id)
        row.status = status
        await self._session.commit()

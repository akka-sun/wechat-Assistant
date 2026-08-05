import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import uuid4

from insightflow.channels.weixin.client import SessionExpiredError, WeixinClient
from insightflow.channels.weixin.models import WeixinMessageType, WeixinUpdate

ConversationHandler = Callable[[str, str, str], Awaitable[str]]
logger = logging.getLogger(__name__)
AGENT_FAILURE_REPLY = (
    "本次任务暂时无法完成，可能是搜索次数达到上限或外部数据源不可用。"
    "请缩小时间范围、补充关键词或稍后重试。"
)


class StatePort(Protocol):
    async def get_account(self, account_id: str): ...
    async def accept_update(self, account_id: str, update: WeixinUpdate, trace_id: str) -> bool: ...
    async def set_status(self, account_id: str, status: str) -> None: ...
    async def save_cursor(self, account_id: str, cursor: str) -> None: ...


class PairingPort(Protocol):
    async def observe(self, account_id: str, peer_id: str) -> str: ...


def chunk_text(text: str, limit: int = 4000) -> list[str]:
    if limit < 1:
        raise ValueError("limit must be positive")
    return [text[index:index + limit] for index in range(0, len(text), limit)]


class WeixinPoller:
    def __init__(
        self,
        account_id: str,
        client: WeixinClient,
        state: StatePort,
        handler: ConversationHandler,
        *,
        pairing: PairingPort | None = None,
        poll_timeout_seconds: float = 35,
        typing_refresh_seconds: float = 5,
    ) -> None:
        self._account_id = account_id
        self._client = client
        self._state = state
        self._handler = handler
        self._pairing = pairing
        self._poll_timeout = poll_timeout_seconds
        self._typing_refresh = typing_refresh_seconds
        self._owner_lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self.status = "ready"

    async def process(self, update: WeixinUpdate) -> None:
        if update.message.message_type is not WeixinMessageType.TEXT:
            return
        account = await self._state.get_account(self._account_id)
        if account.owner_id != update.message.peer_id:
            if self._pairing is not None:
                code = await self._pairing.observe(self._account_id, update.message.peer_id)
                logger.warning("Weixin owner pairing requested; local approval code=%s", code)
            return
        trace_id = str(uuid4())
        if not await self._state.accept_update(self._account_id, update, trace_id):
            return
        async with self._owner_lock:
            ticket = await self._start_typing(account.owner_id, update.context_token)
            refresh_task = (
                asyncio.create_task(self._refresh_typing(account.owner_id, ticket))
                if ticket else None
            )
            try:
                try:
                    reply = await self._handler(
                        account.owner_id, update.message.text or "", trace_id
                    )
                except Exception:
                    logger.exception("Agent failed; sending visible Weixin fallback")
                    reply = AGENT_FAILURE_REPLY
                for part in chunk_text(reply):
                    await self._client.send_text(
                        account.owner_id, part, update.context_token, client_id=trace_id
                    )
            finally:
                if refresh_task is not None:
                    refresh_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await refresh_task
                if ticket:
                    await self._stop_typing(account.owner_id, ticket)

    async def _start_typing(self, peer_id: str, context_token: str) -> str | None:
        try:
            ticket = await self._client.get_typing_ticket(peer_id, context_token)
            await self._client.send_typing(peer_id, ticket, active=True)
            return ticket
        except Exception:
            logger.warning("Unable to start Weixin typing indicator", exc_info=True)
            return None

    async def _refresh_typing(self, peer_id: str, ticket: str) -> None:
        while True:
            await asyncio.sleep(self._typing_refresh)
            try:
                await self._client.send_typing(peer_id, ticket, active=True)
            except Exception:
                logger.warning("Unable to refresh Weixin typing indicator", exc_info=True)

    async def _stop_typing(self, peer_id: str, ticket: str) -> None:
        try:
            await self._client.send_typing(peer_id, ticket, active=False)
        except Exception:
            logger.warning("Unable to stop Weixin typing indicator", exc_info=True)

    async def run(self) -> None:
        failures = 0
        self.status = "polling"
        await self._state.set_status(self._account_id, "polling")
        while not self._stop.is_set():
            try:
                account = await self._state.get_account(self._account_id)
                batch = await self._client.get_updates(
                    account.cursor, timeout_seconds=self._poll_timeout
                )
                for update in batch.updates:
                    await self.process(update)
                await self._state.save_cursor(self._account_id, batch.cursor)
                failures = 0
            except SessionExpiredError:
                self.status = "relogin_required"
                await self._state.set_status(self._account_id, "relogin_required")
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                failures += 1
                self.status = "degraded"
                logger.exception(
                    "Weixin polling failed account_id=%s consecutive_failures=%s",
                    self._account_id,
                    failures,
                )
                await self._state.set_status(self._account_id, "degraded")
                await asyncio.sleep(30 if failures >= 3 else 2)

    def stop(self) -> None:
        self._stop.set()

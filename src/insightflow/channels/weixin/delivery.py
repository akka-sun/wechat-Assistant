from typing import Protocol

from insightflow.channels.weixin.client import WeixinClient
from insightflow.channels.weixin.poller import chunk_text


class MissingContextToken(RuntimeError):
    """The owner must message the bot once before proactive delivery."""


class DeliveryStatePort(Protocol):
    async def get_account(self, account_id: str): ...


class WeixinDeliveryClient:
    def __init__(
        self,
        account_id: str,
        client: WeixinClient,
        state: DeliveryStatePort,
    ) -> None:
        self._account_id = account_id
        self._client = client
        self._state = state

    async def send(self, payload: dict[str, object]) -> None:
        account = await self._state.get_account(self._account_id)
        if not account.owner_id or not account.context_token:
            raise MissingContextToken(
                "The owner must send a message before scheduled WeChat delivery"
            )
        markdown = payload.get("markdown")
        text = (
            str(markdown.get("content") or "")
            if isinstance(markdown, dict)
            else str(payload.get("text") or payload.get("content") or "")
        )
        if not text.strip():
            raise ValueError("delivery payload has no text content")
        for part in chunk_text(text):
            await self._client.send_text(account.owner_id, part, account.context_token)

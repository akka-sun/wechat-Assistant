from unittest.mock import AsyncMock

import pytest

from insightflow.channels.weixin.delivery import MissingContextToken, WeixinDeliveryClient


class Account:
    owner_id = "owner"
    context_token = "ctx"


@pytest.mark.asyncio
async def test_delivery_uses_latest_owner_context() -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    ilink = AsyncMock()
    client = WeixinDeliveryClient("bot", ilink, state)

    await client.send({"markdown": {"content": "daily digest"}})

    ilink.send_text.assert_awaited_once_with("owner", "daily digest", "ctx")


@pytest.mark.asyncio
async def test_delivery_defers_without_context_token() -> None:
    account = Account()
    account.context_token = None
    state = AsyncMock()
    state.get_account.return_value = account

    with pytest.raises(MissingContextToken):
        await WeixinDeliveryClient("bot", AsyncMock(), state).send({"text": "digest"})

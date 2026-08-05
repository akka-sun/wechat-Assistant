import json

import httpx
import pytest

from insightflow.channels.weixin.client import SessionExpiredError, WeixinClient
from insightflow.channels.weixin.models import WeixinCredentials


@pytest.mark.asyncio
async def test_send_text_uses_ilink_contract() -> None:
    seen: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen
        seen = request
        return httpx.Response(200, json={"ret": 0})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = WeixinClient(WeixinCredentials(account_id="bot", token="secret"), http)
        await client.send_text("owner", "hello", "ctx-1", client_id="trace-1")

    assert seen is not None
    body = json.loads(seen.content)
    assert seen.url.path == "/ilink/bot/sendmessage"
    assert seen.headers["authorization"] == "Bearer secret"
    assert body["msg"]["context_token"] == "ctx-1"
    assert body["msg"]["item_list"][0]["text_item"]["text"] == "hello"


@pytest.mark.asyncio
async def test_get_typing_ticket_uses_conversation_context() -> None:
    seen: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen
        seen = request
        return httpx.Response(200, json={"ret": 0, "typing_ticket": "ticket-1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = WeixinClient(WeixinCredentials(account_id="bot", token="secret"), http)
        ticket = await client.get_typing_ticket("owner", "ctx-1")

    assert ticket == "ticket-1"
    assert seen is not None
    assert seen.url.path == "/ilink/bot/getconfig"
    assert json.loads(seen.content)["context_token"] == "ctx-1"


@pytest.mark.asyncio
async def test_send_typing_maps_boolean_to_ilink_status() -> None:
    statuses: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        statuses.append(json.loads(request.content)["status"])
        return httpx.Response(200, json={"ret": 0})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = WeixinClient(WeixinCredentials(account_id="bot", token="secret"), http)
        await client.send_typing("owner", "ticket-1", active=True)
        await client.send_typing("owner", "ticket-1", active=False)

    assert statuses == [1, 2]


@pytest.mark.asyncio
async def test_get_updates_normalizes_text_messages() -> None:
    payload = {
        "ret": 0,
        "get_updates_buf": "cursor-2",
        "msgs": [{
            "message_id": "m1", "from_user_id": "owner", "context_token": "ctx",
            "item_list": [{"type": 1, "text_item": {"text": "hello"}}],
        }],
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as http:
        batch = await WeixinClient(
            WeixinCredentials(account_id="bot", token="secret"), http
        ).get_updates("cursor-1", timeout_seconds=1)

    assert batch.updates[0].message.text == "hello"
    assert batch.cursor == "cursor-2"


@pytest.mark.asyncio
async def test_empty_poll_still_returns_advanced_cursor() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"ret": 0, "get_updates_buf": "cursor-2", "msgs": []})
    )
    async with httpx.AsyncClient(transport=transport) as http:
        batch = await WeixinClient(
            WeixinCredentials(account_id="bot", token="secret"), http
        ).get_updates("cursor-1", timeout_seconds=1)

    assert batch.cursor == "cursor-2"
    assert batch.updates == []


@pytest.mark.asyncio
async def test_session_expiry_is_typed() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"errcode": -14}))
    async with httpx.AsyncClient(transport=transport) as http:
        client = WeixinClient(WeixinCredentials(account_id="bot", token="secret"), http)
        with pytest.raises(SessionExpiredError):
            await client.get_updates("", timeout_seconds=1)

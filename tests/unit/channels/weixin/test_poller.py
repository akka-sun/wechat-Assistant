import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from insightflow.channels.weixin.client import SessionExpiredError
from insightflow.channels.weixin.models import WeixinMessage, WeixinMessageType, WeixinUpdate
from insightflow.channels.weixin.poller import WeixinPoller, chunk_text


class Account:
    account_id = "bot"
    owner_id = "owner"
    cursor = ""


def update(peer: str = "owner", message_id: str = "m1") -> WeixinUpdate:
    return WeixinUpdate(
        cursor="c2", context_token="ctx",
        message=WeixinMessage(
            message_id=message_id, peer_id=peer,
            message_type=WeixinMessageType.TEXT, text="hello",
        ),
    )


@pytest.mark.asyncio
async def test_owner_message_runs_once_and_sends_reply() -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    state.accept_update.side_effect = [True, False]
    client = AsyncMock()
    client.get_typing_ticket.return_value = "ticket-1"
    handler = AsyncMock(return_value="answer")
    poller = WeixinPoller("bot", client, state, handler)

    await poller.process(update())
    await poller.process(update())

    handler.assert_awaited_once()
    client.send_text.assert_awaited_once_with(
        "owner", "answer", "ctx", client_id=handler.await_args.args[2]
    )
    assert [call.kwargs["active"] for call in client.send_typing.await_args_list] == [True, False]


@pytest.mark.asyncio
async def test_typing_is_refreshed_during_long_agent_run() -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    state.accept_update.return_value = True
    client = AsyncMock()
    client.get_typing_ticket.return_value = "ticket-1"

    async def slow_handler(*_args) -> str:
        await asyncio.sleep(0.025)
        return "answer"

    poller = WeixinPoller(
        "bot", client, state, slow_handler, typing_refresh_seconds=0.01
    )

    await poller.process(update())

    active_values = [call.kwargs["active"] for call in client.send_typing.await_args_list]
    assert active_values[0] is True
    assert active_values[-1] is False
    assert active_values.count(True) >= 2


@pytest.mark.asyncio
async def test_typing_failure_does_not_block_agent_reply() -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    state.accept_update.return_value = True
    client = AsyncMock()
    client.get_typing_ticket.side_effect = RuntimeError("typing unavailable")
    handler = AsyncMock(return_value="answer")
    poller = WeixinPoller("bot", client, state, handler)

    await poller.process(update())

    handler.assert_awaited_once()
    client.send_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_agent_failure_sends_visible_fallback_reply() -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    state.accept_update.return_value = True
    client = AsyncMock()
    client.get_typing_ticket.return_value = "ticket-1"
    handler = AsyncMock(side_effect=RuntimeError("agent failed"))
    poller = WeixinPoller("bot", client, state, handler)

    await poller.process(update())

    client.send_text.assert_awaited_once()
    assert "暂时无法完成" in client.send_text.await_args.args[1]


@pytest.mark.asyncio
async def test_non_owner_never_reaches_agent(caplog) -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    handler = AsyncMock()
    pairing = AsyncMock()
    pairing.observe.return_value = "123456"
    poller = WeixinPoller("bot", AsyncMock(), state, handler, pairing=pairing)

    await poller.process(update(peer="stranger"))

    handler.assert_not_awaited()
    pairing.observe.assert_awaited_once_with("bot", "stranger")
    assert "123456" in caplog.text


def test_chunk_text_preserves_all_characters() -> None:
    assert chunk_text("x" * 8001, 4000) == ["x" * 4000, "x" * 4000, "x"]


@pytest.mark.asyncio
async def test_expired_session_stops_with_health_status() -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    client = AsyncMock()
    client.get_updates.side_effect = SessionExpiredError("expired")
    poller = WeixinPoller("bot", client, state, AsyncMock())

    await poller.run()

    assert poller.status == "relogin_required"


@pytest.mark.asyncio
async def test_empty_poll_persists_advanced_cursor() -> None:
    from insightflow.channels.weixin.models import WeixinUpdateBatch

    state = AsyncMock()
    state.get_account.return_value = Account()
    client = AsyncMock()
    client.get_updates.side_effect = [
        WeixinUpdateBatch(cursor="cursor-2", updates=[]),
        SessionExpiredError("stop"),
    ]
    poller = WeixinPoller("bot", client, state, AsyncMock())

    await poller.run()

    state.save_cursor.assert_awaited_once_with("bot", "cursor-2")


@pytest.mark.asyncio
async def test_poll_failure_logs_exception_details(caplog, monkeypatch) -> None:
    state = AsyncMock()
    state.get_account.return_value = Account()
    client = AsyncMock()
    client.get_updates.side_effect = [RuntimeError("agent output invalid")]
    poller = WeixinPoller("bot", client, state, AsyncMock())

    async def stop_after_failure(_seconds: float) -> None:
        poller.stop()

    monkeypatch.setattr(asyncio, "sleep", stop_after_failure)
    with caplog.at_level(logging.ERROR):
        await poller.run()

    assert "Weixin polling failed" in caplog.text
    assert "agent output invalid" in caplog.text

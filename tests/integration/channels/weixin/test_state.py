import os
from uuid import uuid4

import pytest

from insightflow.channels.weixin.models import WeixinMessage, WeixinMessageType, WeixinUpdate
from insightflow.channels.weixin.state import OwnerAlreadyPaired, WeixinStateRepository
from insightflow.db.session import create_session_factory


@pytest.mark.asyncio
async def test_state_pairs_once_and_deduplicates_messages() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    account_id = f"bot-{uuid4()}"
    update = WeixinUpdate(
        cursor="cursor-2", context_token="ctx-1",
        message=WeixinMessage(
            message_id="msg-1", peer_id="owner", message_type=WeixinMessageType.TEXT,
            text="hello",
        ),
    )
    async with factory() as session:
        repository = WeixinStateRepository(session)
        await repository.ensure_account(account_id)
        await repository.pair_owner(account_id, "owner")
        assert await repository.accept_update(account_id, update, "trace-1") is True
        assert await repository.accept_update(account_id, update, "trace-1") is False
        state = await repository.get_account(account_id)

    assert state.owner_id == "owner"
    assert state.cursor == "cursor-2"
    assert state.context_token == "ctx-1"


@pytest.mark.asyncio
async def test_owner_cannot_be_replaced_remotely() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    account_id = f"bot-{uuid4()}"
    async with factory() as session:
        repository = WeixinStateRepository(session)
        await repository.ensure_account(account_id)
        await repository.pair_owner(account_id, "owner-a")
        with pytest.raises(OwnerAlreadyPaired):
            await repository.pair_owner(account_id, "owner-b")


@pytest.mark.asyncio
async def test_long_lived_repository_observes_owner_paired_by_another_session() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    account_id = f"bot-{uuid4()}"
    async with factory() as poll_session:
        polling_repository = WeixinStateRepository(poll_session)
        cached = await polling_repository.ensure_account(account_id)
        assert cached.owner_id is None

        async with factory() as cli_session:
            await WeixinStateRepository(cli_session).pair_owner(account_id, "owner")

        refreshed = await polling_repository.get_account(account_id)

    assert refreshed.owner_id == "owner"

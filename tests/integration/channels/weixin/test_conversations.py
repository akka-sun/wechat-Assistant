import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from insightflow.channels.weixin.conversations import ConversationRepository
from insightflow.db.session import create_session_factory
from insightflow.runtime.messages import Role


@pytest.mark.asyncio
async def test_conversation_reuses_active_session_and_preserves_history() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    account_id = f"bot-{uuid4()}"
    now = datetime(2026, 8, 5, 8, tzinfo=UTC)
    async with factory() as session:
        repository = ConversationRepository(session)
        conversation = await repository.get_or_create(account_id, "owner", now=now)
        await repository.append_message(conversation.id, Role.USER, "first", "trace-1", now=now)
        await repository.append_message(
            conversation.id, Role.ASSISTANT, "answer", "trace-1", now=now
        )

        reused = await repository.get_or_create(
            account_id, "owner", now=now + timedelta(hours=23)
        )
        history = await repository.history(reused.id)

    assert reused.id == conversation.id
    assert [(message.role, message.content) for message in history] == [
        (Role.USER, "first"),
        (Role.ASSISTANT, "answer"),
    ]


@pytest.mark.asyncio
async def test_expired_or_explicitly_reset_conversation_gets_new_id() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    account_id = f"bot-{uuid4()}"
    now = datetime(2026, 8, 5, 8, tzinfo=UTC)
    async with factory() as session:
        repository = ConversationRepository(session)
        first = await repository.get_or_create(account_id, "owner", now=now)
        expired = await repository.get_or_create(
            account_id, "owner", now=now + timedelta(hours=24, seconds=1)
        )
        reset = await repository.start_new(
            account_id, "owner", now=now + timedelta(hours=25)
        )

    assert expired.id != first.id
    assert reset.id != expired.id

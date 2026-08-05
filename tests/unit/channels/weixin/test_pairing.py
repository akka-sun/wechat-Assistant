from unittest.mock import AsyncMock

import pytest

from insightflow.channels.weixin.pair import RedisPairingStore, approve_pairing


class FakeRedis:
    def __init__(self) -> None:
        self.values = {}

    async def set(self, key, value, ex=None):
        self.values[key] = value

    async def get(self, key):
        return self.values.get(key)

    async def delete(self, key):
        self.values.pop(key, None)


@pytest.mark.asyncio
async def test_pairing_code_is_single_use() -> None:
    store = RedisPairingStore(FakeRedis())
    code = await store.observe("bot", "owner")

    assert await store.consume("bot", code) == "owner"
    assert await store.consume("bot", code) is None


@pytest.mark.asyncio
async def test_approval_pairs_consumed_peer() -> None:
    pairing = RedisPairingStore(FakeRedis())
    code = await pairing.observe("bot", "owner")
    state = type("State", (), {"pair_owner": AsyncMock()})()

    assert await approve_pairing("bot", code, pairing, state) is True
    state.pair_owner.assert_awaited_once_with("bot", "owner")

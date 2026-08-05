import hashlib
from typing import Protocol


class OwnerStatePort(Protocol):
    async def pair_owner(self, account_id: str, owner_id: str) -> None: ...


class RedisPairingStore:
    def __init__(self, redis, ttl_seconds: int = 600) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    @staticmethod
    def code(account_id: str, peer_id: str) -> str:
        digest = hashlib.sha256(f"{account_id}:{peer_id}".encode()).hexdigest()
        return str(int(digest[:8], 16) % 1_000_000).zfill(6)

    async def observe(self, account_id: str, peer_id: str) -> str:
        code = self.code(account_id, peer_id)
        await self._redis.set(f"weixin:pair:{account_id}:{code}", peer_id, ex=self._ttl)
        return code

    async def consume(self, account_id: str, code: str) -> str | None:
        key = f"weixin:pair:{account_id}:{code}"
        peer_id = await self._redis.get(key)
        if peer_id is None:
            return None
        await self._redis.delete(key)
        return peer_id.decode() if isinstance(peer_id, bytes) else str(peer_id)


async def approve_pairing(
    account_id: str,
    code: str,
    pairing: RedisPairingStore,
    state: OwnerStatePort,
) -> bool:
    peer_id = await pairing.consume(account_id, code)
    if peer_id is None:
        return False
    await state.pair_owner(account_id, peer_id)
    return True


async def _main(account_id: str, code: str) -> bool:
    from redis.asyncio import Redis

    from insightflow.channels.weixin.state import WeixinStateRepository
    from insightflow.config import get_settings
    from insightflow.db.session import create_session_factory

    settings = get_settings()
    redis = Redis.from_url(settings.redis_url)
    try:
        async with create_session_factory(settings.database_url)() as session:
            return await approve_pairing(
                account_id,
                code,
                RedisPairingStore(redis),
                WeixinStateRepository(session),
            )
    finally:
        await redis.aclose()


def main() -> None:
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="Approve the single WeChat owner locally")
    parser.add_argument("account_id")
    parser.add_argument("code")
    arguments = parser.parse_args()
    if not asyncio.run(_main(arguments.account_id, arguments.code)):
        raise SystemExit("配对码无效或已过期")
    print("唯一 owner 配对成功")


if __name__ == "__main__":
    main()

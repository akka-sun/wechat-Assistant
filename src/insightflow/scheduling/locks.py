from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, Field


class RedisPort(Protocol):
    async def set(self, key: str, value: str, *, ex: int, nx: bool): ...

    async def eval(self, script: str, numkeys: int, key: str, token: str): ...


class LockLease(BaseModel):
    key: str
    token: str
    ttl: int = Field(gt=0)


RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""


class RedisLock:
    def __init__(self, redis: RedisPort, prefix: str = "insightflow:lock:") -> None:
        self._redis = redis
        self._prefix = prefix

    async def acquire(self, key: str, ttl: int) -> LockLease | None:
        token = uuid4().hex
        acquired = await self._redis.set(self._prefix + key, token, ex=ttl, nx=True)
        return LockLease(key=key, token=token, ttl=ttl) if acquired else None

    async def release(self, lease: LockLease) -> bool:
        result = await self._redis.eval(
            RELEASE_SCRIPT, 1, self._prefix + lease.key, lease.token
        )
        return bool(result)

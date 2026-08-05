from datetime import date

import pytest

from insightflow.app import create_app
from insightflow.config import Settings
from insightflow.scheduling.jobs import JobRunner
from insightflow.scheduling.locks import RedisLock


class FakeRedis:
    def __init__(self) -> None:
        self.values = {}

    async def set(self, key, value, ex, nx):
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def eval(self, script, numkeys, key, token):
        if self.values.get(key) == token:
            del self.values[key]
            return 1
        return 0


@pytest.mark.asyncio
async def test_second_digest_job_skips_when_lock_is_held() -> None:
    lock = RedisLock(FakeRedis())
    await lock.acquire("digest:u1:2026-08-03", ttl=300)
    calls = []
    runner = JobRunner(lock, digest_handler=lambda user_id: calls.append(user_id))

    outcome = await runner.run_digest("u1", date(2026, 8, 3))

    assert outcome.status == "locked"
    assert calls == []


@pytest.mark.asyncio
async def test_lock_release_is_token_safe() -> None:
    lock = RedisLock(FakeRedis())
    lease = await lock.acquire("job", ttl=30)

    assert lease is not None
    assert await lock.release(lease) is True
    assert await lock.acquire("job", ttl=30) is not None


def test_job_runner_rejects_non_positive_attempt_limit() -> None:
    with pytest.raises(ValueError):
        JobRunner(RedisLock(FakeRedis()), max_attempts=0)


@pytest.mark.asyncio
async def test_app_lifespan_starts_registered_collect_and_digest_jobs() -> None:
    app = create_app(Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://localhost:56379/0",
        weixin_enabled=False,
    ))

    assert {job.id for job in app.state.scheduler.get_jobs()} == {
        "collect-sources", "deliver-digests"
    }
    async with app.router.lifespan_context(app):
        assert app.state.scheduler.running is True

    assert app.state.scheduler.running is False

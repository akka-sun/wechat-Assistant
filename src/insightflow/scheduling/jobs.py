import asyncio
import inspect
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Literal

from pydantic import BaseModel

from insightflow.scheduling.locks import RedisLock


class JobOutcome(BaseModel):
    status: Literal["completed", "locked", "failed"]
    attempts: int = 0


async def _invoke(handler: Callable, *args) -> None:
    result = handler(*args)
    if inspect.isawaitable(result):
        await result


class JobRunner:
    def __init__(
        self,
        lock: RedisLock,
        *,
        collect_handler: Callable[[], Awaitable[None] | None] | None = None,
        digest_handler: Callable[[str], Awaitable[None] | None] | None = None,
        max_attempts: int = 3,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        self._lock = lock
        self._collect_handler = collect_handler
        self._digest_handler = digest_handler
        self._max_attempts = max_attempts
        self._idle = asyncio.Event()
        self._idle.set()
        self._active = 0

    async def run_collect(self, day: date) -> JobOutcome:
        return await self._run(f"collect:{day.isoformat()}", 300, self._collect_handler)

    async def run_digest(self, user_id: str, day: date) -> JobOutcome:
        handler = None
        if self._digest_handler is not None:
            async def run_user_digest() -> None:
                assert self._digest_handler is not None
                await _invoke(self._digest_handler, user_id)

            handler = run_user_digest
        return await self._run(f"digest:{user_id}:{day.isoformat()}", 300, handler)

    async def _run(self, key: str, ttl: int, handler: Callable | None) -> JobOutcome:
        lease = await self._lock.acquire(key, ttl)
        if lease is None:
            return JobOutcome(status="locked")
        try:
            if handler is None:
                return JobOutcome(status="failed", attempts=0)
            self._active += 1
            self._idle.clear()
            for attempt in range(1, self._max_attempts + 1):
                try:
                    await _invoke(handler)
                    return JobOutcome(status="completed", attempts=attempt)
                except Exception:
                    if attempt == self._max_attempts:
                        return JobOutcome(status="failed", attempts=attempt)
            raise AssertionError("unreachable")
        finally:
            if handler is not None:
                self._active -= 1
                if self._active == 0:
                    self._idle.set()
            await self._lock.release(lease)

    async def wait_idle(self) -> None:
        """Wait until in-flight jobs have released their distributed leases."""
        await self._idle.wait()


async def collect_job(runner: JobRunner, day: date) -> JobOutcome:
    return await runner.run_collect(day)


async def digest_job(runner: JobRunner, user_id: str, day: date) -> JobOutcome:
    return await runner.run_digest(user_id, day)


async def scheduled_collect_entrypoint(app) -> None:
    await collect_job(app.state.job_runner, date.today())


async def scheduled_digest_entrypoint(app) -> None:
    user_ids = app.state.digest_user_ids()
    if inspect.isawaitable(user_ids):
        user_ids = await user_ids
    for user_id in user_ids:
        await digest_job(app.state.job_runner, user_id, date.today())

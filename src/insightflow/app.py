import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import select

from insightflow.api.feedback import router as feedback_router
from insightflow.api.demo import router as demo_router
from insightflow.api.subscriptions import router as subscriptions_router
from insightflow.api.wecom import router as wecom_router
from insightflow.config import Settings, get_settings
from insightflow.db.tables import SubscriptionRow
from insightflow.db.session import create_session_factory
from insightflow.demo import LearningLoopSystem
from insightflow.scheduling.jobs import (
    JobRunner,
    scheduled_collect_entrypoint,
    scheduled_digest_entrypoint,
)
from insightflow.scheduling.locks import RedisLock


def create_app(
    settings: Settings | None = None,
    *,
    collect_handler: Callable[[], Awaitable[None]] | None = None,
    digest_handler: Callable[[str], Awaitable[None]] | None = None,
    digest_user_ids: Callable[[], Awaitable[list[str]]] | None = None,
) -> FastAPI:
    """Build the HTTP application without performing external I/O."""

    resolved_settings = settings or get_settings()
    scheduler = AsyncIOScheduler(timezone=resolved_settings.weixin_timezone)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        redis = Redis.from_url(app.state.settings.redis_url)
        app.state.redis = redis

        async def local_research(user_id: str, objective: str) -> None:
            async with app.state.session_factory() as session:
                system = LearningLoopSystem(session=session, redis=redis, user_id=user_id)
                await system.ingest_and_research(objective)

        async def run_collect() -> None:
            if collect_handler is None:
                await local_research("scheduled-demo", "scheduled agent ecosystem release")
            else:
                await collect_handler()

        async def run_digest(user_id: str) -> None:
            if digest_handler is None:
                await local_research(user_id, "scheduled subscription research digest")
            else:
                await digest_handler(user_id)

        app.state.job_runner = JobRunner(
            RedisLock(redis),
            collect_handler=run_collect,
            digest_handler=run_digest,
        )
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown(wait=False)
            await asyncio.sleep(0)
            await app.state.job_runner.wait_idle()
            await redis.aclose()

    app = FastAPI(title="InsightFlow", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.session_factory = create_session_factory(app.state.settings.database_url)
    app.state.scheduler = scheduler
    async def database_user_ids() -> list[str]:
        if digest_user_ids is not None:
            return await digest_user_ids()
        async with app.state.session_factory() as session:
            values = await session.execute(select(SubscriptionRow.user_id).distinct())
            return list(values.scalars())

    app.state.digest_user_ids = database_user_ids
    scheduler.add_job(
        scheduled_collect_entrypoint,
        "interval",
        minutes=15,
        args=[app],
        id="collect-sources",
        replace_existing=True,
    )
    scheduler.add_job(
        scheduled_digest_entrypoint,
        "cron",
        hour=resolved_settings.weixin_digest_hour,
        args=[app],
        id="deliver-digests",
        replace_existing=True,
    )
    app.include_router(subscriptions_router)
    app.include_router(demo_router)
    app.include_router(feedback_router)
    app.include_router(wecom_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "insightflow"}

    return app

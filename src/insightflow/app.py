import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Protocol

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import select

from insightflow.api.demo import router as demo_router
from insightflow.api.feedback import router as feedback_router
from insightflow.api.subscriptions import router as subscriptions_router
from insightflow.api.wecom import router as wecom_router
from insightflow.channels.weixin.client import WeixinClient
from insightflow.channels.weixin.credentials import CredentialStore
from insightflow.channels.weixin.delivery import WeixinDeliveryClient
from insightflow.channels.weixin.models import WeixinCredentials
from insightflow.channels.weixin.pair import RedisPairingStore
from insightflow.channels.weixin.poller import WeixinPoller
from insightflow.channels.weixin.state import WeixinStateRepository
from insightflow.composition import build_conversation_handler
from insightflow.config import Settings, get_settings
from insightflow.db.session import create_session_factory
from insightflow.db.tables import SubscriptionRow, WeixinAccountRow
from insightflow.demo import LearningLoopSystem
from insightflow.digests.service import ScheduledDigestService, resolve_digest_handler
from insightflow.scheduling.jobs import (
    JobRunner,
    scheduled_collect_entrypoint,
    scheduled_digest_entrypoint,
)
from insightflow.scheduling.locks import RedisLock


class PollerPort(Protocol):
    async def run(self) -> None: ...
    def stop(self) -> None: ...


def create_app(
    settings: Settings | None = None,
    *,
    collect_handler: Callable[[], Awaitable[None]] | None = None,
    digest_handler: Callable[[str], Awaitable[None]] | None = None,
    digest_user_ids: Callable[[], Awaitable[list[str]]] | None = None,
    weixin_poller: PollerPort | None = None,
) -> FastAPI:
    """Build the HTTP application without performing external I/O."""

    resolved_settings = settings or get_settings()
    scheduler = AsyncIOScheduler(timezone=resolved_settings.weixin_timezone)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        redis = Redis.from_url(app.state.settings.redis_url)
        app.state.redis = redis
        poller_task: asyncio.Task | None = None
        active_poller = weixin_poller
        poll_session = None
        weixin_http = None
        weixin_credentials = None
        weixin_provider_client = None
        conversation_handler = None
        delivery_client = None
        if app.state.settings.weixin_enabled and active_poller is None:
            settings = app.state.settings
            if settings.weixin_account_id and settings.weixin_token:
                weixin_credentials = WeixinCredentials(
                    account_id=settings.weixin_account_id,
                    token=settings.weixin_token,
                    base_url=settings.weixin_base_url,
                )
            else:
                weixin_credentials = CredentialStore(
                    Path(settings.weixin_data_dir) / "account.json"
                ).load()
            if weixin_credentials is None:
                app.state.weixin_status = "relogin_required"
            else:
                weixin_http = httpx.AsyncClient(trust_env=True)
                poll_session = app.state.session_factory()
                state = WeixinStateRepository(poll_session)
                await state.ensure_account(weixin_credentials.account_id)
                if settings.weixin_owner_id:
                    await state.pair_owner(weixin_credentials.account_id, settings.weixin_owner_id)
                weixin_provider_client = WeixinClient(weixin_credentials, weixin_http)
                conversation_handler = build_conversation_handler(
                    settings,
                    app.state.session_factory,
                    weixin_http,
                    weixin_credentials.account_id,
                )
                active_poller = WeixinPoller(
                    weixin_credentials.account_id,
                    weixin_provider_client,
                    state,
                    conversation_handler,
                    pairing=RedisPairingStore(redis),
                    poll_timeout_seconds=settings.weixin_poll_timeout_seconds,
                )
                delivery_client = WeixinDeliveryClient(
                    weixin_credentials.account_id,
                    weixin_provider_client,
                    state,
                )
        if app.state.settings.weixin_enabled and active_poller is not None:
            app.state.weixin_status = "polling"
            app.state.weixin_poller = active_poller
            poller_task = asyncio.create_task(active_poller.run(), name="weixin-poll")
            await asyncio.sleep(0)

        async def local_research(user_id: str, objective: str) -> None:
            async with app.state.session_factory() as session:
                delivery_client = None
                if weixin_credentials is not None and weixin_provider_client is not None:
                    delivery_client = WeixinDeliveryClient(
                        weixin_credentials.account_id,
                        weixin_provider_client,
                        WeixinStateRepository(session),
                    )
                system = LearningLoopSystem(
                    session=session,
                    redis=redis,
                    user_id=user_id,
                    delivery_client=delivery_client,
                )
                await system.ingest_and_research(objective)

        async def load_subscription(user_id: str):
            async with app.state.session_factory() as session:
                result = await session.execute(
                    select(SubscriptionRow)
                    .where(SubscriptionRow.user_id == user_id)
                    .order_by(SubscriptionRow.created_at.desc())
                    .limit(1)
                )
                return result.scalar_one_or_none()

        effective_digest_handler = digest_handler
        if (
            effective_digest_handler is None
            and conversation_handler is not None
            and delivery_client is not None
        ):
            digest_service = ScheduledDigestService(
                subscription_loader=load_subscription,
                research_handler=conversation_handler,
                delivery_handler=delivery_client.send,
            )
            effective_digest_handler = resolve_digest_handler(None, digest_service)

        async def run_collect() -> None:
            if collect_handler is None:
                await local_research("scheduled-demo", "scheduled agent ecosystem release")
            else:
                await collect_handler()

        async def run_digest(user_id: str) -> None:
            if effective_digest_handler is None:
                raise RuntimeError("Scheduled digest delivery requires an active Weixin account")
            await effective_digest_handler(user_id)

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
            if poller_task is not None and active_poller is not None:
                active_poller.stop()
                poller_task.cancel()
                try:
                    await poller_task
                except asyncio.CancelledError:
                    pass
            if poll_session is not None:
                await poll_session.close()
            if weixin_http is not None:
                await weixin_http.aclose()
            await asyncio.sleep(0)
            await app.state.job_runner.wait_idle()
            await redis.aclose()

    app = FastAPI(title="InsightFlow", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.session_factory = create_session_factory(app.state.settings.database_url)
    app.state.scheduler = scheduler
    app.state.weixin_status = "disabled" if not resolved_settings.weixin_enabled else "starting"

    async def database_user_ids() -> list[str]:
        if digest_user_ids is not None:
            return await digest_user_ids()
        async with app.state.session_factory() as session:
            values = await session.execute(select(SubscriptionRow.user_id).distinct())
            user_ids = set(values.scalars())
            if resolved_settings.weixin_enabled:
                owners = await session.execute(
                    select(WeixinAccountRow.owner_id).where(WeixinAccountRow.owner_id.is_not(None))
                )
                user_ids.update(owner for owner in owners.scalars() if owner)
            return sorted(user_ids)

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
        poller = getattr(app.state, "weixin_poller", None)
        channel_status = getattr(poller, "status", app.state.weixin_status)
        return {
            "status": "ok",
            "service": "insightflow",
            "weixin": channel_status,
        }

    return app

import inspect
from collections.abc import Callable
from typing import Protocol
from uuid import uuid4


class SubscriptionView(Protocol):
    topics: list[str]
    negative_keywords: list[str]
    sources: list[str]


class MissingSubscription(RuntimeError):
    """A scheduled digest was requested for a user without a subscription."""


def resolve_digest_handler(injected_handler: Callable | None, service) -> Callable:
    async def run(user_id: str) -> None:
        handler = injected_handler if injected_handler is not None else service.send
        result = handler(user_id)
        if inspect.isawaitable(result):
            await result

    return run


class ScheduledDigestService:
    def __init__(
        self,
        *,
        subscription_loader: Callable,
        research_handler: Callable,
        delivery_handler: Callable,
    ) -> None:
        self._subscription_loader = subscription_loader
        self._research_handler = research_handler
        self._delivery_handler = delivery_handler

    async def send(self, user_id: str) -> None:
        subscription = await self._invoke(self._subscription_loader, user_id)
        if subscription is None:
            raise MissingSubscription(f"No active subscription for user {user_id}")
        objective = self._objective(subscription)
        content = await self._invoke(
            self._research_handler, user_id, objective, str(uuid4())
        )
        await self._invoke(
            self._delivery_handler,
            {"msgtype": "markdown", "markdown": {"content": content}},
        )

    @staticmethod
    async def _invoke(callable_: Callable, *args):
        result = callable_(*args)
        return await result if inspect.isawaitable(result) else result

    @staticmethod
    def _objective(subscription: SubscriptionView) -> str:
        topics = "、".join(subscription.topics)
        excluded = "、".join(subscription.negative_keywords) or "无"
        sources = "、".join(subscription.sources)
        return (
            f"生成今日研究日报。关注主题：{topics}；排除关键词：{excluded}；"
            f"优先来源：{sources}。只陈述有证据支持的最新信息，并附来源。"
        )

from types import SimpleNamespace
from uuid import UUID

import pytest

from insightflow.digests.service import (
    MissingSubscription,
    ScheduledDigestService,
    resolve_digest_handler,
)


@pytest.mark.asyncio
async def test_send_builds_subscription_objective_and_delivers_agent_output() -> None:
    objectives: list[tuple[str, str, str]] = []
    payloads: list[dict[str, object]] = []
    subscription = SimpleNamespace(
        topics=["agent security", "prompt injection"],
        negative_keywords=["sponsored"],
        sources=["arxiv", "github"],
    )

    async def research(user_id: str, objective: str, trace_id: str) -> str:
        objectives.append((user_id, objective, trace_id))
        return "## 今日研究日报\n真实研究内容"

    async def deliver(payload: dict[str, object]) -> None:
        payloads.append(payload)

    service = ScheduledDigestService(
        subscription_loader=lambda user_id: subscription,
        research_handler=research,
        delivery_handler=deliver,
    )

    await service.send("owner")

    assert len(objectives) == 1
    user_id, objective, trace_id = objectives[0]
    assert user_id == "owner"
    assert objective == (
        "生成今日研究日报。关注主题：agent security、prompt injection；"
        "排除关键词：sponsored；优先来源：arxiv、github。"
        "只陈述有证据支持的最新信息，并附来源。"
    )
    assert str(UUID(trace_id)) == trace_id
    assert payloads == [
        {"msgtype": "markdown", "markdown": {"content": "## 今日研究日报\n真实研究内容"}}
    ]


@pytest.mark.asyncio
async def test_send_rejects_user_without_subscription() -> None:
    service = ScheduledDigestService(
        subscription_loader=lambda user_id: None,
        research_handler=lambda user_id, objective: "unused",
        delivery_handler=lambda payload: None,
    )

    with pytest.raises(MissingSubscription, match="owner"):
        await service.send("owner")


@pytest.mark.asyncio
async def test_default_handler_uses_production_service_not_demo_fallback() -> None:
    users: list[str] = []
    service = SimpleNamespace(send=lambda user_id: users.append(user_id))

    handler = resolve_digest_handler(None, service)
    await handler("owner")

    assert users == ["owner"]

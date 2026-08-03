import httpx
import pytest

from insightflow.api.subscriptions import get_subscription_repository
from insightflow.app import create_app
from insightflow.config import Settings


class InMemorySubscriptionRepository:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, object]] = {}

    async def create(self, command):
        row = {"id": "00000000-0000-0000-0000-000000000001", **command.model_dump()}
        self.rows[row["id"]] = row
        return row

    async def get(self, subscription_id: str):
        return self.rows.get(subscription_id)


@pytest.mark.asyncio
async def test_create_and_get_subscription() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
    )
    app = create_app(settings)
    repository = InMemorySubscriptionRepository()
    app.dependency_overrides[get_subscription_repository] = lambda: repository
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/subscriptions",
            json={
                "user_id": "u1",
                "topics": ["agent memory"],
                "negative_keywords": ["marketing"],
                "sources": ["rss", "github", "arxiv"],
                "digest_cron": "0 9 * * *",
                "alert_threshold": 0.75,
            },
        )
        fetched = await client.get(f"/subscriptions/{created.json()['id']}")

    assert created.status_code == 201
    assert fetched.status_code == 200
    assert fetched.json()["topics"] == ["agent memory"]


@pytest.mark.asyncio
async def test_unknown_subscription_returns_404() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
    )
    app = create_app(settings)
    app.dependency_overrides[get_subscription_repository] = lambda: InMemorySubscriptionRepository()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/subscriptions/00000000-0000-0000-0000-000000000099")

    assert response.status_code == 404

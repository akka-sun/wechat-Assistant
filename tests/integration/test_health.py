import httpx
import pytest

from insightflow.app import create_app
from insightflow.config import Settings


@pytest.mark.asyncio
async def test_health_returns_service_identity() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
        weixin_enabled=False,
    )

    transport = httpx.ASGITransport(app=create_app(settings))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok", "service": "insightflow", "weixin": "disabled"
    }

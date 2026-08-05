import asyncio

from fastapi.testclient import TestClient

from insightflow.app import create_app
from insightflow.config import Settings


class FakePoller:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False
        self._done = asyncio.Event()

    async def run(self) -> None:
        self.started = True
        await self._done.wait()

    def stop(self) -> None:
        self.stopped = True
        self._done.set()


def test_enabled_poller_starts_and_stops_with_app() -> None:
    poller = FakePoller()
    settings = Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
        weixin_enabled=True,
    )

    with TestClient(create_app(settings, weixin_poller=poller)) as client:
        assert poller.started is True
        assert client.get("/health").json()["weixin"] == "polling"

    assert poller.stopped is True

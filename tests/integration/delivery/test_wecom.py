import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from insightflow.db.session import create_session_factory
from insightflow.db.tables import DeliveryAttemptRow, EventClusterRow
from insightflow.delivery.service import DeliveryCommand, DeliveryService
from insightflow.delivery.wecom import WeComClient, WeComDeliveryError


class RecordingClient:
    def __init__(self) -> None:
        self.payloads = []

    async def send(self, payload):
        self.payloads.append(payload)


@pytest.mark.asyncio
async def test_duplicate_delivery_sends_once() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        cluster = EventClusterRow(
            topic="agents", title="Agent update", item_ids=[], fingerprint=uuid4().hex,
        )
        session.add(cluster)
        await session.commit()
        client = RecordingClient()
        service = DeliveryService(session, client)
        command = DeliveryCommand(
            user_id=f"delivery-{uuid4()}", event_cluster_id=cluster.id,
            delivery_type="digest",
            payload={"msgtype": "markdown", "markdown": {"content": "update"}},
        )

        first = await service.deliver(command)
        second = await service.deliver(command)

    assert first.status == "sent"
    assert second.status == "duplicate"
    assert len(client.payloads) == 1


@pytest.mark.asyncio
async def test_wecom_client_uses_ten_second_timeout_and_hides_webhook_on_error() -> None:
    webhook = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=private-secret"
    observed_timeout = None

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal observed_timeout
        observed_timeout = request.extensions["timeout"]["read"]
        return httpx.Response(200, json={"errcode": 93000, "errmsg": "rejected"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = WeComClient(http_client, webhook)
        with pytest.raises(WeComDeliveryError) as error:
            await client.send({"msgtype": "markdown", "markdown": {"content": "test"}})

    assert observed_timeout == 10.0
    assert "private-secret" not in str(error.value)


@pytest.mark.asyncio
async def test_stale_pending_delivery_is_reclaimed_and_sent() -> None:
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        cluster = EventClusterRow(
            topic="agents", title="Agent update", item_ids=[], fingerprint=uuid4().hex,
        )
        session.add(cluster)
        await session.flush()
        user_id = f"reclaim-{uuid4()}"
        stale = DeliveryAttemptRow(
            user_id=user_id, event_cluster_id=cluster.id, delivery_type="digest",
            status="pending", attempts=1, last_error=None,
            updated_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        session.add(stale)
        await session.commit()
        client = RecordingClient()
        outcome = await DeliveryService(session, client).deliver(DeliveryCommand(
            user_id=user_id, event_cluster_id=cluster.id, delivery_type="digest",
            payload={"msgtype": "markdown", "markdown": {"content": "retry"}},
        ))
        stored = (
            await session.execute(select(DeliveryAttemptRow).where(
                DeliveryAttemptRow.id == stale.id
            ))
        ).scalar_one()

    assert outcome.status == "sent"
    assert stored.attempts == 2
    assert len(client.payloads) == 1

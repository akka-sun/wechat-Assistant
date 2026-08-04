import hashlib
import hmac
import json
import time
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from insightflow.api.wecom import get_wecom_command_service
from insightflow.app import create_app
from insightflow.config import Settings


class RecordingCommandService:
    def __init__(self) -> None:
        self.calls = []

    async def execute(self, user_id, command):
        self.calls.append((user_id, command))
        return {"status": "accepted"}


CALLBACK_SECRET = "test-callback-secret-with-32-characters"


def signed_request(user_id: str, body: dict) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    message = b"\n".join([timestamp.encode(), user_id.encode(), raw])
    signature = hmac.new(CALLBACK_SECRET.encode(), message, hashlib.sha256).hexdigest()
    return raw, {
        "content-type": "application/json",
        "x-wecom-user-id": user_id,
        "x-wecom-timestamp": timestamp,
        "x-wecom-signature": signature,
    }


@pytest.mark.asyncio
async def test_wecom_callback_uses_authenticated_identity_and_dispatches_command() -> None:
    app = create_app(Settings(
        database_url="postgresql+asyncpg://u:p@db/app", redis_url="redis://redis/0",
        wecom_callback_secret=CALLBACK_SECRET,
    ))
    service = RecordingCommandService()
    app.dependency_overrides[get_wecom_command_service] = lambda: service
    transport = httpx.ASGITransport(app=app)
    digest_id = UUID("00000000-0000-0000-0000-000000000011")

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        raw, headers = signed_request(
            "wecom-user-1", {"user_id": "spoofed", "text": f"深入研究 {digest_id}"}
        )
        response = await client.post("/wecom/callback", content=raw, headers=headers)

    assert response.status_code == 200
    assert service.calls[0][0] == "wecom-user-1"
    assert service.calls[0][1].kind == "deep_dive"


@pytest.mark.asyncio
async def test_wecom_callback_rejects_unknown_command() -> None:
    app = create_app(Settings(
        database_url="postgresql+asyncpg://u:p@db/app", redis_url="redis://redis/0",
        wecom_callback_secret=CALLBACK_SECRET,
    ))
    app.dependency_overrides[get_wecom_command_service] = lambda: RecordingCommandService()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        raw, headers = signed_request("wecom-user-1", {"text": "运行 shell"})
        response = await client.post("/wecom/callback", content=raw, headers=headers)

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_wecom_callback_rejects_invalid_signature() -> None:
    app = create_app(Settings(
        database_url="postgresql+asyncpg://u:p@db/app", redis_url="redis://redis/0",
        wecom_callback_secret=CALLBACK_SECRET,
    ))
    app.dependency_overrides[get_wecom_command_service] = lambda: RecordingCommandService()
    transport = httpx.ASGITransport(app=app)
    raw, headers = signed_request("admin", {"text": "运行 shell"})
    headers["x-wecom-signature"] = "0" * 64

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/wecom/callback", content=raw, headers=headers)

    assert response.status_code == 401


def test_wecom_callback_secret_rejects_empty_or_weak_values() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://u:p@db/app",
            redis_url="redis://redis/0",
            wecom_callback_secret="",
        )

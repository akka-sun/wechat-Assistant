import re
from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, ValidationError

from insightflow.feedback.models import FeedbackKind


class WeComDeliveryError(RuntimeError):
    pass


class InvalidCallbackCommand(ValueError):
    pass


class FeedbackCallbackCommand(BaseModel):
    kind: FeedbackKind
    digest_id: UUID
    topic: str | None = Field(default=None, min_length=1, max_length=256)
    source: str | None = Field(default=None, min_length=1, max_length=256)


class SkillCallbackCommand(BaseModel):
    action: Literal["approve", "reject"]
    candidate_id: UUID


CallbackCommand = FeedbackCallbackCommand | SkillCallbackCommand


class WeComClient:
    def __init__(self, client: httpx.AsyncClient, webhook_url: str) -> None:
        self._client = client
        self._webhook_url = webhook_url

    async def send(self, payload: dict[str, object]) -> None:
        try:
            response = await self._client.post(self._webhook_url, json=payload, timeout=10.0)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise WeComDeliveryError("Enterprise WeChat delivery failed") from None
        if body.get("errcode") != 0:
            raise WeComDeliveryError("Enterprise WeChat rejected the message")


def parse_callback_command(text: str) -> CallbackCommand:
    value = text.strip()
    uuid_pattern = (
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    )
    patterns = [
        (rf"有用\s+({uuid_pattern})\s+(\S{{1,256}})", "useful", "topic"),
        (rf"不相关\s+({uuid_pattern})\s+(\S{{1,256}})", "irrelevant", "topic"),
        (rf"减少来源\s+({uuid_pattern})\s+(\S{{1,256}})", "less_from_source", "source"),
    ]
    try:
        for pattern, kind, target in patterns:
            match = re.fullmatch(pattern, value)
            if match:
                values = {target: match.group(2)}
                return FeedbackCallbackCommand(
                    kind=kind, digest_id=UUID(match.group(1)), **values
                )
        deep_dive = re.fullmatch(rf"深入研究\s+({uuid_pattern})", value)
        if deep_dive:
            return FeedbackCallbackCommand(kind="deep_dive", digest_id=UUID(deep_dive.group(1)))
        skill = re.fullmatch(rf"(批准技能|拒绝技能)\s+({uuid_pattern})", value)
        if skill:
            return SkillCallbackCommand(
                action="approve" if skill.group(1) == "批准技能" else "reject",
                candidate_id=UUID(skill.group(2)),
            )
    except (ValueError, ValidationError) as exc:
        raise InvalidCallbackCommand("invalid callback arguments") from exc
    raise InvalidCallbackCommand("unsupported callback command")

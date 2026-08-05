from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

SENSITIVE_FIELDS = {
    "access_token",
    "api_key",
    "authorization",
    "client_secret",
    "context_token",
    "cookie",
    "password",
    "proxy_authorization",
    "refresh_token",
    "secret",
    "set-cookie",
    "token",
    "webhook",
    "webhook_url",
    "weixin_token",
    "x-api-key",
}
SENSITIVE_FIELD_SUFFIXES = (
    "apikey",
    "authorization",
    "cookie",
    "password",
    "privatekey",
    "publickey",
    "secret",
    "secretkey",
    "token",
    "webhook",
    "webhookurl",
)
SUMMARY_STRING_LIMIT = 200


def is_sensitive_field(key: str) -> bool:
    lowered = key.casefold()
    normalized = "".join(character for character in lowered if character.isalnum())
    return lowered in SENSITIVE_FIELDS or normalized.endswith(SENSITIVE_FIELD_SUFFIXES)


def redact_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if is_sensitive_field(str(key)) else redact_sensitive(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    return value


def summarize_arguments(value: Any) -> Any:
    redacted = redact_sensitive(value)
    if isinstance(redacted, dict):
        return {key: summarize_arguments(item) for key, item in redacted.items()}
    if isinstance(redacted, list):
        return [summarize_arguments(item) for item in redacted]
    if isinstance(redacted, str) and len(redacted) > SUMMARY_STRING_LIMIT:
        return redacted[: SUMMARY_STRING_LIMIT - 3] + "..."
    return redacted


class RuntimeEvent(BaseModel):
    trace_id: str
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    run_id: UUID | None = None
    step: int | None = None


class EventSink(Protocol):
    async def emit(self, event: RuntimeEvent) -> None: ...


class InMemoryEventSink:
    def __init__(self) -> None:
        self.events: list[RuntimeEvent] = []

    async def emit(self, event: RuntimeEvent) -> None:
        self.events.append(event.model_copy(update={"payload": redact_sensitive(event.payload)}))

from collections.abc import Callable
from typing import Any

from insightflow.config import Settings
from insightflow.observability.composite import CompositeEventSink
from insightflow.observability.langfuse_sink import LangfuseEventSink
from insightflow.runtime.events import EventSink


def build_observability_sink(
    primary: EventSink,
    settings: Settings,
    *,
    langfuse_client_factory: Callable[[], Any] | None = None,
) -> EventSink:
    if not settings.langfuse_enabled:
        return primary
    assert settings.langfuse_public_key is not None
    assert settings.langfuse_secret_key is not None
    remote = LangfuseEventSink(
        enabled=True,
        include_content=settings.langfuse_include_content,
        client_factory=langfuse_client_factory,
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )
    return CompositeEventSink(primary, [remote])

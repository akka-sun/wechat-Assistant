import asyncio
from collections.abc import Callable
from importlib import import_module
from typing import Any

from insightflow.runtime.events import RuntimeEvent, redact_sensitive

TERMINAL_EVENT_TYPES = {"run_completed", "run_failed"}


class LangfuseEventSink:
    """Best-effort Langfuse adapter with opt-in, credential-safe content export."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        include_content: bool = False,
        client_factory: Callable[[], Any] | None = None,
        public_key: str | None = None,
        secret_key: str | None = None,
        base_url: str = "https://cloud.langfuse.com",
        environment: str = "development",
    ) -> None:
        self.enabled = enabled
        self._include_content = include_content
        self._client_factory = client_factory
        self._public_key = public_key
        self._secret_key = secret_key
        self._base_url = base_url
        self._environment = environment
        self._runs: dict[str, Any] = {}
        self._client: Any | None = None

    def _create_client(self) -> Any:
        langfuse = import_module("langfuse")
        return langfuse.Langfuse(
            public_key=self._public_key,
            secret_key=self._secret_key,
            base_url=self._base_url,
            environment=self._environment,
        )

    async def emit(self, event: RuntimeEvent) -> None:
        if self.enabled and self._client is None:
            self._client = (
                self._client_factory() if self._client_factory else self._create_client()
            )
        if self._client is None:
            return

        root = self._runs.get(event.trace_id)
        if root is None:
            root = self._client.start_observation(
                as_type="span",
                name="research_run",
                input=self._event_input(event),
            )
            self._runs[event.trace_id] = root

        if event.event_type != "run_started":
            observation = root.start_observation(
                as_type="span",
                name=event.event_type,
                input=self._event_input(event),
            )
            observation.end()

        if event.event_type in TERMINAL_EVENT_TYPES:
            root.end()
            self._runs.pop(event.trace_id, None)
            await asyncio.to_thread(self._client.flush)

    def _event_input(self, event: RuntimeEvent) -> dict[str, Any]:
        value = {
            "trace_id": event.trace_id,
            "event_type": event.event_type,
            "step": event.step,
            # Third-party traces receive structure, never user/tool payload values.
            "payload_keys": sorted(str(key)[:64] for key in event.payload),
        }
        if event.run_id:
            value["run_id"] = str(event.run_id)
        if self._include_content:
            value.pop("payload_keys")
            value["payload"] = redact_sensitive(event.payload)
        return value

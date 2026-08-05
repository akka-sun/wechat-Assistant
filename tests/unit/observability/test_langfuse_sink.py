from typing import Any

import pytest

from insightflow.observability.langfuse_sink import LangfuseEventSink
from insightflow.runtime.events import RuntimeEvent


class FakeObservation:
    def __init__(self, **attributes: Any) -> None:
        self.attributes = attributes
        self.children: list[FakeObservation] = []
        self.ended = False

    def start_observation(self, **attributes: Any) -> "FakeObservation":
        child = FakeObservation(**attributes)
        self.children.append(child)
        return child

    def end(self) -> None:
        self.ended = True


class FakeLangfuseClient:
    def __init__(self) -> None:
        self.roots: list[FakeObservation] = []
        self.flush_count = 0

    def start_observation(self, **attributes: Any) -> FakeObservation:
        root = FakeObservation(**attributes)
        self.roots.append(root)
        return root

    def flush(self) -> None:
        self.flush_count += 1


def test_disabled_sink_does_not_load_or_construct_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_import(name: str) -> Any:
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr("insightflow.observability.langfuse_sink.import_module", fail_import)

    sink = LangfuseEventSink(enabled=False)

    assert sink.enabled is False


@pytest.mark.asyncio
async def test_enabled_sink_exports_redacted_summary_to_one_run_trace() -> None:
    client = FakeLangfuseClient()
    sink = LangfuseEventSink(enabled=True, client_factory=lambda: client)
    secret = "top-secret"
    long_query = "q" * 250

    await sink.emit(
        RuntimeEvent(
            trace_id="run-42",
            event_type="run_started",
            payload={"objective": long_query, "api_key": secret},
        )
    )
    await sink.emit(
        RuntimeEvent(
            trace_id="run-42",
            event_type="tool_completed",
            step=2,
            payload={"tool": "search_items", "authorization": secret},
        )
    )
    await sink.emit(RuntimeEvent(trace_id="run-42", event_type="run_completed", step=2))

    assert len(client.roots) == 1
    root = client.roots[0]
    assert root.attributes["name"] == "research_run"
    assert root.attributes["input"] == {
        "trace_id": "run-42",
        "event_type": "run_started",
        "step": None,
        "payload_keys": ["api_key", "objective"],
    }
    assert len(root.children) == 2
    assert root.children[0].attributes["name"] == "tool_completed"
    assert root.children[0].attributes["input"]["payload_keys"] == [
        "authorization",
        "tool",
    ]
    assert all(child.ended for child in root.children)
    assert root.ended is True
    assert client.flush_count == 1


@pytest.mark.asyncio
async def test_full_content_sink_exports_payload_and_recursively_redacts_credentials() -> None:
    client = FakeLangfuseClient()
    sink = LangfuseEventSink(
        enabled=True,
        include_content=True,
        client_factory=lambda: client,
    )
    payload = {
        "messages": [{"role": "user", "content": "完整问题"}],
        "memory": {"content": "偏好 Python", "context_token": "wx-token"},
        "tool_result": {
            "items": [{"title": "完整结果"}],
            "authorization": "Bearer secret",
            "nested": {
                "cookie": "session=secret",
                "password": "secret",
                "apiKey": "secret",
                "github_token": "secret",
            },
        },
    }

    await sink.emit(
        RuntimeEvent(trace_id="full-1", event_type="run_started", payload=payload)
    )

    exported = client.roots[0].attributes["input"]
    assert exported["payload"]["messages"][0]["content"] == "完整问题"
    assert exported["payload"]["memory"]["content"] == "偏好 Python"
    assert exported["payload"]["memory"]["context_token"] == "[REDACTED]"
    assert exported["payload"]["tool_result"]["items"][0]["title"] == "完整结果"
    assert exported["payload"]["tool_result"]["authorization"] == "[REDACTED]"
    assert exported["payload"]["tool_result"]["nested"] == {
        "cookie": "[REDACTED]",
        "password": "[REDACTED]",
        "apiKey": "[REDACTED]",
        "github_token": "[REDACTED]",
    }


@pytest.mark.asyncio
async def test_default_client_receives_explicit_production_configuration(monkeypatch) -> None:
    captured = {}
    client = FakeLangfuseClient()

    class FakeModule:
        @staticmethod
        def Langfuse(**kwargs):
            captured.update(kwargs)
            return client

    monkeypatch.setattr(
        "insightflow.observability.langfuse_sink.import_module",
        lambda _name: FakeModule,
    )
    sink = LangfuseEventSink(
        enabled=True,
        public_key="pk-test",
        secret_key="sk-test",
        base_url="https://cloud.langfuse.com",
        environment="development",
    )

    await sink.emit(RuntimeEvent(trace_id="trace-config", event_type="run_started"))

    assert captured == {
        "public_key": "pk-test",
        "secret_key": "sk-test",
        "base_url": "https://cloud.langfuse.com",
        "environment": "development",
    }

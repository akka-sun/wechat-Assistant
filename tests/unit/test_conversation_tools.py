from types import SimpleNamespace
from unittest.mock import AsyncMock

from insightflow.composition import build_conversation_tool_registry


def test_weixin_conversation_registers_live_and_local_search() -> None:
    dependencies = SimpleNamespace(github_search=AsyncMock())
    registry = build_conversation_tool_registry(dependencies, trace_id="trace-1")

    assert {definition.name for definition in registry.definitions()} >= {
        "search_items",
        "search_web",
        "search_github_repositories",
    }

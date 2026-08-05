from insightflow.composition import build_conversation_tool_registry


def test_weixin_conversation_registers_live_and_local_search() -> None:
    registry = build_conversation_tool_registry(object(), trace_id="trace-1")

    assert {definition.name for definition in registry.definitions()} >= {
        "search_items",
        "search_web",
    }

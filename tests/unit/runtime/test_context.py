import json

from insightflow.domain.models import AgentRequest
from insightflow.runtime.context import ContextManager
from insightflow.runtime.context_types import ContextBudgetPolicy
from insightflow.runtime.messages import Message, Role, ToolCall


def test_build_places_memory_and_skill_index_behind_system_boundary() -> None:
    request = AgentRequest(run_id="run-1", user_id="user-1", objective="Research agent memory")

    messages = ContextManager().build(
        request,
        memories=[{"type": "preference", "content": "Prefer primary sources"}],
        skill_index=[{"name": "compare_releases", "description": "Compare changelogs"}],
    )

    assert [message.role for message in messages] == [Role.SYSTEM, Role.USER]
    assert "Prefer primary sources" in (messages[0].content or "")
    assert "compare_releases" in (messages[0].content or "")
    assert messages[1].content == "Research agent memory"


def test_build_places_chat_history_before_current_objective() -> None:
    request = AgentRequest(run_id="run-2", user_id="user-1", objective="compare them")
    history = [
        Message(role=Role.USER, content="find two projects"),
        Message(role=Role.ASSISTANT, content="Project A and Project B"),
    ]

    messages = ContextManager().build(request, [], [], history=history)

    assert [message.role for message in messages] == [
        Role.SYSTEM,
        Role.USER,
        Role.ASSISTANT,
        Role.USER,
    ]
    assert messages[-1].content == "compare them"


def test_legacy_compact_preserves_evidence_and_recent_messages_without_secrets() -> None:
    messages = [
        Message(role=Role.SYSTEM, content="Follow evidence and cite sources."),
        Message(role=Role.USER, content="Research agent memory"),
        Message(
            role=Role.TOOL,
            name="search_web",
            content=(
                '{"id":"ev-1","url":"https://example.com/paper",'
                '"published_at":"2026-08-03T10:00:00Z",'
                '"authorization":"Bearer secret","headers":{"cookie":"private"}}'
            ),
        ),
        Message(role=Role.ASSISTANT, content="I will inspect another source."),
        Message(role=Role.TOOL, name="search_web", content="older result " + "x" * 500),
        Message(role=Role.ASSISTANT, content="Comparing evidence."),
        Message(role=Role.TOOL, name="search_items", content="recent result"),
        Message(role=Role.ASSISTANT, content="Preparing answer."),
    ]

    compacted = ContextManager().compact_legacy(messages, budget=900)
    serialized = "\n".join(message.content or "" for message in compacted)

    assert compacted[0] == messages[0]
    assert compacted[1] == messages[1]
    assert compacted[-4:] == messages[-4:]
    assert "ev-1" in serialized
    assert "https://example.com/paper" in serialized
    assert "2026-08-03T10:00:00Z" in serialized
    assert "secret" not in serialized
    assert "private" not in serialized


def test_policy_uses_progressive_token_thresholds() -> None:
    policy = ContextBudgetPolicy(
        model_context_window=100_000,
        output_reserve_tokens=10_000,
    )

    assert policy.strategy(40_000) == "none"
    assert policy.strategy(55_000) == "budget"
    assert policy.strategy(70_000) == "snip"
    assert policy.strategy(80_000) == "semantic"


def _tool_turn(call_id: str, evidence_id: str, body: str) -> list[Message]:
    return [
        Message(
            role=Role.ASSISTANT,
            tool_calls=[ToolCall(id=call_id, name="search_web", arguments={"query": "memory"})],
        ),
        Message(
            role=Role.TOOL,
            name="search_web",
            tool_call_id=call_id,
            content=json.dumps(
                {
                    "evidence_id": evidence_id,
                    "url": f"https://example.com/{evidence_id}",
                    "published_at": "2026-08-03T10:00:00Z",
                    "body": body,
                }
            ),
        ),
    ]


def test_deterministic_compaction_never_splits_tool_call_and_result() -> None:
    messages = [
        Message(role=Role.SYSTEM, content="system"),
        Message(role=Role.USER, content="objective"),
        *_tool_turn("call-1", "ev-1", "old" * 10_000),
        *_tool_turn("call-2", "ev-2", "new"),
    ]

    result = ContextManager().compact_deterministic(messages, last_input_tokens=100_000)
    call_ids = {
        call.id for message in result.messages for call in message.tool_calls
    }
    result_ids = {
        message.tool_call_id for message in result.messages if message.role == Role.TOOL
    }

    assert call_ids == result_ids


def test_snip_preserves_evidence_references_for_duplicate_results() -> None:
    messages = [
        Message(role=Role.SYSTEM, content="system"),
        Message(role=Role.USER, content="objective"),
        *_tool_turn("call-1", "ev-1", "first body"),
        *_tool_turn("call-2", "ev-1", "newer body"),
        *_tool_turn("call-3", "ev-2", "recent body"),
    ]

    result = ContextManager().compact_deterministic(messages, last_input_tokens=90_000)
    serialized = "\n".join(message.content or "" for message in result.messages)

    assert '"status": "snipped"' in serialized
    assert "ev-1" in serialized
    assert "https://example.com/ev-1" in serialized


def test_deterministic_compaction_drops_incomplete_tool_turn() -> None:
    messages = [
        Message(role=Role.SYSTEM, content="system"),
        Message(role=Role.USER, content="objective"),
        Message(
            role=Role.ASSISTANT,
            tool_calls=[
                ToolCall(id="call-1", name="search_web", arguments={}),
                ToolCall(id="call-2", name="search_web", arguments={}),
            ],
        ),
        Message(
            role=Role.TOOL,
            name="search_web",
            tool_call_id="call-1",
            content='{"evidence_id":"ev-1"}',
        ),
        Message(role=Role.ASSISTANT, content="recent one"),
        Message(role=Role.ASSISTANT, content="recent two"),
    ]

    result = ContextManager().compact_deterministic(messages, last_input_tokens=100_000)
    serialized = "\n".join(message.model_dump_json() for message in result.messages)

    assert "call-1" not in serialized
    assert "call-2" not in serialized

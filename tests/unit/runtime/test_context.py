from insightflow.domain.models import AgentRequest
from insightflow.runtime.context import ContextManager
from insightflow.runtime.messages import Message, Role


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


def test_compact_preserves_evidence_and_recent_messages_without_secrets() -> None:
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

    compacted = ContextManager().compact(messages, budget=900)
    serialized = "\n".join(message.content or "" for message in compacted)

    assert compacted[0] == messages[0]
    assert compacted[1] == messages[1]
    assert compacted[-4:] == messages[-4:]
    assert "ev-1" in serialized
    assert "https://example.com/paper" in serialized
    assert "2026-08-03T10:00:00Z" in serialized
    assert "secret" not in serialized
    assert "private" not in serialized


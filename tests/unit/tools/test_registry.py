from datetime import UTC, datetime
from typing import Any

import pytest

from insightflow.tools.models import EvidenceRecord, SkillRecord
from insightflow.tools.registry import build_research_tool_registry


class FakeDependencies:
    def __init__(self) -> None:
        self.saved_memories: list[dict[str, Any]] = []
        self.skill_status = "active"

    async def search_items(
        self, query: str, topic: str | None, limit: int
    ) -> list[EvidenceRecord]:
        return [
            EvidenceRecord(
                id="ev-local",
                url="https://example.com/local",
                excerpt=query,
                published_at=datetime(2026, 8, 4, tzinfo=UTC),
                source_kind="rss",
            )
        ][:limit]

    async def search_web(self, query: str, limit: int) -> list[EvidenceRecord]:
        return [
            EvidenceRecord(
                id="ev-web",
                url="https://vendor.example/research",
                excerpt=query,
                published_at=datetime(2026, 8, 4, tzinfo=UTC),
                source_kind="official",
            )
        ][:limit]

    async def recall_memory(self, user_id: str, query: str, limit: int) -> list[dict[str, Any]]:
        return [{"id": "memory-1", "user_id": user_id, "content": query}][:limit]

    async def save_candidate_memory(
        self,
        user_id: str,
        content: str,
        evidence_ids: list[str],
        status: str,
    ) -> dict[str, Any]:
        value = {
            "id": "memory-candidate",
            "user_id": user_id,
            "content": content,
            "evidence_ids": evidence_ids,
            "status": status,
        }
        self.saved_memories.append(value)
        return value

    async def list_skills(self) -> list[SkillRecord]:
        return [
            SkillRecord(
                name="compare_releases",
                description="Compare release notes",
                status="active",
                version=1,
                triggers=["release comparison"],
            )
        ]

    async def load_skill(self, name: str) -> SkillRecord:
        return SkillRecord(
            name=name,
            description="Compare release notes",
            status=self.skill_status,
            version=1,
            document="# Compare releases",
        )


def test_research_registry_exposes_exactly_six_tools() -> None:
    registry = build_research_tool_registry(FakeDependencies())

    assert set(registry.names()) == {
        "search_items",
        "search_web",
        "recall_memory",
        "save_candidate_memory",
        "list_skills",
        "load_skill",
    }


@pytest.mark.asyncio
async def test_save_memory_tool_can_only_create_candidate() -> None:
    dependencies = FakeDependencies()
    registry = build_research_tool_registry(dependencies)

    result = await registry.execute(
        "save_candidate_memory",
        {
            "user_id": "user-1",
            "content": "Prefers primary sources",
            "evidence_ids": ["ev-1"],
        },
    )

    assert result.ok is True
    assert result.output["status"] == "candidate"
    assert dependencies.saved_memories[0]["status"] == "candidate"


@pytest.mark.asyncio
async def test_load_skill_rejects_non_active_skill() -> None:
    dependencies = FakeDependencies()
    dependencies.skill_status = "candidate"
    registry = build_research_tool_registry(dependencies)

    result = await registry.execute("load_skill", {"name": "compare_releases"})

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "tool_execution_failed"


@pytest.mark.asyncio
async def test_skill_index_exposes_only_progressive_metadata() -> None:
    registry = build_research_tool_registry(FakeDependencies())

    result = await registry.execute("list_skills", {})

    assert result.ok is True
    assert result.output == [{
        "name": "compare_releases",
        "description": "Compare release notes",
        "triggers": ["release comparison"],
        "version": 1,
    }]

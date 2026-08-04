from typing import Any, Protocol

from pydantic import BaseModel, Field

from insightflow.runtime.tools import ToolSpec


class RecallMemoryInput(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)


class SaveCandidateMemoryInput(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=2_000)
    evidence_ids: list[str] = Field(min_length=1)


class MemoryToolPort(Protocol):
    async def recall_memory(
        self,
        user_id: str,
        query: str,
        limit: int,
    ) -> list[dict[str, Any]]: ...

    async def save_candidate_memory(
        self,
        user_id: str,
        content: str,
        evidence_ids: list[str],
        status: str,
    ) -> dict[str, Any]: ...


def build_memory_tools(port: MemoryToolPort) -> list[ToolSpec]:
    async def recall(arguments: RecallMemoryInput) -> list[dict[str, Any]]:
        return await port.recall_memory(arguments.user_id, arguments.query, arguments.limit)

    async def save(arguments: SaveCandidateMemoryInput) -> dict[str, Any]:
        return await port.save_candidate_memory(
            arguments.user_id,
            arguments.content,
            arguments.evidence_ids,
            "candidate",
        )

    return [
        ToolSpec(
            name="recall_memory",
            description="Recall active, user-scoped memories relevant to the research objective.",
            input_model=RecallMemoryInput,
            handler=recall,
        ),
        ToolSpec(
            name="save_candidate_memory",
            description="Save an evidence-backed candidate memory for later curation.",
            input_model=SaveCandidateMemoryInput,
            handler=save,
        ),
    ]

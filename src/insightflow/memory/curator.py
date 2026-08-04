import re
from uuid import UUID

from insightflow.memory.models import Memory
from insightflow.memory.repository import MemoryRepository


class MemoryEvidenceRequired(ValueError):
    pass


class MemoryNotActivatable(ValueError):
    pass


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).casefold()


class MemoryCurator:
    def __init__(self, repository: MemoryRepository) -> None:
        self._repository = repository

    async def propose(
        self, user_id: str, text: str, evidence_ids: list[str], source: str,
        memory_type: str = "semantic", conflict_key: str | None = None,
    ) -> Memory:
        if not evidence_ids:
            raise MemoryEvidenceRequired("candidate memory requires at least one evidence id")
        normalized = _normalize(text)
        duplicate = await self._repository.find_normalized(user_id, normalized)
        if duplicate is not None:
            return await self._repository.merge_evidence(duplicate.id, evidence_ids)
        conflicts = (
            await self._repository.find_active_conflicts(user_id, conflict_key)
            if conflict_key else []
        )
        content = {
            "text": text.strip(), "normalized": normalized, "source": source,
            "usage_count": 0, "conflict_key": conflict_key,
            "conflict_memory_ids": [str(item.id) for item in conflicts],
        }
        confidence = 0.9 if source == "explicit_user" else 0.5
        return await self._repository.create_candidate(
            user_id, content, evidence_ids, confidence, memory_type
        )

    async def activate(self, candidate_id: UUID, user_confirmed: bool = False) -> Memory:
        memory = await self._repository.get(candidate_id)
        if memory is None:
            raise KeyError(candidate_id)
        if memory.status != "candidate":
            raise MemoryNotActivatable("only candidate memories may be activated")
        if memory.confidence < 0.75 and not user_confirmed:
            raise MemoryNotActivatable("activation requires confidence >= 0.75 or user confirmation")
        return await self._repository.activate(candidate_id)

    async def recall_memory(self, user_id: str, query: str, limit: int) -> list[dict]:
        """Implement the Task 7 tool port while keeping candidate isolation in the repository."""
        return await self._repository.recall_memory(user_id, query, limit)

    async def save_candidate_memory(
        self,
        user_id: str,
        content: str,
        evidence_ids: list[str],
        status: str,
    ) -> dict:
        if status != "candidate":
            raise ValueError("the Agent may only write candidate memories")
        memory = await self.propose(
            user_id=user_id,
            text=content,
            evidence_ids=evidence_ids,
            source="inference",
        )
        return memory.model_dump(mode="json")

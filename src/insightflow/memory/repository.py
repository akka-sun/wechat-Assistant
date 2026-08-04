from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import MemoryRow, MemoryVersionRow
from insightflow.memory.models import Memory
from insightflow.memory.ranking import rank_memories


class MemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_model(row: MemoryRow, version: MemoryVersionRow) -> Memory:
        return Memory(
            id=row.id, user_id=row.user_id, memory_type=row.memory_type,
            status=row.status, content=dict(version.content), confidence=row.confidence,
            evidence_ids=list(version.evidence_ids), updated_at=row.updated_at,
        )

    async def create_candidate(
        self, user_id: str, content: dict, evidence_ids: list[str], confidence: float,
        memory_type: str = "semantic",
    ) -> Memory:
        row = MemoryRow(
            user_id=user_id, memory_type=memory_type, status="candidate",
            current_version=1, confidence=confidence,
        )
        self._session.add(row)
        await self._session.flush()
        version = MemoryVersionRow(
            memory_id=row.id, version=1, content=content,
            evidence_ids=sorted(set(evidence_ids)),
        )
        self._session.add(version)
        await self._session.commit()
        return self._to_model(row, version)

    async def get(self, memory_id: UUID) -> Memory | None:
        result = await self._session.execute(
            select(MemoryRow, MemoryVersionRow)
            .join(MemoryVersionRow, MemoryVersionRow.memory_id == MemoryRow.id)
            .where(
                MemoryRow.id == memory_id,
                MemoryVersionRow.version == MemoryRow.current_version,
            )
        )
        pair = result.one_or_none()
        return None if pair is None else self._to_model(pair[0], pair[1])

    async def find_normalized(self, user_id: str, normalized: str) -> Memory | None:
        result = await self._session.execute(
            select(MemoryRow, MemoryVersionRow)
            .join(MemoryVersionRow, MemoryVersionRow.memory_id == MemoryRow.id)
            .where(
                MemoryRow.user_id == user_id,
                MemoryVersionRow.version == MemoryRow.current_version,
                MemoryVersionRow.content["normalized"].astext == normalized,
            )
            .limit(1)
        )
        pair = result.one_or_none()
        return None if pair is None else self._to_model(pair[0], pair[1])

    async def merge_evidence(self, memory_id: UUID, evidence_ids: list[str]) -> Memory:
        row = await self._session.get(MemoryRow, memory_id)
        if row is None:
            raise KeyError(memory_id)
        current = (
            await self._session.execute(
                select(MemoryVersionRow).where(
                    MemoryVersionRow.memory_id == memory_id,
                    MemoryVersionRow.version == row.current_version,
                )
            )
        ).scalar_one()
        merged_ids = sorted(set(current.evidence_ids) | set(evidence_ids))
        if merged_ids != list(current.evidence_ids):
            next_version = row.current_version + 1
            self._session.add(MemoryVersionRow(
                memory_id=memory_id,
                version=next_version,
                content=dict(current.content),
                evidence_ids=merged_ids,
            ))
            row.current_version = next_version
            await self._session.commit()
        memory = await self.get(memory_id)
        assert memory is not None
        return memory

    async def find_active_conflicts(self, user_id: str, conflict_key: str) -> list[Memory]:
        result = await self._session.execute(
            select(MemoryRow, MemoryVersionRow)
            .join(MemoryVersionRow, MemoryVersionRow.memory_id == MemoryRow.id)
            .where(
                MemoryRow.user_id == user_id, MemoryRow.status == "active",
                MemoryVersionRow.version == MemoryRow.current_version,
                MemoryVersionRow.content["conflict_key"].astext == conflict_key,
            )
        )
        return [self._to_model(row, version) for row, version in result.all()]

    async def activate(self, memory_id: UUID) -> Memory:
        row = await self._session.get(MemoryRow, memory_id)
        if row is None:
            raise KeyError(memory_id)
        row.status = "active"
        await self._session.commit()
        memory = await self.get(memory_id)
        assert memory is not None
        return memory

    async def search(self, user_id: str, query: str, limit: int) -> list[Memory]:
        result = await self._session.execute(
            select(MemoryRow, MemoryVersionRow)
            .join(MemoryVersionRow, MemoryVersionRow.memory_id == MemoryRow.id)
            .where(
                MemoryRow.user_id == user_id, MemoryRow.status == "active",
                MemoryVersionRow.version == MemoryRow.current_version,
            )
        )
        memories = [self._to_model(row, version) for row, version in result.all()]
        return [item.memory for item in rank_memories(memories, query)[:limit]]

    async def recall_memory(self, user_id: str, query: str, limit: int) -> list[dict]:
        return [memory.model_dump(mode="json") for memory in await self.search(user_id, query, limit)]

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import ContextArtifactRow
from insightflow.runtime.context_safety import sanitize_serialized_content


class ContextArtifactRef(BaseModel):
    id: UUID
    size_bytes: int
    content_hash: str
    evidence_ids: list[str]


class ContextArtifactRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def persist(
        self,
        trace_id: str,
        tool_name: str,
        content: str,
        evidence_ids: list[str],
    ) -> ContextArtifactRef:
        sanitized = sanitize_serialized_content(content)
        content_hash = hashlib.sha256(sanitized.encode("utf-8")).hexdigest()
        statement = (
            insert(ContextArtifactRow)
            .values(
                trace_id=trace_id,
                tool_name=tool_name,
                content=sanitized,
                content_hash=content_hash,
                size_bytes=len(sanitized.encode("utf-8")),
                evidence_ids=sorted(set(evidence_ids)),
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
            .on_conflict_do_nothing(index_elements=[ContextArtifactRow.content_hash])
            .returning(ContextArtifactRow.id)
        )
        artifact_id = (await self._session.execute(statement)).scalar_one_or_none()
        if artifact_id is None:
            artifact_id = (
                await self._session.execute(
                    select(ContextArtifactRow.id).where(
                        ContextArtifactRow.content_hash == content_hash
                    )
                )
            ).scalar_one()
        await self._session.commit()
        row = await self.get(artifact_id)
        assert row is not None
        return ContextArtifactRef(
            id=row.id,
            size_bytes=row.size_bytes,
            content_hash=row.content_hash,
            evidence_ids=list(row.evidence_ids),
        )

    async def get(self, artifact_id: UUID) -> ContextArtifactRow | None:
        return await self._session.get(ContextArtifactRow, artifact_id)

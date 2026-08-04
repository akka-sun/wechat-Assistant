import re

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import EpisodeRow
from insightflow.memory.models import Episode, EpisodeInput, MemoryContext
from insightflow.memory.repository import MemoryRepository

SAFE_TRAJECTORY_FIELDS = {"tool_names", "evidence_ids", "decisions", "outcome"}
FORBIDDEN_EPISODE_FIELDS = {
    "raw_tool_payload", "tool_payload", "payload", "body", "content", "output",
    "authorization", "api_key", "headers", "raw_headers", "cookie", "set-cookie",
}


def _strip_raw_payloads(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: _strip_raw_payloads(item)
            for key, item in value.items()
            if key.casefold() not in FORBIDDEN_EPISODE_FIELDS
        }
    if isinstance(value, list):
        return [_strip_raw_payloads(item) for item in value]
    return value


class EpisodeRecorder:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_model(row: EpisodeRow) -> Episode:
        return Episode.model_validate(row, from_attributes=True)

    async def record(self, run: EpisodeInput) -> Episode:
        safe_trajectory = {
            key: _strip_raw_payloads(value)
            for key, value in run.trajectory.items()
            if key in SAFE_TRAJECTORY_FIELDS
        }
        row = EpisodeRow(
            run_id=run.run_id, user_id=run.user_id, summary=run.summary,
            trajectory=safe_trajectory,
            feedback_summary=_strip_raw_payloads(run.feedback_summary),
        )
        self._session.add(row)
        await self._session.commit()
        return self._to_model(row)

    async def related(self, user_id: str, query: str, limit: int) -> list[Episode]:
        tokens = [token for token in re.findall(r"[\w\u4e00-\u9fff]+", query) if token]
        statement = select(EpisodeRow).where(EpisodeRow.user_id == user_id)
        if tokens:
            statement = statement.where(
                or_(*(EpisodeRow.summary.ilike(f"%{token}%") for token in tokens))
            )
        result = await self._session.execute(
            statement.order_by(EpisodeRow.created_at.desc()).limit(limit)
        )
        return [self._to_model(row) for row in result.scalars()]


class MemoryContextBuilder:
    def __init__(self, memories: MemoryRepository, episodes: EpisodeRecorder) -> None:
        self._memories = memories
        self._episodes = episodes

    async def build(self, user_id: str, query: str, limit: int = 5) -> MemoryContext:
        memories = await self._memories.search(user_id, query, limit)
        episodes = await self._episodes.related(user_id, query, limit)
        return MemoryContext(memories=memories, episodes=episodes)

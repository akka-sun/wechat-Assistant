from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class Memory(BaseModel):
    id: UUID
    user_id: str
    memory_type: str
    status: str
    content: dict
    confidence: float
    evidence_ids: list[str]
    updated_at: datetime


class RankedMemory(BaseModel):
    memory: Memory
    score: float


class EpisodeInput(BaseModel):
    run_id: UUID
    user_id: str
    summary: str
    trajectory: dict = Field(default_factory=dict)
    feedback_summary: dict = Field(default_factory=dict)


class Episode(BaseModel):
    id: UUID
    run_id: UUID
    user_id: str
    summary: str
    trajectory: dict
    feedback_summary: dict
    created_at: datetime


class MemoryContext(BaseModel):
    memories: list[Memory]
    episodes: list[Episode]

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


class EvidenceRecord(BaseModel):
    id: str = Field(min_length=1)
    url: HttpUrl
    excerpt: str = Field(min_length=1, max_length=2_000)
    published_at: datetime
    source_kind: str = Field(min_length=1, max_length=32)


class SkillRecord(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1)
    status: Literal["candidate", "active", "archived"]
    version: int = Field(ge=1)
    triggers: list[str] = Field(default_factory=list)
    document: str | None = None

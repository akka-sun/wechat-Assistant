from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, model_validator


class ItemKind(StrEnum):
    RSS = "rss"
    GITHUB_RELEASE = "github_release"
    GITHUB_ISSUE = "github_issue"
    ARXIV = "arxiv"


class MemoryStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    CORRECTED = "corrected"
    ARCHIVED = "archived"


class SkillStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    ARCHIVED = "archived"


class FeedbackKind(StrEnum):
    USEFUL = "useful"
    IRRELEVANT = "irrelevant"
    LESS_FROM_SOURCE = "less_from_source"
    DEEP_DIVE = "deep_dive"
    APPROVE_SKILL = "approve_skill"
    REJECT_SKILL = "reject_skill"


class Evidence(BaseModel):
    id: str
    url: HttpUrl
    excerpt: str = Field(min_length=1, max_length=2000)
    published_at: datetime


class Claim(BaseModel):
    text: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    verified: bool = False
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_evidence_for_verified_claim(self) -> "Claim":
        if self.verified and not self.evidence_ids:
            raise ValueError("verified claims require evidence_ids")
        return self


class AgentRequest(BaseModel):
    run_id: str
    user_id: str
    objective: str = Field(min_length=1)


class AgentResult(BaseModel):
    title: str
    summary: str
    claims: list[Claim]
    output_type: Literal["digest", "alert"]


class SubscriptionCreate(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    topics: list[str] = Field(min_length=1)
    negative_keywords: list[str] = Field(default_factory=list)
    sources: list[Literal["rss", "github", "arxiv"]] = Field(min_length=1)
    digest_cron: str = Field(min_length=1, max_length=64)
    alert_threshold: float = Field(default=0.75, ge=0, le=1)


class SubscriptionRead(SubscriptionCreate):
    id: UUID


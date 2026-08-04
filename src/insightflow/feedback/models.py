from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

FeedbackKind = Literal["useful", "irrelevant", "less_from_source", "deep_dive"]


class FeedbackCommand(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    digest_id: UUID | None = None
    kind: FeedbackKind
    topic: str | None = Field(default=None, min_length=1, max_length=256)
    source: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def require_kind_target(self) -> "FeedbackCommand":
        if self.kind in {"useful", "irrelevant"} and not self.topic:
            raise ValueError("topic feedback requires topic")
        if self.kind == "less_from_source" and not self.source:
            raise ValueError("source feedback requires source")
        if self.kind == "deep_dive" and self.digest_id is None:
            raise ValueError("deep_dive requires digest_id")
        return self


class FeedbackRequest(BaseModel):
    digest_id: UUID | None = None
    kind: FeedbackKind
    topic: str | None = Field(default=None, min_length=1, max_length=256)
    source: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def require_kind_target(self) -> "FeedbackRequest":
        FeedbackCommand(user_id="validation", **self.model_dump())
        return self

    def to_command(self, user_id: str) -> FeedbackCommand:
        return FeedbackCommand(user_id=user_id, **self.model_dump())


class FeedbackSignal(BaseModel):
    id: UUID
    kind: FeedbackKind
    topic: str | None = None
    source: str | None = None


class PreferenceProfile(BaseModel):
    user_id: str
    version: int = Field(ge=0)
    topics: dict[str, float] = Field(default_factory=dict)
    sources: dict[str, float] = Field(default_factory=dict)


class ProfileCandidate(BaseModel):
    user_id: str
    base_version: int = Field(ge=0)
    topics: dict[str, float]
    sources: dict[str, float]
    evidence_ids: list[str]
    status: Literal["candidate"] = "candidate"


class FeedbackOutcome(BaseModel):
    feedback_id: UUID
    candidate_version: int | None = None
    followup_run_id: UUID | None = None

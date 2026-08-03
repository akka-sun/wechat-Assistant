from typing import Any, Protocol

from pydantic import BaseModel, Field

from insightflow.runtime.messages import Usage


class SummaryRequest(BaseModel):
    objective: str
    transcript: list[dict[str, Any]]
    evidence_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)


class ContextSummary(BaseModel):
    objective: str = Field(min_length=1)
    completed_steps: list[str] = Field(default_factory=list)
    key_decisions: list[str] = Field(default_factory=list)
    failed_attempts: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    active_constraints: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class SummaryResponse(BaseModel):
    summary: ContextSummary
    usage: Usage = Field(default_factory=Usage)


class SummaryModelPort(Protocol):
    async def summarize(
        self,
        request: SummaryRequest,
        timeout_seconds: float,
    ) -> SummaryResponse: ...


class SummaryCache(Protocol):
    def get(self, fingerprint: str) -> SummaryResponse | None: ...

    def put(self, fingerprint: str, response: SummaryResponse) -> None: ...


class InMemorySummaryCache:
    def __init__(self) -> None:
        self._entries: dict[str, SummaryResponse] = {}

    def get(self, fingerprint: str) -> SummaryResponse | None:
        return self._entries.get(fingerprint)

    def put(self, fingerprint: str, response: SummaryResponse) -> None:
        self._entries[fingerprint] = response.model_copy(deep=True)

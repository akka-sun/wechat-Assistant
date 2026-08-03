from typing import Any, Protocol

from pydantic import BaseModel, Field

from insightflow.runtime.messages import Message, Role, Usage
from insightflow.runtime.model import ModelPort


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


class ModelSummaryAdapter:
    def __init__(self, model: ModelPort) -> None:
        self._model = model

    async def summarize(
        self,
        request: SummaryRequest,
        timeout_seconds: float,
    ) -> SummaryResponse:
        response = await self._model.complete(
            [
                Message(
                    role=Role.SYSTEM,
                    content=(
                        "Summarize the sanitized research trace as ContextSummary JSON only. "
                        "Preserve progress, decisions, failures, unresolved questions, constraints, "
                        "and only the supplied evidence and artifact IDs."
                    ),
                ),
                Message(role=Role.USER, content=request.model_dump_json()),
            ],
            [],
            timeout_seconds,
        )
        summary = ContextSummary.model_validate_json(response.message.content or "")
        return SummaryResponse(summary=summary, usage=response.usage)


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

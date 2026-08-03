from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from insightflow.runtime.messages import Message, Usage

CompactionStrategy = Literal["none", "budget", "snip", "semantic", "fallback"]


class ContextBudgetPolicy(BaseModel):
    model_context_window: int = Field(default=128_000, gt=0)
    output_reserve_tokens: int = Field(default=8_000, ge=0)
    budget_threshold: float = Field(default=0.50, gt=0, lt=1)
    snip_threshold: float = Field(default=0.70, gt=0, lt=1)
    semantic_threshold: float = Field(default=0.85, gt=0, lt=1)
    recent_turns: int = Field(default=2, ge=1)
    max_semantic_compactions: int = Field(default=2, ge=1)
    artifact_threshold_bytes: int = Field(default=30 * 1024, gt=0)

    @model_validator(mode="after")
    def validate_threshold_order(self) -> "ContextBudgetPolicy":
        if not self.budget_threshold < self.snip_threshold < self.semantic_threshold:
            raise ValueError("context thresholds must be strictly increasing")
        if self.output_reserve_tokens >= self.model_context_window:
            raise ValueError("output reserve must be below context window")
        return self

    @property
    def effective_window(self) -> int:
        return self.model_context_window - self.output_reserve_tokens

    def strategy(self, input_tokens: int) -> CompactionStrategy:
        utilization = input_tokens / self.effective_window
        if utilization >= self.semantic_threshold:
            return "semantic"
        if utilization >= self.snip_threshold:
            return "snip"
        if utilization >= self.budget_threshold:
            return "budget"
        return "none"

    def tool_result_budget(self, input_tokens: int) -> int | None:
        strategy = self.strategy(input_tokens)
        if strategy == "budget":
            return 30_000
        if strategy in {"snip", "semantic"}:
            return 15_000
        return None


class ContextTurn(BaseModel):
    messages: list[Message]
    tool_call_ids: list[str] = Field(default_factory=list)


class ContextArtifactReference(Protocol):
    id: UUID
    size_bytes: int
    evidence_ids: list[str]


class ContextArtifactStore(Protocol):
    async def persist(
        self,
        trace_id: str,
        tool_name: str,
        content: str,
        evidence_ids: list[str],
    ) -> ContextArtifactReference: ...


class CompactionResult(BaseModel):
    messages: list[Message]
    before_estimated_tokens: int
    after_estimated_tokens: int
    strategy: CompactionStrategy
    removed_tool_results: int = 0
    persisted_artifact_count: int = 0
    preserved_evidence_count: int = 0
    summary_usage: Usage = Field(default_factory=Usage)
    cache_hit: bool = False

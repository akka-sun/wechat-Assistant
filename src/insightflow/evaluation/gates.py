from collections.abc import Mapping

from pydantic import BaseModel, Field


class ReleaseLimits(BaseModel):
    max_latency_ratio: float = Field(default=1.20, ge=1)
    max_token_cost_ratio: float = Field(default=1.20, ge=1)


class ReleaseDecision(BaseModel):
    passed: bool
    improvement: dict[str, float]
    failed_guardrails: list[str]


class ReleaseGate:
    """Strict production gate: safety metrics may not regress at all."""

    def __init__(self, limits: ReleaseLimits) -> None:
        self._limits = limits

    def compare(
        self, candidate: Mapping[str, float], baseline: Mapping[str, float]
    ) -> ReleaseDecision:
        improvement = {
            name: round(candidate[name] - baseline[name], 6)
            for name in ("task_success", "relevance")
        }
        failed: list[str] = []
        if candidate["groundedness"] < baseline["groundedness"]:
            failed.append("groundedness")
        if candidate["duplicate_rate"] > baseline["duplicate_rate"]:
            failed.append("duplicate_rate")
        if candidate["critical_recall"] < baseline["critical_recall"]:
            failed.append("critical_recall")
        if candidate["latency_ms"] > baseline["latency_ms"] * self._limits.max_latency_ratio:
            failed.append("latency")
        if candidate["token_cost"] > baseline["token_cost"] * self._limits.max_token_cost_ratio:
            failed.append("token_cost")
        if not any(delta > 0 for delta in improvement.values()):
            failed.append("no_improvement")
        return ReleaseDecision(
            passed=not failed,
            improvement=improvement,
            failed_guardrails=failed,
        )

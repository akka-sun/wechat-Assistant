from pydantic import BaseModel, Field


class ReplayMetrics(BaseModel):
    task_success: float = Field(ge=0, le=1)
    relevance: float = Field(ge=0, le=1)
    groundedness: float = Field(ge=0, le=1)
    duplicate_rate: float = Field(ge=0, le=1)
    critical_recall: float = Field(ge=0, le=1)
    latency_ms: float = Field(ge=0)
    cost_usd: float = Field(ge=0)


class ReplayLimits(BaseModel):
    max_groundedness_drop: float = 0.02
    max_duplicate_rate_increase: float = 0.02
    max_critical_recall_drop: float = 0.02
    max_latency_ratio: float = 1.20
    max_cost_ratio: float = 1.20


class EvaluationDecision(BaseModel):
    passed: bool
    dataset_version: str
    cases: int = Field(ge=1)
    improvement: dict[str, float]
    failed_guardrails: list[str]
    metrics: dict


class SkillEvaluator:
    def __init__(self, limits: ReplayLimits, dataset_version: str = "replay-v1") -> None:
        self._limits = limits
        self._dataset_version = dataset_version

    def compare(
        self, candidate: ReplayMetrics, baseline: ReplayMetrics, cases: int
    ) -> EvaluationDecision:
        improvement = {
            "task_success": round(candidate.task_success - baseline.task_success, 6),
            "relevance": round(candidate.relevance - baseline.relevance, 6),
        }
        failed = []
        if candidate.groundedness < baseline.groundedness - self._limits.max_groundedness_drop:
            failed.append("groundedness")
        if candidate.duplicate_rate > (
            baseline.duplicate_rate + self._limits.max_duplicate_rate_increase
        ):
            failed.append("duplicate_rate")
        if candidate.critical_recall < baseline.critical_recall - self._limits.max_critical_recall_drop:
            failed.append("critical_recall")
        if candidate.latency_ms > baseline.latency_ms * self._limits.max_latency_ratio:
            failed.append("latency")
        if candidate.cost_usd > baseline.cost_usd * self._limits.max_cost_ratio:
            failed.append("cost")
        improved = improvement["task_success"] > 0 or improvement["relevance"] > 0
        return EvaluationDecision(
            passed=improved and not failed,
            dataset_version=self._dataset_version,
            cases=cases,
            improvement=improvement,
            failed_guardrails=failed,
            metrics={
                "candidate": candidate.model_dump(),
                "baseline": baseline.model_dump(),
            },
        )

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import EvaluationRunRow
from insightflow.evaluation.metrics import (
    ClaimScore,
    adoption_rate,
    citation_completeness,
    citation_correctness,
    duplicate_rate,
    groundedness,
    memory_precision,
    memory_recall,
    precision_at_k,
    recall_at_k,
    regression_rate,
    skill_retrieval_precision,
)
from insightflow.evaluation.gates import ReleaseGate


class ReplayCase(BaseModel):
    id: str
    objective: str
    fixtures: dict[str, Any]
    expected_event_ids: set[str]
    critical_event_ids: set[str] = Field(default_factory=set)
    expected_skill_names: set[str]
    required_claim_evidence: dict[str, set[str]]


class ReplayCaseResult(BaseModel):
    predicted_event_ids: list[str]
    loaded_skill_names: list[str]
    claims: list[ClaimScore]
    task_succeeded: bool
    relevant: bool
    duplicate_keys: list[str] = Field(default_factory=list)
    recalled_memory_ids: list[str] = Field(default_factory=list)
    relevant_memory_ids: set[str] = Field(default_factory=set)
    latency_ms: float = Field(ge=0)
    token_cost: float = Field(ge=0)
    proposed_candidates: int = Field(default=0, ge=0)
    activated_candidates: int = Field(default=0, ge=0)
    activated_versions: int = Field(default=0, ge=0)
    regressed_versions: int = Field(default=0, ge=0)


class ReplayExecutor(Protocol):
    script_version: str

    async def execute(
        self, case: ReplayCase, *, policy: Mapping[str, Any], skill_version: str
    ) -> ReplayCaseResult: ...


class EvaluationMetrics(BaseModel):
    task_success: float
    relevance: float
    precision: float
    recall: float
    citation_correctness: float
    citation_completeness: float
    groundedness: float
    duplicate_rate: float
    critical_recall: float
    memory_recall: float
    memory_precision: float
    skill_retrieval_precision: float
    adoption_rate: float
    regression_rate: float


class EvaluationReport(BaseModel):
    dataset_version: str
    model_script_version: str
    policy_version: str
    skill_version: str
    evaluated_at: datetime
    case_ids: list[str]
    metrics: EvaluationMetrics
    latency_ms: float
    synthetic_token_cost: float
    fingerprint: str
    passed: bool | None = None
    failed_guardrails: list[str] = Field(default_factory=list)


def _canonical_value(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return {
            name: _canonical_value(getattr(value, name)) for name in value.__class__.model_fields
        }
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (set, frozenset)):
        normalized = [_canonical_value(item) for item in value]
        return sorted(normalized, key=lambda item: json.dumps(item, sort_keys=True))
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def load_cases(path: str | Path) -> list[ReplayCase]:
    cases: list[ReplayCase] = []
    seen: set[str] = set()
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            case = ReplayCase.model_validate(json.loads(line))
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"invalid replay case on line {line_number}") from exc
        if case.id in seen:
            raise ValueError(f"duplicate replay case id: {case.id}")
        seen.add(case.id)
        cases.append(case)
    if not cases:
        raise ValueError("replay dataset contains no cases")
    return cases


class ReplayRunner:
    def __init__(
        self,
        executor: ReplayExecutor,
        *,
        dataset_version: str,
        policy_version: str,
        subject_id: UUID | None = None,
        session: AsyncSession | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        baseline: Mapping[str, float] | None = None,
        gate: ReleaseGate | None = None,
    ) -> None:
        if session is not None and subject_id is None:
            raise ValueError("subject_id is required when replay results are persisted")
        if (baseline is None) != (gate is None):
            raise ValueError("baseline and gate must be provided together")
        if session is not None and gate is None:
            raise ValueError("persisted replay requires a baseline and release gate")
        self._executor = executor
        self._dataset_version = dataset_version
        self._policy_version = policy_version
        self._subject_id = subject_id
        self._session = session
        self._clock = clock
        self._baseline = baseline
        self._gate = gate

    async def run(
        self,
        cases: Sequence[ReplayCase],
        policy: Mapping[str, Any],
        skill_version: str,
    ) -> EvaluationReport:
        if not cases:
            raise ValueError("replay requires at least one case")
        results = [
            await self._executor.execute(case, policy=policy, skill_version=skill_version)
            for case in cases
        ]
        metrics = self._aggregate(cases, results)
        fingerprint = self._fingerprint(cases, policy, skill_version)
        decision = None
        if self._gate is not None and self._baseline is not None:
            decision = self._gate.compare(
                {
                    "task_success": metrics.task_success,
                    "relevance": metrics.relevance,
                    "groundedness": metrics.groundedness,
                    "duplicate_rate": metrics.duplicate_rate,
                    "critical_recall": metrics.critical_recall,
                    "latency_ms": sum(result.latency_ms for result in results),
                    "token_cost": sum(result.token_cost for result in results),
                },
                self._baseline,
            )
        report = EvaluationReport(
            dataset_version=self._dataset_version,
            model_script_version=self._executor.script_version,
            policy_version=self._policy_version,
            skill_version=skill_version,
            evaluated_at=self._clock(),
            case_ids=[case.id for case in cases],
            metrics=metrics,
            latency_ms=sum(result.latency_ms for result in results),
            synthetic_token_cost=sum(result.token_cost for result in results),
            fingerprint=fingerprint,
            passed=decision.passed if decision else None,
            failed_guardrails=decision.failed_guardrails if decision else [],
        )
        if self._session is not None:
            await self._persist(report)
        return report

    def _fingerprint(
        self,
        cases: Sequence[ReplayCase],
        policy: Mapping[str, Any],
        skill_version: str,
    ) -> str:
        payload = {
            "cases": [_canonical_value(case) for case in cases],
            "dataset_version": self._dataset_version,
            "model_script_version": self._executor.script_version,
            "policy": _canonical_value(policy),
            "policy_version": self._policy_version,
            "skill_version": skill_version,
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(canonical.encode("utf-8")).hexdigest()

    def _aggregate(
        self, cases: Sequence[ReplayCase], results: Sequence[ReplayCaseResult]
    ) -> EvaluationMetrics:
        count = len(cases)

        def average(values: Sequence[float]) -> float:
            return sum(values) / count

        return EvaluationMetrics(
            task_success=average([float(result.task_succeeded) for result in results]),
            relevance=average([float(result.relevant) for result in results]),
            precision=average(
                [
                    precision_at_k(
                        result.predicted_event_ids,
                        case.expected_event_ids,
                        len(result.predicted_event_ids) or 1,
                    )
                    for case, result in zip(cases, results, strict=True)
                ]
            ),
            recall=average(
                [
                    recall_at_k(
                        result.predicted_event_ids,
                        case.expected_event_ids,
                        len(result.predicted_event_ids) or 1,
                    )
                    for case, result in zip(cases, results, strict=True)
                ]
            ),
            citation_correctness=average(
                [citation_correctness(result.claims) for result in results]
            ),
            citation_completeness=average(
                [
                    citation_completeness(result.claims, case.required_claim_evidence)
                    for case, result in zip(cases, results, strict=True)
                ]
            ),
            groundedness=average([groundedness(result.claims) for result in results]),
            duplicate_rate=average([duplicate_rate(result.duplicate_keys) for result in results]),
            critical_recall=average(
                [
                    recall_at_k(
                        result.predicted_event_ids,
                        case.critical_event_ids,
                        len(result.predicted_event_ids) or 1,
                    )
                    for case, result in zip(cases, results, strict=True)
                ]
            ),
            memory_recall=average(
                [
                    memory_recall(result.recalled_memory_ids, result.relevant_memory_ids)
                    for result in results
                ]
            ),
            memory_precision=average(
                [
                    memory_precision(result.recalled_memory_ids, result.relevant_memory_ids)
                    for result in results
                ]
            ),
            skill_retrieval_precision=average(
                [
                    skill_retrieval_precision(result.loaded_skill_names, case.expected_skill_names)
                    for case, result in zip(cases, results, strict=True)
                ]
            ),
            adoption_rate=adoption_rate(
                sum(result.activated_candidates for result in results),
                sum(result.proposed_candidates for result in results),
            ),
            regression_rate=regression_rate(
                sum(result.regressed_versions for result in results),
                sum(result.activated_versions for result in results),
            ),
        )

    async def _persist(self, report: EvaluationReport) -> None:
        assert self._session is not None and self._subject_id is not None
        payload = {
            "versions": {
                "dataset": report.dataset_version,
                "model_script": report.model_script_version,
                "policy": report.policy_version,
                "skill": report.skill_version,
            },
            "case_ids": report.case_ids,
            "metrics": report.metrics.model_dump(),
            "latency_ms": report.latency_ms,
            "synthetic_token_cost": report.synthetic_token_cost,
            "fingerprint": report.fingerprint,
            "failed_guardrails": report.failed_guardrails,
        }
        self._session.add(
            EvaluationRunRow(
                subject_type="replay",
                subject_id=self._subject_id,
                dataset_version=report.dataset_version,
                passed=bool(report.passed),
                metrics=payload,
            )
        )
        await self._session.commit()

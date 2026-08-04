from datetime import UTC, datetime
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from insightflow.db.tables import EvaluationRunRow
from insightflow.db.session import create_session_factory
from insightflow.evaluation.gates import ReleaseGate, ReleaseLimits
from insightflow.evaluation.replay import (
    ReplayCase,
    ReplayCaseResult,
    ReplayRunner,
    load_cases,
)


class ScriptedExecutor:
    script_version = "script-v7"

    async def execute(self, case, *, policy, skill_version):
        policy_matches = policy["top_k"] == 5
        skill_matches = skill_version == "4"
        return ReplayCaseResult(
            predicted_event_ids=case.fixtures["predicted_event_ids"],
            loaded_skill_names=case.fixtures["loaded_skill_names"],
            claims=case.fixtures["claims"],
            task_succeeded=case.fixtures["task_succeeded"] and policy_matches,
            relevant=case.fixtures["relevant"] and skill_matches,
            duplicate_keys=case.fixtures["duplicate_keys"],
            recalled_memory_ids=case.fixtures["recalled_memory_ids"],
            relevant_memory_ids=set(case.fixtures["relevant_memory_ids"]),
            latency_ms=case.fixtures["latency_ms"],
            token_cost=case.fixtures["token_cost"],
        )


class InputAwareExecutor:
    script_version = "input-aware-v1"

    async def execute(self, case, *, policy, skill_version):
        enabled = policy["top_k"] >= 5 and skill_version == "approved-v1"
        claims = [
            {
                "claim_id": claim_id,
                "cited_evidence_ids": evidence_ids if enabled else [],
                "supporting_evidence_ids": evidence_ids,
            }
            for claim_id, evidence_ids in case.required_claim_evidence.items()
        ]
        return ReplayCaseResult(
            predicted_event_ids=list(case.expected_event_ids) if enabled else [],
            loaded_skill_names=list(case.expected_skill_names) if enabled else [],
            claims=claims,
            task_succeeded=enabled,
            relevant=enabled,
            duplicate_keys=[],
            latency_ms=10,
            token_cost=0.001,
        )


@pytest.fixture
async def db_session():
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        yield session


def replay_case(case_id: str, latency_ms: float = 100.0) -> ReplayCase:
    return ReplayCase.model_validate(
        {
            "id": case_id,
            "objective": "verify an agent release",
            "fixtures": {
                "predicted_event_ids": ["e1", "noise"],
                "loaded_skill_names": ["verify-release"],
                "claims": [
                    {
                        "claim_id": "c1",
                        "cited_evidence_ids": ["e1"],
                        "supporting_evidence_ids": ["e1"],
                    }
                ],
                "task_succeeded": True,
                "relevant": True,
                "duplicate_keys": ["e1", "e1"],
                "recalled_memory_ids": ["m1"],
                "relevant_memory_ids": ["m1"],
                "latency_ms": latency_ms,
                "token_cost": 0.02,
            },
            "expected_event_ids": ["e1", "e2"],
            "critical_event_ids": ["e1"],
            "expected_skill_names": ["verify-release"],
            "required_claim_evidence": {"c1": ["e1"]},
        }
    )


@pytest.mark.asyncio
async def test_replay_persists_versions_metrics_latency_and_cost(db_session) -> None:
    subject_id = uuid4()
    runner = ReplayRunner(
        ScriptedExecutor(),
        dataset_version="dataset-v3",
        policy_version="policy-v2",
        subject_id=subject_id,
        session=db_session,
        clock=lambda: datetime(2026, 8, 4, tzinfo=UTC),
        baseline={
            "task_success": 0.5,
            "relevance": 0.5,
            "groundedness": 1.0,
            "duplicate_rate": 0.5,
            "critical_recall": 1.0,
            "latency_ms": 100.0,
            "token_cost": 0.02,
        },
        gate=ReleaseGate(ReleaseLimits()),
    )

    report = await runner.run([replay_case("case-1")], policy={"top_k": 5}, skill_version="4")

    stored = (
        await db_session.execute(
            select(EvaluationRunRow).where(EvaluationRunRow.subject_id == subject_id)
        )
    ).scalar_one()
    assert report.dataset_version == "dataset-v3"
    assert report.model_script_version == "script-v7"
    assert report.policy_version == "policy-v2"
    assert report.skill_version == "4"
    assert report.metrics.critical_recall == 1.0
    assert report.metrics.skill_retrieval_precision == 1.0
    assert report.latency_ms == 100.0
    assert report.synthetic_token_cost == 0.02
    assert report.passed is True
    assert report.failed_guardrails == []
    assert len(report.fingerprint) == 64
    assert stored.passed is True
    assert stored.metrics["fingerprint"] == report.fingerprint
    assert stored.metrics["versions"]["model_script"] == "script-v7"
    assert stored.metrics["metrics"]["groundedness"] == 1.0


@pytest.mark.asyncio
async def test_replay_fingerprint_changes_with_policy_or_skill_version() -> None:
    runner = ReplayRunner(
        ScriptedExecutor(), dataset_version="dataset-v3", policy_version="policy-v2"
    )
    case = replay_case("case-fingerprint")

    first = await runner.run([case], policy={"top_k": 5}, skill_version="4")
    changed_policy = await runner.run([case], policy={"top_k": 4}, skill_version="4")
    changed_skill = await runner.run([case], policy={"top_k": 5}, skill_version="5")

    assert len({first.fingerprint, changed_policy.fingerprint, changed_skill.fingerprint}) == 3


def test_jsonl_loader_reads_versioned_cases_and_executor_observes_inputs(tmp_path) -> None:
    path = tmp_path / "cases.jsonl"
    path.write_text(replay_case("loaded-case").model_dump_json() + "\n", encoding="utf-8")

    loaded = load_cases(path)

    assert [case.id for case in loaded] == ["loaded-case"]


@pytest.mark.asyncio
async def test_project_jsonl_cases_replay_is_sensitive_to_policy_and_skill() -> None:
    cases = load_cases(Path("evals/cases.jsonl"))
    runner = ReplayRunner(
        InputAwareExecutor(), dataset_version="replay-v1", policy_version="policy-v1"
    )

    passing = await runner.run(cases, policy={"top_k": 5}, skill_version="approved-v1")
    blocked = await runner.run(cases, policy={"top_k": 3}, skill_version="candidate-v2")

    assert passing.metrics.task_success == 1.0
    assert passing.metrics.citation_completeness == 1.0
    assert blocked.metrics.task_success == 0.0
    assert blocked.metrics.citation_completeness == 0.0
    assert passing.fingerprint != blocked.fingerprint


@pytest.mark.asyncio
async def test_replay_persists_failed_gate_result(db_session) -> None:
    subject_id = uuid4()
    runner = ReplayRunner(
        ScriptedExecutor(),
        dataset_version="dataset-v3",
        policy_version="policy-v2",
        subject_id=subject_id,
        session=db_session,
        baseline={
            "task_success": 0.5,
            "relevance": 0.5,
            "groundedness": 1.0,
            "duplicate_rate": 0.0,
            "critical_recall": 1.0,
            "latency_ms": 100.0,
            "token_cost": 0.02,
        },
        gate=ReleaseGate(ReleaseLimits()),
    )

    report = await runner.run([replay_case("failed-case")], policy={"top_k": 5}, skill_version="4")

    stored = (
        await db_session.execute(
            select(EvaluationRunRow).where(EvaluationRunRow.subject_id == subject_id)
        )
    ).scalar_one()
    assert report.passed is False
    assert report.failed_guardrails == ["duplicate_rate"]
    assert stored.passed is False
    assert stored.metrics["failed_guardrails"] == ["duplicate_rate"]


def test_release_gate_rejects_any_safety_regression_and_requires_improvement() -> None:
    gate = ReleaseGate(ReleaseLimits())
    baseline = {
        "task_success": 0.8,
        "relevance": 0.8,
        "groundedness": 0.9,
        "duplicate_rate": 0.1,
        "critical_recall": 0.9,
        "latency_ms": 100,
        "token_cost": 0.1,
    }

    accepted = gate.compare({**baseline, "task_success": 0.9, "latency_ms": 120}, baseline)
    groundedness_regression = gate.compare(
        {**baseline, "task_success": 0.9, "groundedness": 0.89}, baseline
    )
    no_improvement = gate.compare(baseline, baseline)

    assert accepted.passed is True
    assert groundedness_regression.passed is False
    assert groundedness_regression.failed_guardrails == ["groundedness"]
    assert no_improvement.passed is False
    assert no_improvement.failed_guardrails == ["no_improvement"]


def test_release_gate_rejects_latency_or_cost_above_twenty_percent() -> None:
    gate = ReleaseGate(ReleaseLimits())
    baseline = {
        "task_success": 0.8,
        "relevance": 0.8,
        "groundedness": 0.9,
        "duplicate_rate": 0.1,
        "critical_recall": 0.9,
        "latency_ms": 100,
        "token_cost": 0.1,
    }
    candidate = {**baseline, "relevance": 0.9, "latency_ms": 120.01, "token_cost": 0.121}

    decision = gate.compare(candidate, baseline)

    assert decision.failed_guardrails == ["latency", "token_cost"]

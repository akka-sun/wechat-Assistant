import os
from uuid import uuid4

import pytest
from sqlalchemy import select

from insightflow.db.session import create_session_factory
from insightflow.db.tables import EvaluationRunRow, SkillRow, SkillVersionRow
from insightflow.skills.evaluator import ReplayLimits, ReplayMetrics, SkillEvaluator
from insightflow.skills.lifecycle import ApprovalRequired, EvaluationRejected, SkillLifecycle
from insightflow.skills.parser import parse_skill
from insightflow.skills.repository import SkillRepository


def document(name: str, procedure: str):
    return parse_skill(f"""---
name: {name}
description: Reusable evidence workflow.
triggers: [verify claims]
required_tools: [search_items]
---
## Procedure
{procedure}

## Pitfalls
Do not invent evidence.

## Verification
Every claim has evidence.
""")


def metrics(**updates) -> ReplayMetrics:
    return ReplayMetrics(
        task_success=updates.get("task_success", 0.8),
        relevance=updates.get("relevance", 0.8),
        groundedness=updates.get("groundedness", 0.9),
        duplicate_rate=updates.get("duplicate_rate", 0.1),
        critical_recall=updates.get("critical_recall", 0.9),
        latency_ms=updates.get("latency_ms", 1000),
        cost_usd=updates.get("cost_usd", 0.1),
    )


async def create_governed(repository, skill_document, action: str):
    return await repository.create_candidate(
        skill_document,
        proposal_action=action,
        proposal_hash=uuid4().hex,
        proposal_reason="Observed a reusable workflow",
    )


@pytest.mark.asyncio
async def test_approval_archives_previous_version_and_rollback_restores_it() -> None:
    name = f"lifecycle-{uuid4().hex[:8]}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        lifecycle = SkillLifecycle(session, SkillEvaluator(ReplayLimits()))
        first = await create_governed(repository, document(name, "Search evidence first."), "create")
        with pytest.raises(EvaluationRejected):
            await lifecycle.approve(first, human_approved=True)
        await lifecycle.evaluate(
            first, metrics(task_success=0.9), metrics(task_success=0.8), cases=20
        )
        with pytest.raises(ApprovalRequired):
            await lifecycle.approve(first, human_approved=False)
        await lifecycle.approve(first, human_approved=True)
        second = await create_governed(
            repository, document(name, "Search and compare evidence."), "patch"
        )
        await lifecycle.evaluate(
            second, metrics(relevance=0.9), metrics(relevance=0.8), cases=20
        )
        await lifecycle.approve(second, human_approved=True)
        await lifecycle.rollback(first.id)

        row = await session.get(SkillRow, first.id)
        versions = (
            await session.execute(
                select(SkillVersionRow)
                .where(SkillVersionRow.skill_id == first.id)
                .order_by(SkillVersionRow.version)
            )
        ).scalars().all()

    assert row is not None and row.active_version == 1
    assert [version.status for version in versions] == ["active", "archived"]


@pytest.mark.asyncio
async def test_reject_records_hash_and_archives_candidate() -> None:
    name = f"rejected-{uuid4().hex[:8]}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        candidate = await repository.create_candidate(
            document(name, "Search evidence first."),
            proposal_action="create", proposal_hash="proposal-hash-1",
            proposal_reason="Repeated evidence workflow",
        )
        lifecycle = SkillLifecycle(session, SkillEvaluator(ReplayLimits()))
        await lifecycle.evaluate(
            candidate,
            metrics(task_success=0.9, groundedness=0.6),
            metrics(task_success=0.8, groundedness=0.9),
            cases=20,
        )
        await lifecycle.reject(candidate, reason="Groundedness regressed")
        row = await session.get(SkillRow, candidate.id)
        version = (
            await session.execute(select(SkillVersionRow).where(
                SkillVersionRow.skill_id == candidate.id,
                SkillVersionRow.version == candidate.version,
            ))
        ).scalar_one()
        evaluation = (
            await session.execute(select(EvaluationRunRow).where(
                EvaluationRunRow.subject_id == version.id
            ))
        ).scalar_one()

    assert row is not None and row.rejected_hashes == ["proposal-hash-1"]
    assert version.status == "archived"
    assert evaluation.passed is False
    assert evaluation.metrics["rejection_reason"] == "Groundedness regressed"
    assert "groundedness" in evaluation.metrics["failed_guardrails"]


@pytest.mark.asyncio
async def test_stale_candidate_cannot_replace_a_newer_active_version() -> None:
    name = f"stale-{uuid4().hex[:8]}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        lifecycle = SkillLifecycle(session, SkillEvaluator(ReplayLimits()))
        first = await create_governed(repository, document(name, "Version one."), "create")
        await lifecycle.evaluate(first, metrics(task_success=0.9), metrics(), 20)
        await lifecycle.approve(first, human_approved=True)
        stale = await create_governed(repository, document(name, "Version two."), "patch")
        newest = await create_governed(repository, document(name, "Version three."), "patch")
        await lifecycle.evaluate(newest, metrics(task_success=0.9), metrics(), 20)
        await lifecycle.approve(newest, human_approved=True)
        with pytest.raises(EvaluationRejected):
            await lifecycle.evaluate(newest, metrics(task_success=0.7), metrics(), 20)
        await lifecycle.evaluate(stale, metrics(task_success=0.9), metrics(), 20)

        with pytest.raises(EvaluationRejected):
            await lifecycle.approve(stale, human_approved=True)

        row = await session.get(SkillRow, first.id)

    assert row is not None and row.active_version == 3


@pytest.mark.asyncio
async def test_create_and_patch_actions_match_skill_existence() -> None:
    name = f"action-{uuid4().hex[:8]}"
    missing = f"missing-{uuid4().hex[:8]}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        await repository.create_candidate(
            document(name, "Create once."), proposal_action="create",
            proposal_hash="hash-create", proposal_reason="new workflow",
        )
        with pytest.raises(ValueError):
            await repository.create_candidate(
                document(name, "Create twice."), proposal_action="create",
                proposal_hash="hash-create-2", proposal_reason="duplicate create",
            )
        with pytest.raises(ValueError):
            await repository.create_candidate(
                document(missing, "Patch missing."), proposal_action="patch",
                proposal_hash="hash-patch", proposal_reason="missing target",
            )


@pytest.mark.asyncio
async def test_rollback_skips_a_replay_passing_but_human_rejected_version() -> None:
    name = f"rollback-gate-{uuid4().hex[:8]}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        lifecycle = SkillLifecycle(session, SkillEvaluator(ReplayLimits()))
        first = await create_governed(repository, document(name, "Approved one."), "create")
        await lifecycle.evaluate(first, metrics(task_success=0.9), metrics(), 20)
        await lifecycle.approve(first, human_approved=True)

        rejected = await create_governed(repository, document(name, "Rejected two."), "patch")
        await lifecycle.evaluate(rejected, metrics(task_success=0.9), metrics(), 20)
        await lifecycle.reject(rejected, reason="Human rejected this behavior")

        third = await create_governed(repository, document(name, "Approved three."), "patch")
        await lifecycle.evaluate(third, metrics(task_success=0.9), metrics(), 20)
        await lifecycle.approve(third, human_approved=True)
        await lifecycle.rollback(first.id)
        row = await session.get(SkillRow, first.id)

    assert row is not None and row.active_version == 1

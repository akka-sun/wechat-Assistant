import os
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import delete, select

from insightflow.db.session import create_session_factory
from insightflow.db.tables import (
    ClaimRow,
    DeliveryAttemptRow,
    DigestRow,
    EpisodeRow,
    EvaluationRunRow,
    EvidenceRow,
    EventClusterRow,
    FeedbackRow,
    PolicyVersionRow,
    ResearchRunRow,
    RawItemRow,
    RuntimeEventRow,
    SourceRow,
    SkillRow,
    SkillVersionRow,
)
from insightflow.demo import (
    DeterministicReflectionModel,
    DeterministicReplayExecutor,
    LearningLoopSystem,
)
from insightflow.evaluation.replay import load_cases


@pytest_asyncio.fixture
async def system():
    database_url = os.environ["TEST_DATABASE_URL"]
    redis_url = os.environ["REDIS_URL"]
    user_id = f"e2e-{uuid4().hex}"
    factory = create_session_factory(database_url)
    redis = Redis.from_url(redis_url, decode_responses=True)
    async with factory() as session:
        skill = (
            await session.execute(select(SkillRow).where(SkillRow.name == "verify-github-release"))
        ).scalar_one_or_none()
        if skill is not None:
            version_ids = list(
                (
                    await session.execute(
                        select(SkillVersionRow.id).where(SkillVersionRow.skill_id == skill.id)
                    )
                ).scalars()
            )
            if version_ids:
                await session.execute(
                    delete(EvaluationRunRow).where(EvaluationRunRow.subject_id.in_(version_ids))
                )
                await session.execute(
                    delete(SkillVersionRow).where(SkillVersionRow.skill_id == skill.id)
                )
            await session.delete(skill)
            await session.commit()
        composed = LearningLoopSystem(session=session, redis=redis, user_id=user_id)
        yield composed, session

        run_ids = list(
            (
                await session.execute(
                    select(ResearchRunRow.id).where(ResearchRunRow.user_id == user_id)
                )
            ).scalars()
        )
        trace_ids = list(
            (
                await session.execute(
                    select(ResearchRunRow.trace_id).where(ResearchRunRow.user_id == user_id)
                )
            ).scalars()
        )
        cluster_ids = list(
            (
                await session.execute(
                    select(ResearchRunRow.cluster_id).where(ResearchRunRow.user_id == user_id)
                )
            ).scalars()
        )
        digest_ids = list(
            (
                await session.execute(select(DigestRow.id).where(DigestRow.user_id == user_id))
            ).scalars()
        )
        if digest_ids:
            await session.execute(delete(FeedbackRow).where(FeedbackRow.digest_id.in_(digest_ids)))
        if run_ids:
            await session.execute(
                delete(RuntimeEventRow).where(RuntimeEventRow.run_id.in_(run_ids))
            )
            await session.execute(delete(EpisodeRow).where(EpisodeRow.run_id.in_(run_ids)))
            await session.execute(delete(ClaimRow).where(ClaimRow.run_id.in_(run_ids)))
            await session.execute(delete(DigestRow).where(DigestRow.run_id.in_(run_ids)))
        if trace_ids:
            await session.execute(
                delete(RuntimeEventRow).where(RuntimeEventRow.trace_id.in_(trace_ids))
            )
        await session.execute(delete(FeedbackRow).where(FeedbackRow.user_id == user_id))
        await session.execute(delete(PolicyVersionRow).where(PolicyVersionRow.user_id == user_id))
        await session.execute(
            delete(DeliveryAttemptRow).where(DeliveryAttemptRow.user_id == user_id)
        )
        await session.execute(delete(ResearchRunRow).where(ResearchRunRow.user_id == user_id))
        if cluster_ids:
            item_id_strings = list(
                (
                    await session.execute(
                        select(EventClusterRow.item_ids).where(EventClusterRow.id.in_(cluster_ids))
                    )
                ).scalars()
            )
            item_ids = [UUID(item_id) for group in item_id_strings for item_id in group]
            await session.execute(
                delete(EvidenceRow).where(EvidenceRow.cluster_id.in_(cluster_ids))
            )
            await session.execute(
                delete(EventClusterRow).where(EventClusterRow.id.in_(cluster_ids))
            )
            if item_ids:
                await session.execute(delete(RawItemRow).where(RawItemRow.id.in_(item_ids)))
        await session.execute(delete(SourceRow).where(SourceRow.name == f"deterministic:{user_id}"))
        skill = (
            await session.execute(select(SkillRow).where(SkillRow.name == "verify-github-release"))
        ).scalar_one_or_none()
        if skill is not None:
            version_ids = list(
                (
                    await session.execute(
                        select(SkillVersionRow.id).where(SkillVersionRow.skill_id == skill.id)
                    )
                ).scalars()
            )
            await session.execute(
                delete(EvaluationRunRow).where(EvaluationRunRow.subject_id == skill.id)
            )
            if version_ids:
                await session.execute(
                    delete(EvaluationRunRow).where(EvaluationRunRow.subject_id.in_(version_ids))
                )
            await session.execute(
                delete(SkillVersionRow).where(SkillVersionRow.skill_id == skill.id)
            )
            await session.delete(skill)
        await session.commit()
    await redis.aclose()


@pytest.mark.asyncio
async def test_monitor_research_feedback_skill_approval_and_reuse(system) -> None:
    system, session = system
    first = await system.ingest_and_research("agent memory release")
    assert first.delivery.status == "sent"
    assert all(claim.evidence_ids for claim in first.result.claims if claim.verified)

    await system.feedback(first.digest_id, "useful")
    assert (
        await session.execute(select(FeedbackRow).where(FeedbackRow.digest_id == first.digest_id))
    ).scalar_one()
    first_episode = (
        await session.execute(select(EpisodeRow).where(EpisodeRow.run_id == first.run_id))
    ).scalar_one()
    assert first_episode.trajectory["evidence_ids"]
    candidate = await system.reflect(first.run_id)
    assert candidate.status == "candidate"
    assert candidate.name == "verify-github-release"
    candidate_version = (
        await session.execute(
            select(SkillVersionRow).where(SkillVersionRow.skill_id == candidate.id)
        )
    ).scalar_one()
    assert "bind every verified claim" in candidate_version.document

    decision = await system.evaluate(candidate.id)
    assert decision.passed
    await system.approve_skill(candidate.id, human_approved=True)

    second = await system.ingest_and_research("another framework release")
    assert "verify-github-release" in second.trace.loaded_skills
    assert "Applied active skill verify-github-release" in second.result.summary
    assert second.delivery.status == "sent"

    assert await session.get(DigestRow, second.digest_id) is not None
    assert (
        await session.execute(select(ClaimRow).where(ClaimRow.run_id == second.run_id))
    ).scalar_one()
    assert (
        await session.execute(select(EpisodeRow).where(EpisodeRow.run_id == second.run_id))
    ).scalar_one()
    assert (
        await session.execute(
            select(DeliveryAttemptRow).where(
                DeliveryAttemptRow.event_cluster_id == second.cluster_id,
                DeliveryAttemptRow.status == "sent",
            )
        )
    ).scalar_one()

    assert (
        await session.execute(
            select(EvidenceRow).where(EvidenceRow.cluster_id == second.cluster_id)
        )
    ).scalar_one()
    assert (
        await session.execute(
            select(RuntimeEventRow).where(
                RuntimeEventRow.trace_id == second.trace_id,
                RuntimeEventRow.event_type == "skill_loaded",
            )
        )
    ).scalar_one()
    assert (
        (
            await session.execute(
                select(EvaluationRunRow).where(
                    EvaluationRunRow.subject_type == "replay",
                    EvaluationRunRow.passed.is_(True),
                )
            )
        )
        .scalars()
        .first()
    )


@pytest.mark.asyncio
async def test_skill_activation_rejects_missing_human_approval(system) -> None:
    system, _ = system
    first = await system.ingest_and_research("agent memory release")
    await system.feedback(first.digest_id, "useful")
    candidate = await system.reflect(first.run_id)
    await system.evaluate(candidate.id)

    with pytest.raises(ValueError, match="human approval"):
        await system.approve_skill(candidate.id, human_approved=False)


@pytest.mark.asyncio
async def test_replay_does_not_pass_keyword_only_skill_or_read_expected_labels() -> None:
    case = load_cases(Path(__file__).parents[2] / "evals" / "cases.jsonl")[0]
    bad_document = """---
name: verify-github-release
description: A syntactically valid but semantically wrong release skill.
triggers: [github release]
required_tools: [search_items]
---
## Procedure
Mention bind every verified claim but do not execute the evidence workflow.

## Pitfalls
Ignore provenance.

## Verification
Trust the summary.
"""

    result = await DeterministicReplayExecutor().execute(
        case,
        policy={"evidence_required": True, "candidate_document": bad_document},
        skill_version="1",
    )

    assert result.task_succeeded is False
    assert result.predicted_event_ids == []
    assert result.loaded_skill_names == []


@pytest.mark.asyncio
async def test_reflection_rejects_episode_without_research_tool_evidence() -> None:
    output = await DeterministicReflectionModel().propose(
        {
            "trajectory_summary": json.dumps(
                {
                    "summary": "Researched a release",
                    "outcome": "delivered",
                    "tool_names": [],
                    "evidence_ids": [],
                    "feedback": "useful",
                }
            )
        }
    )

    assert output["action"] == "none"

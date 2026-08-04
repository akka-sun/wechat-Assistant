from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from insightflow.db.tables import EvaluationRunRow, SkillRow, SkillVersionRow
from insightflow.skills.evaluator import ReplayMetrics, SkillEvaluator
from insightflow.skills.models import StoredSkill


class ApprovalRequired(ValueError):
    pass


class EvaluationRejected(ValueError):
    pass


class RollbackUnavailable(ValueError):
    pass


class SkillLifecycle:
    def __init__(self, session: AsyncSession, evaluator: SkillEvaluator) -> None:
        self._session = session
        self._evaluator = evaluator

    async def _candidate_version(self, candidate: StoredSkill) -> SkillVersionRow:
        version = (
            await self._session.execute(
                select(SkillVersionRow).where(
                    SkillVersionRow.skill_id == candidate.id,
                    SkillVersionRow.version == candidate.version,
                )
            )
        ).scalar_one_or_none()
        if version is None or version.status != "candidate":
            raise EvaluationRejected("only candidate skill versions may change lifecycle")
        return version

    @staticmethod
    def _require_governed(version: SkillVersionRow) -> None:
        if not version.proposal_action or not version.proposal_hash or not version.proposal_reason:
            raise EvaluationRejected("bootstrap or legacy candidates cannot enter governed lifecycle")

    async def evaluate(
        self,
        candidate: StoredSkill,
        candidate_metrics: ReplayMetrics,
        baseline_metrics: ReplayMetrics,
        cases: int,
    ) -> EvaluationRunRow:
        row = await self._session.get(SkillRow, candidate.id, with_for_update=True)
        if row is None:
            raise KeyError(candidate.id)
        version = await self._candidate_version(candidate)
        self._require_governed(version)
        decision = self._evaluator.compare(candidate_metrics, baseline_metrics, cases)
        evaluation = EvaluationRunRow(
            subject_type="skill_version",
            subject_id=version.id,
            dataset_version=decision.dataset_version,
            passed=decision.passed,
            metrics={
                "cases": decision.cases,
                "improvement": decision.improvement,
                "failed_guardrails": decision.failed_guardrails,
                **decision.metrics,
            },
        )
        self._session.add(evaluation)
        await self._session.commit()
        return evaluation

    async def _latest_evaluation(self, version_id: UUID) -> EvaluationRunRow | None:
        return (
            await self._session.execute(
                select(EvaluationRunRow)
                .where(
                    EvaluationRunRow.subject_type == "skill_version",
                    EvaluationRunRow.subject_id == version_id,
                )
                .order_by(EvaluationRunRow.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def approve(self, candidate: StoredSkill, human_approved: bool) -> None:
        if not human_approved:
            raise ApprovalRequired("human approval is required")
        row = await self._session.get(SkillRow, candidate.id, with_for_update=True)
        if row is None:
            raise KeyError(candidate.id)
        version = await self._candidate_version(candidate)
        self._require_governed(version)
        latest_version = (
            await self._session.execute(
                select(SkillVersionRow.version)
                .where(SkillVersionRow.skill_id == row.id)
                .order_by(SkillVersionRow.version.desc())
                .limit(1)
            )
        ).scalar_one()
        if version.version != latest_version or (
            row.active_version is not None and version.version <= row.active_version
        ):
            raise EvaluationRejected("stale candidate cannot replace a newer version")
        evaluation = await self._latest_evaluation(version.id)
        if evaluation is None or not evaluation.passed:
            raise EvaluationRejected("candidate has no passing persisted replay evaluation")
        if row.active_version is not None:
            previous = (
                await self._session.execute(
                    select(SkillVersionRow).where(
                        SkillVersionRow.skill_id == row.id,
                        SkillVersionRow.version == row.active_version,
                    )
                )
            ).scalar_one()
            previous.status = "archived"
        version.status = "active"
        row.status = "active"
        row.active_version = version.version
        evaluation.metrics = {**evaluation.metrics, "human_approved": True}
        flag_modified(evaluation, "metrics")
        await self._session.commit()

    async def reject(self, candidate: StoredSkill, reason: str) -> None:
        row = await self._session.get(SkillRow, candidate.id, with_for_update=True)
        if row is None:
            raise KeyError(candidate.id)
        version = await self._candidate_version(candidate)
        self._require_governed(version)
        version.status = "archived"
        assert version.proposal_hash is not None
        row.rejected_hashes = sorted(set(row.rejected_hashes) | {version.proposal_hash})
        if row.active_version is None:
            row.status = "archived"
        evaluation = await self._latest_evaluation(version.id)
        if evaluation is None:
            evaluation = EvaluationRunRow(
                subject_type="skill_version", subject_id=version.id,
                dataset_version="human-review", passed=False, metrics={},
            )
            self._session.add(evaluation)
        evaluation.metrics = {
            **evaluation.metrics,
            "human_approved": False,
            "rejection_reason": reason,
            "proposal_action": version.proposal_action,
            "proposal_hash": version.proposal_hash,
            "proposal_reason": version.proposal_reason,
        }
        flag_modified(evaluation, "metrics")
        await self._session.commit()

    async def rollback(self, skill_id: UUID) -> None:
        row = await self._session.get(SkillRow, skill_id, with_for_update=True)
        if row is None or row.active_version is None:
            raise RollbackUnavailable("skill has no active version")
        current = (
            await self._session.execute(
                select(SkillVersionRow).where(
                    SkillVersionRow.skill_id == skill_id,
                    SkillVersionRow.version == row.active_version,
                )
            )
        ).scalar_one()
        previous = (
            await self._session.execute(
                select(SkillVersionRow)
                .join(EvaluationRunRow, EvaluationRunRow.subject_id == SkillVersionRow.id)
                .where(
                    SkillVersionRow.skill_id == skill_id,
                    SkillVersionRow.version < current.version,
                    EvaluationRunRow.subject_type == "skill_version",
                    EvaluationRunRow.passed.is_(True),
                    EvaluationRunRow.metrics["human_approved"].as_boolean().is_(True),
                )
                .order_by(SkillVersionRow.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if previous is None:
            raise RollbackUnavailable("no previous passing version exists")
        current.status = "archived"
        previous.status = "active"
        row.status = "active"
        row.active_version = previous.version
        await self._session.commit()

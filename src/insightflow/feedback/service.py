from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from insightflow.db.tables import (
    DigestRow,
    FeedbackRow,
    PolicyVersionRow,
    ResearchRunRow,
    RuntimeEventRow,
)
from insightflow.feedback.models import (
    FeedbackCommand,
    FeedbackOutcome,
    FeedbackSignal,
    PreferenceProfile,
)
from insightflow.feedback.preferences import PreferenceLearner


class DigestNotFound(LookupError):
    pass


class PreferenceVersionConflict(RuntimeError):
    pass


class FeedbackService:
    def __init__(self, session: AsyncSession, learner: PreferenceLearner | None = None) -> None:
        self._session = session
        self._learner = learner or PreferenceLearner()

    async def record(self, command: FeedbackCommand) -> FeedbackOutcome:
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(command.user_id)))
        )
        digest = await self._owned_digest(command.user_id, command.digest_id)
        feedback = FeedbackRow(
            user_id=command.user_id,
            digest_id=command.digest_id,
            kind=command.kind,
            payload={
                "topic": command.topic,
                "source": command.source,
                "digest_id": str(command.digest_id) if command.digest_id else None,
            },
        )
        self._session.add(feedback)
        await self._session.flush()

        if command.kind == "deep_dive":
            assert digest is not None
            followup = await self._create_followup(command, digest, feedback)
            await self._session.commit()
            return FeedbackOutcome(feedback_id=feedback.id, followup_run_id=followup.id)

        profile = await self._active_profile(command.user_id)
        signal = FeedbackSignal(
            id=feedback.id, kind=command.kind, topic=command.topic, source=command.source
        )
        candidate = self._learner.propose(profile, signal)
        assert candidate is not None
        latest_version = (
            await self._session.execute(
                select(func.max(PolicyVersionRow.version)).where(
                    PolicyVersionRow.user_id == command.user_id
                )
            )
        ).scalar_one()
        version = (latest_version or 0) + 1
        self._session.add(PolicyVersionRow(
            user_id=command.user_id,
            version=version,
            status="candidate",
            policy={
                "topics": candidate.topics,
                "sources": candidate.sources,
                "base_version": candidate.base_version,
                "evidence_ids": candidate.evidence_ids,
            },
        ))
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise PreferenceVersionConflict("preference candidate version conflict") from exc
        return FeedbackOutcome(feedback_id=feedback.id, candidate_version=version)

    async def _owned_digest(self, user_id: str, digest_id: UUID | None) -> DigestRow | None:
        if digest_id is None:
            return None
        digest = await self._session.get(DigestRow, digest_id)
        if digest is None or digest.user_id != user_id:
            raise DigestNotFound("digest not found")
        return digest

    async def _active_profile(self, user_id: str) -> PreferenceProfile:
        row = (
            await self._session.execute(
                select(PolicyVersionRow)
                .where(PolicyVersionRow.user_id == user_id, PolicyVersionRow.status == "active")
                .order_by(PolicyVersionRow.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            return PreferenceProfile(user_id=user_id, version=0)
        return PreferenceProfile(
            user_id=user_id,
            version=row.version,
            topics=dict(row.policy.get("topics", {})),
            sources=dict(row.policy.get("sources", {})),
        )

    async def _create_followup(
        self, command: FeedbackCommand, digest: DigestRow, feedback: FeedbackRow
    ) -> ResearchRunRow:
        original = await self._session.get(ResearchRunRow, digest.run_id)
        if original is None:
            raise DigestNotFound("digest research run not found")
        followup = ResearchRunRow(
            user_id=command.user_id,
            cluster_id=original.cluster_id,
            objective=f"Deep dive requested for digest {digest.id}: {digest.title}",
            status="queued",
            trace_id=f"deep-dive-{uuid4()}",
            usage_json={},
        )
        self._session.add(followup)
        await self._session.flush()
        feedback.payload = {
            **feedback.payload,
            "followup_run_id": str(followup.id),
            "parent_run_id": str(original.id),
        }
        flag_modified(feedback, "payload")
        self._session.add(RuntimeEventRow(
            trace_id=followup.trace_id,
            run_id=followup.id,
            event_type="deep_dive_queued",
            step=None,
            payload={
                "feedback_id": str(feedback.id),
                "digest_id": str(digest.id),
                "parent_run_id": str(original.id),
            },
        ))
        return followup

"""Real deterministic composition for the end-to-end learning-loop demonstration."""

import json

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Mapping
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.collectors.base import CollectedItem
from insightflow.db.repositories.items import ItemRepository
from insightflow.db.tables import (
    ClaimRow,
    DigestRow,
    EpisodeRow,
    EvidenceRow,
    FeedbackRow,
    ResearchRunRow,
    RuntimeEventRow,
    SkillRow,
    SkillVersionRow,
)
from insightflow.delivery.render import DigestMessage, render_digest
from insightflow.delivery.service import (
    DeliveryCommand,
    DeliveryOutcome,
    DeliveryService,
)
from insightflow.domain.models import AgentResult, Claim
from insightflow.evaluation.gates import ReleaseGate, ReleaseLimits
from insightflow.evaluation.replay import (
    EvaluationReport,
    ReplayCase,
    ReplayCaseResult,
    ReplayRunner,
    load_cases,
)
from insightflow.feedback.models import FeedbackCommand
from insightflow.feedback.service import FeedbackService
from insightflow.memory.episodes import EpisodeRecorder
from insightflow.memory.models import EpisodeInput
from insightflow.pipeline.deduplicate import Deduplicator
from insightflow.scheduling.locks import RedisLock, RedisPort
from insightflow.skills.catalog import SkillCatalog
from insightflow.skills.evaluator import ReplayLimits, ReplayMetrics, SkillEvaluator
from insightflow.skills.lifecycle import SkillLifecycle
from insightflow.skills.models import StoredSkill
from insightflow.skills.parser import parse_skill
from insightflow.skills.reflector import ReflectionInput, SkillReflector
from insightflow.skills.repository import SkillRepository


class DemoTrace(BaseModel):
    loaded_skills: list[str]


class DemoRun(BaseModel):
    run_id: UUID
    digest_id: UUID
    cluster_id: UUID
    trace_id: str
    result: AgentResult
    delivery: DeliveryOutcome
    trace: DemoTrace


class DeterministicCollector:
    def __init__(self, user_id: str) -> None:
        self._user_id = user_id

    async def collect(self, objective: str) -> CollectedItem:
        item_key = sha256(objective.encode("utf-8")).hexdigest()[:16]
        return CollectedItem(
            source=f"deterministic:{self._user_id}",
            external_id=item_key,
            canonical_url=f"https://example.test/releases/{item_key}",
            title=f"Verified release: {objective}",
            body=f"Primary release evidence for {objective}.",
            published_at=datetime(2026, 8, 4, tzinfo=UTC),
            metadata={"topic": "agent-releases"},
        )


class RecordingDeliveryClient:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    async def send(self, payload: dict[str, object]) -> None:
        self.payloads.append(payload)


class DeterministicReflectionModel:
    async def propose(self, payload: dict[str, Any]) -> dict[str, Any]:
        trajectory = json.loads(payload["trajectory_summary"])
        if (
            trajectory.get("feedback") != "useful"
            or trajectory.get("outcome") != "delivered"
            or "search_items" not in trajectory.get("tool_names", [])
            or not trajectory.get("evidence_ids")
            or "release" not in str(trajectory.get("summary", "")).casefold()
        ):
            return {"action": "none", "reason": "No reusable successful trajectory."}
        return {
            "action": "create",
            "skill_name": "verify-github-release",
            "reason": "Useful feedback confirmed a workflow using search_items.",
            "document": """---
name: verify-github-release
description: Verify release claims against persisted primary evidence.
triggers: [framework release, github release]
required_tools: [search_items]
---
## Procedure
Use search_items to load the collected release evidence and bind every verified claim to its evidence identifier.

## Pitfalls
Do not infer a release version from an unverified summary.

## Verification
Confirm every release claim cites persisted primary evidence.
""",
        }


class DeterministicResearchModel:
    async def research(
        self,
        *,
        objective: str,
        evidence_id: str,
        skill_name: str | None,
        skill_document: str | None,
    ) -> AgentResult:
        if skill_document is None:
            summary = "No active skill was available."
        else:
            if "bind every verified claim" not in skill_document:
                raise ValueError("active skill did not require evidence binding")
            summary = (
                f"Applied active skill {skill_name}; its loaded procedure required persisted "
                "evidence binding."
            )
        return AgentResult(
            title=f"Verified research: {objective}",
            summary=summary,
            claims=[
                Claim(
                    text=f"A primary release record was collected for {objective}.",
                    confidence=0.95,
                    verified=True,
                    evidence_ids=[evidence_id],
                )
            ],
            output_type="digest",
        )


class DeterministicReplayExecutor:
    script_version = "deterministic-release-v1"

    async def execute(
        self,
        case: ReplayCase,
        *,
        policy: Mapping[str, Any],
        skill_version: str,
    ) -> ReplayCaseResult:
        candidate_document = str(policy.get("candidate_document", ""))
        try:
            document = parse_skill(candidate_document)
        except ValueError:
            document = None
        skill_valid = (
            policy.get("evidence_required") is True
            and skill_version == "1"
            and document is not None
            and document.name == "verify-github-release"
            and "search_items" in document.required_tools
            and document.procedure.startswith("Use search_items to load")
            and "bind every verified claim to its evidence identifier" in document.procedure
            and "unverified summary" in document.pitfalls
            and "persisted primary evidence" in document.verification
        )
        collector = case.fixtures.get("collector")
        script = case.fixtures.get("model_script")
        if collector == "github_release" and script == "verify_release_v1":
            event_ids = [case.id] if skill_valid else []
            loaded_skills = [document.name] if skill_valid and document else []
            claims = [
                {
                    "claim_id": "release-version",
                    "cited_evidence_ids": event_ids,
                    "supporting_evidence_ids": [case.id],
                }
            ]
            succeeded = skill_valid
        elif collector == "rss" and script == "memory_recall_v1":
            event_ids = ["rss-agent-memory-001"]
            loaded_skills = []
            claims = [
                {
                    "claim_id": "preference-applied",
                    "cited_evidence_ids": event_ids,
                    "supporting_evidence_ids": event_ids,
                }
            ]
            succeeded = True
        else:
            event_ids, loaded_skills, claims, succeeded = [], [], [], False
        return ReplayCaseResult(
            predicted_event_ids=event_ids,
            loaded_skill_names=loaded_skills,
            claims=claims,
            task_succeeded=succeeded,
            relevant=succeeded,
            duplicate_keys=[],
            latency_ms=10.0,
            token_cost=0.001,
        )


class LearningLoopSystem:
    """Compose the production persistence and governance services with deterministic I/O."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        redis: RedisPort,
        user_id: str,
        delivery_client=None,
    ) -> None:
        self._session = session
        self._user_id = user_id
        self._collector = DeterministicCollector(user_id)
        self._research_model = DeterministicResearchModel()
        self._lock = RedisLock(redis, prefix=f"insightflow:e2e:{user_id}:")
        self._delivery_client = delivery_client or RecordingDeliveryClient()
        self._delivery = DeliveryService(session, self._delivery_client)
        self._feedback = FeedbackService(session)
        self._episodes = EpisodeRecorder(session)
        self._skills = SkillRepository(session)
        self._lifecycle = SkillLifecycle(session, SkillEvaluator(ReplayLimits()))

    async def ingest_and_research(self, objective: str) -> DemoRun:
        lock_key = sha256(objective.encode("utf-8")).hexdigest()
        lease = await self._lock.acquire(lock_key, ttl=60)
        if lease is None:
            raise RuntimeError("research objective is already being processed")
        try:
            item = await self._collector.collect(objective)
            upserted = await ItemRepository(self._session).upsert_batch([item])
            cluster = (await Deduplicator(self._session).cluster(upserted.item_ids))[0]
            evidence = EvidenceRow(
                cluster_id=cluster.id,
                url=item.canonical_url,
                excerpt=item.body,
                published_at=item.published_at,
                source_kind="deterministic",
            )
            self._session.add(evidence)
            await self._session.flush()

            trace_id = f"e2e-{uuid4().hex}"
            run = ResearchRunRow(
                user_id=self._user_id,
                cluster_id=cluster.id,
                objective=objective,
                status="running",
                trace_id=trace_id,
                usage_json={"model": "deterministic", "token_cost": 0.0},
            )
            self._session.add(run)
            await self._session.flush()

            loaded_skills: list[str] = []
            skill_name: str | None = None
            skill_document: str | None = None
            catalog = SkillCatalog(self._skills, trace_id)
            active = await catalog.list_active()
            matching = next(
                (skill for skill in active if skill.name == "verify-github-release"), None
            )
            if matching is not None and "release" in objective.casefold():
                loaded = await catalog.load(matching.name)
                assert loaded.document is not None
                loaded_skills.append(loaded.name)
                skill_name = loaded.name
                skill_document = loaded.document

            result = await self._research_model.research(
                objective=objective,
                evidence_id=str(evidence.id),
                skill_name=skill_name,
                skill_document=skill_document,
            )
            claim = result.claims[0]
            self._session.add(
                ClaimRow(
                    run_id=run.id,
                    text=claim.text,
                    confidence=claim.confidence,
                    verified=claim.verified,
                    evidence_ids=claim.evidence_ids,
                )
            )
            digest = DigestRow(
                run_id=run.id,
                user_id=self._user_id,
                output_type="digest",
                title=result.title,
                content=result.summary,
            )
            self._session.add(digest)
            run.status = "completed"
            self._session.add(
                RuntimeEventRow(
                    trace_id=trace_id,
                    run_id=run.id,
                    event_type="research_completed",
                    step=None,
                    payload={"loaded_skills": loaded_skills, "evidence_ids": [str(evidence.id)]},
                )
            )
            await self._session.commit()

            run_id = run.id
            digest_id = digest.id
            cluster_id = cluster.id
            evidence_id = str(evidence.id)

            delivery = await self._delivery.deliver(
                DeliveryCommand(
                    user_id=self._user_id,
                    event_cluster_id=cluster_id,
                    delivery_type="digest",
                    payload=render_digest(
                        DigestMessage(
                            title=result.title,
                            summary=result.summary,
                            claims=[claim.text],
                        )
                    ),
                )
            )
            await self._episodes.record(
                EpisodeInput(
                    run_id=run_id,
                    user_id=self._user_id,
                    summary=f"Researched {objective} with persisted evidence.",
                    trajectory={
                        "tool_names": [
                            "search_items",
                            *(["load_skill"] if loaded_skills else []),
                        ],
                        "evidence_ids": [evidence_id],
                        "decisions": [result.summary],
                        "outcome": "delivered",
                    },
                )
            )
            return DemoRun(
                run_id=run_id,
                digest_id=digest_id,
                cluster_id=cluster_id,
                trace_id=trace_id,
                result=result,
                delivery=delivery,
                trace=DemoTrace(loaded_skills=loaded_skills),
            )
        finally:
            await self._lock.release(lease)

    async def feedback(self, digest_id: UUID, kind: Literal["useful"]) -> None:
        await self._feedback.record(
            FeedbackCommand(
                user_id=self._user_id,
                digest_id=digest_id,
                kind=kind,
                topic="agent-releases",
            )
        )

    async def reflect(self, run_id: UUID) -> StoredSkill:
        feedback = (
            await self._session.execute(
                select(FeedbackRow)
                .join(DigestRow, DigestRow.id == FeedbackRow.digest_id)
                .where(
                    DigestRow.run_id == run_id,
                    FeedbackRow.user_id == self._user_id,
                    FeedbackRow.kind == "useful",
                )
            )
        ).scalar_one_or_none()
        if feedback is None:
            raise ValueError("reflection requires persisted useful feedback")
        episode = (
            await self._session.execute(
                select(EpisodeRow).where(
                    EpisodeRow.run_id == run_id,
                    EpisodeRow.user_id == self._user_id,
                )
            )
        ).scalar_one_or_none()
        if episode is None:
            raise ValueError("reflection requires a persisted episode")
        trajectory_summary = json.dumps(
            {
                "summary": episode.summary,
                "outcome": episode.trajectory.get("outcome"),
                "tool_names": episode.trajectory.get("tool_names", []),
                "evidence_ids": episode.trajectory.get("evidence_ids", []),
                "feedback": feedback.kind,
            },
            sort_keys=True,
        )
        proposal = await SkillReflector(DeterministicReflectionModel(), self._skills).reflect(
            ReflectionInput(
                trajectory_summary=trajectory_summary,
                existing_skill_summaries=[
                    skill.description for skill in await self._skills.list_active()
                ],
            )
        )
        assert proposal.candidate_id is not None and proposal.candidate_version is not None
        return StoredSkill(
            id=proposal.candidate_id,
            name=proposal.skill_name or "",
            status="candidate",
            version=proposal.candidate_version,
        )

    async def evaluate(self, candidate_id: UUID) -> EvaluationReport:
        candidate = await self._candidate(candidate_id)
        version = (
            await self._session.execute(
                select(SkillVersionRow).where(
                    SkillVersionRow.skill_id == candidate.id,
                    SkillVersionRow.version == candidate.version,
                )
            )
        ).scalar_one()
        baseline = {
            "task_success": 0.8,
            "relevance": 0.8,
            "groundedness": 1.0,
            "duplicate_rate": 0.0,
            "critical_recall": 1.0,
            "latency_ms": 20.0,
            "token_cost": 0.002,
        }
        cases = load_cases(Path(__file__).parents[2] / "evals" / "cases.jsonl")
        report = await ReplayRunner(
            DeterministicReplayExecutor(),
            dataset_version="replay-v1",
            policy_version="evidence-policy-v1",
            subject_id=version.id,
            session=self._session,
            baseline=baseline,
            gate=ReleaseGate(ReleaseLimits()),
        ).run(
            cases,
            policy={"evidence_required": True, "candidate_document": version.document},
            skill_version=str(candidate.version),
        )
        if not report.passed:
            return report
        candidate_metrics = ReplayMetrics(
            task_success=report.metrics.task_success,
            relevance=report.metrics.relevance,
            groundedness=report.metrics.groundedness,
            duplicate_rate=report.metrics.duplicate_rate,
            critical_recall=report.metrics.critical_recall,
            latency_ms=report.latency_ms,
            cost_usd=report.synthetic_token_cost,
        )
        await self._lifecycle.evaluate(
            candidate,
            candidate_metrics,
            ReplayMetrics(
                task_success=baseline["task_success"],
                relevance=baseline["relevance"],
                groundedness=baseline["groundedness"],
                duplicate_rate=baseline["duplicate_rate"],
                critical_recall=baseline["critical_recall"],
                latency_ms=baseline["latency_ms"],
                cost_usd=baseline["token_cost"],
            ),
            cases=len(cases),
        )
        return report

    async def approve_skill(self, candidate_id: UUID, *, human_approved: bool) -> None:
        await self._lifecycle.approve(
            await self._candidate(candidate_id), human_approved=human_approved
        )

    async def _candidate(self, candidate_id: UUID) -> StoredSkill:
        version = (
            await self._session.execute(
                select(SkillVersionRow)
                .where(
                    SkillVersionRow.skill_id == candidate_id,
                    SkillVersionRow.status == "candidate",
                )
                .order_by(SkillVersionRow.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if version is None:
            raise KeyError(candidate_id)
        skill = await self._session.get(SkillRow, candidate_id)
        if skill is None:
            raise KeyError(candidate_id)
        return StoredSkill(
            id=skill.id,
            name=skill.name,
            status="candidate",
            version=version.version,
        )

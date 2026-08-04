import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from insightflow.api.feedback import get_current_user_id
from insightflow.app import create_app
from insightflow.config import Settings
from insightflow.db.session import create_session_factory
from insightflow.db.tables import (
    DigestRow,
    EventClusterRow,
    FeedbackRow,
    PolicyVersionRow,
    ResearchRunRow,
    RuntimeEventRow,
)


def settings() -> Settings:
    return Settings(database_url=os.environ["TEST_DATABASE_URL"], redis_url="redis://localhost:56379/0")


@pytest.mark.asyncio
async def test_feedback_api_persists_evidence_bound_candidate_profile() -> None:
    user_id = f"feedback-{uuid4()}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        session.add(PolicyVersionRow(
            user_id=user_id, version=1, status="active",
            policy={"topics": {"agent-memory": 0.6}, "sources": {}},
        ))
        await session.commit()

    app = create_app(settings())
    app.dependency_overrides[get_current_user_id] = lambda: user_id
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/feedback", json={
            "kind": "irrelevant",
            "topic": "agent-memory",
        })

    assert response.status_code == 201
    payload = response.json()
    async with factory() as session:
        feedback = await session.get(FeedbackRow, payload["feedback_id"])
        candidate = (
            await session.execute(select(PolicyVersionRow).where(
                PolicyVersionRow.user_id == user_id,
                PolicyVersionRow.status == "candidate",
            ))
        ).scalar_one()
        active = (
            await session.execute(select(PolicyVersionRow).where(
                PolicyVersionRow.user_id == user_id,
                PolicyVersionRow.status == "active",
            ))
        ).scalar_one()

    assert feedback is not None
    assert candidate.policy["topics"]["agent-memory"] == 0.5
    assert candidate.policy["evidence_ids"] == [str(feedback.id)]
    assert active.policy["topics"]["agent-memory"] == 0.6


@pytest.mark.asyncio
async def test_deep_dive_creates_followup_run_without_profile_change() -> None:
    user_id = f"deep-dive-{uuid4()}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        cluster = EventClusterRow(
            topic="agents", title="Agent update", item_ids=[], fingerprint=uuid4().hex,
        )
        session.add(cluster)
        await session.flush()
        run = ResearchRunRow(
            user_id=user_id, cluster_id=cluster.id, objective="Original research",
            status="completed", trace_id=f"trace-{uuid4()}", usage_json={},
        )
        session.add(run)
        await session.flush()
        digest = DigestRow(
            run_id=run.id, user_id=user_id, output_type="digest",
            title="Agent update", content="Summary",
        )
        session.add(digest)
        await session.commit()
        digest_id = digest.id

    app = create_app(settings())
    app.dependency_overrides[get_current_user_id] = lambda: user_id
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/feedback", json={
            "digest_id": str(digest_id), "kind": "deep_dive"
        })

    assert response.status_code == 201
    payload = response.json()
    assert payload["candidate_version"] is None
    assert payload["followup_run_id"] is not None
    async with factory() as session:
        followup = await session.get(ResearchRunRow, payload["followup_run_id"])
        policies = (
            await session.execute(select(PolicyVersionRow).where(
                PolicyVersionRow.user_id == user_id
            ))
        ).scalars().all()
        feedback = await session.get(FeedbackRow, payload["feedback_id"])
        audit = (
            await session.execute(select(RuntimeEventRow).where(
                RuntimeEventRow.run_id == followup.id,
                RuntimeEventRow.event_type == "deep_dive_queued",
            ))
        ).scalar_one()

    assert followup is not None and followup.status == "queued"
    assert followup.cluster_id == cluster.id
    assert policies == []
    assert feedback is not None
    assert feedback.payload["followup_run_id"] == str(followup.id)
    assert audit.payload["feedback_id"] == str(feedback.id)
    assert audit.payload["parent_run_id"] == str(run.id)


@pytest.mark.asyncio
async def test_feedback_api_requires_authenticated_user_context() -> None:
    app = create_app(settings())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/feedback", json={
            "user_id": "spoofed-user", "kind": "irrelevant", "topic": "agents"
        })

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_non_deep_feedback_cannot_reference_another_users_digest() -> None:
    owner = f"owner-{uuid4()}"
    attacker = f"attacker-{uuid4()}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        run = ResearchRunRow(
            user_id=owner, cluster_id=None, objective="Owner research", status="completed",
            trace_id=f"trace-{uuid4()}", usage_json={},
        )
        session.add(run)
        await session.flush()
        digest = DigestRow(
            run_id=run.id, user_id=owner, output_type="digest", title="Private", content="Body"
        )
        session.add(digest)
        await session.commit()

    app = create_app(settings())
    app.dependency_overrides[get_current_user_id] = lambda: attacker
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/feedback", json={
            "digest_id": str(digest.id), "kind": "irrelevant", "topic": "agents"
        })

    assert response.status_code == 404
    async with factory() as session:
        rows = (
            await session.execute(select(FeedbackRow).where(FeedbackRow.user_id == attacker))
        ).scalars().all()
    assert rows == []

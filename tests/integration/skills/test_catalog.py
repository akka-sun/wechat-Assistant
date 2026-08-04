import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import select

from insightflow.db.session import create_session_factory
from insightflow.db.tables import RuntimeEventRow, SkillRow, SkillVersionRow
from insightflow.skills.catalog import SkillCatalog, SkillNotFound
from insightflow.skills.parser import parse_skill
from insightflow.skills.repository import SkillRepository

VALID_SKILL = """---
name: evidence-first-research
description: Verify important claims against stored and web evidence.
triggers: [verify claims, research evidence]
required_tools: [search_items, search_web]
---
## Procedure
Search stored items first, then search the web when evidence is missing.

## Pitfalls
Do not present an unsupported claim as verified.

## Verification
Every important claim has at least one evidence identifier.
"""


@pytest.mark.asyncio
async def test_catalog_lists_metadata_then_progressively_loads_active_body() -> None:
    suffix = uuid4().hex[:8]
    active_name = f"evidence-first-{suffix}"
    candidate_name = f"candidate-{suffix}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        candidate_doc = parse_skill(VALID_SKILL.replace("evidence-first-research", candidate_name))
        await repository.create_bootstrap_candidate(candidate_doc)
        active_doc = parse_skill(VALID_SKILL.replace("evidence-first-research", active_name))
        candidate = await repository.create_bootstrap_candidate(active_doc)
        skill_row = await session.get(SkillRow, candidate.id)
        assert skill_row is not None
        skill_row.status = "active"
        skill_row.active_version = 1
        version_row = (
            await session.execute(
                select(SkillVersionRow).where(SkillVersionRow.skill_id == candidate.id)
            )
        ).scalar_one()
        version_row.status = "active"
        await session.commit()
        trace_id = f"skill-load-{uuid4()}"
        catalog = SkillCatalog(repository, trace_id=trace_id)

        index = await catalog.list_active()
        metadata = next(item for item in index if item.name == active_name)
        loaded = await catalog.load(active_name)
        event = (
            await session.execute(
                select(RuntimeEventRow).where(RuntimeEventRow.trace_id == trace_id)
            )
        ).scalar_one()
        version_row.document = version_row.document.replace(
            "Every important claim has at least one evidence identifier.",
            "<script>unsafe()</script>",
        )
        await session.commit()
        with pytest.raises(SkillNotFound):
            await SkillCatalog(repository, trace_id=f"corrupt-{uuid4()}").load(active_name)

    assert metadata.document is None
    assert metadata.triggers == ["verify claims", "research evidence"]
    assert loaded.document is not None and "## Procedure" in loaded.document
    assert event.event_type == "skill_loaded"
    assert event.payload == {"name": active_name, "version": 1}


@pytest.mark.asyncio
async def test_candidate_body_is_not_visible_to_agent() -> None:
    name = f"hidden-{uuid4().hex[:8]}"
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])
    async with factory() as session:
        repository = SkillRepository(session)
        await repository.create_bootstrap_candidate(parse_skill(VALID_SKILL.replace(
            "evidence-first-research", name
        )))
        catalog = SkillCatalog(repository, trace_id=f"hidden-load-{uuid4()}")

        assert all(item.name != name for item in await catalog.list_active())
        with pytest.raises(SkillNotFound):
            await catalog.load(name)


@pytest.mark.asyncio
async def test_concurrent_candidates_receive_distinct_versions() -> None:
    name = f"concurrent-{uuid4().hex[:8]}"
    document = parse_skill(VALID_SKILL.replace("evidence-first-research", name))
    factory = create_session_factory(os.environ["TEST_DATABASE_URL"])

    async def create() -> int:
        async with factory() as session:
            stored = await SkillRepository(session).create_bootstrap_candidate(document)
            return stored.version

    versions = await asyncio.gather(create(), create())

    assert sorted(versions) == [1, 2]

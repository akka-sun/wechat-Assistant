from typing import Any
from uuid import UUID

import pytest

from insightflow.skills.reflector import ReflectionInput, SkillReflector
from insightflow.skills.models import StoredSkill


SAFE_DOCUMENT = """---
name: evidence-first-research
description: Verify claims against evidence.
triggers: [verify claims]
required_tools: [search_items]
---
## Procedure
Search stored evidence before drafting claims.

## Pitfalls
Do not invent evidence identifiers.

## Verification
Every verified claim has evidence.
"""


class FakeReflectionModel:
    def __init__(self, output: dict[str, Any]) -> None:
        self.output = output
        self.received: dict[str, Any] | None = None

    async def propose(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.received = payload
        return self.output


class FakeCandidateStore:
    def __init__(self, rejected: bool = False) -> None:
        self.rejected = rejected
        self.saved = []

    async def is_rejected_hash(self, name: str, proposal_hash: str) -> bool:
        return self.rejected

    async def create_candidate(
        self, document, *, proposal_action=None, proposal_hash=None, proposal_reason=None
    ):
        self.saved.append(document)
        self.metadata = (proposal_action, proposal_hash, proposal_reason)
        return StoredSkill(
            id=UUID("00000000-0000-0000-0000-000000000001"),
            name=document.name,
            status="candidate",
            version=2,
        )


@pytest.mark.asyncio
async def test_reflector_sends_only_sanitized_summary_and_saves_safe_candidate() -> None:
    model = FakeReflectionModel({
        "action": "create", "skill_name": "evidence-first-research",
        "reason": "The evidence workflow succeeded repeatedly", "document": SAFE_DOCUMENT,
    })
    store = FakeCandidateStore()
    reflector = SkillReflector(model, store)

    proposal = await reflector.reflect(ReflectionInput(
        trajectory_summary="Used search_items and verified two claims.",
        existing_skill_summaries=["source-comparison: compare sources"],
    ))

    assert model.received == {
        "trajectory_summary": "Used search_items and verified two claims.",
        "existing_skill_summaries": ["source-comparison: compare sources"],
    }
    assert proposal.action == "create"
    assert proposal.candidate_version == 2
    assert store.saved[0].name == "evidence-first-research"
    assert store.metadata[0] == "create"


@pytest.mark.asyncio
async def test_reflector_suppresses_a_previously_rejected_proposal() -> None:
    model = FakeReflectionModel({
        "action": "patch", "skill_name": "evidence-first-research",
        "reason": "repeat", "document": SAFE_DOCUMENT,
    })
    store = FakeCandidateStore(rejected=True)

    proposal = await SkillReflector(model, store).reflect(ReflectionInput(
        trajectory_summary="summary", existing_skill_summaries=[]
    ))

    assert proposal.action == "none"
    assert proposal.suppressed is True
    assert store.saved == []


@pytest.mark.asyncio
async def test_reflector_rejects_unsafe_generated_skill_before_saving() -> None:
    unsafe = SAFE_DOCUMENT.replace("required_tools: [search_items]", "required_tools: [shell]")
    model = FakeReflectionModel({
        "action": "create", "skill_name": "evidence-first-research",
        "reason": "unsafe", "document": unsafe,
    })
    store = FakeCandidateStore()

    with pytest.raises(ValueError):
        await SkillReflector(model, store).reflect(ReflectionInput(
            trajectory_summary="summary", existing_skill_summaries=[]
        ))

    assert store.saved == []

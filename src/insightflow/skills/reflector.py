import hashlib
import json
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from insightflow.skills.models import SkillDocument, StoredSkill
from insightflow.skills.parser import parse_skill


class ReflectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trajectory_summary: str = Field(min_length=1, max_length=4_000)
    existing_skill_summaries: list[str] = Field(default_factory=list, max_length=100)


class ReflectionModelOutput(BaseModel):
    action: Literal["create", "patch", "none"]
    skill_name: str | None = None
    reason: str = Field(min_length=1, max_length=1_000)
    document: str | None = None

    @model_validator(mode="after")
    def require_candidate_fields(self) -> "ReflectionModelOutput":
        if self.action != "none" and (not self.skill_name or not self.document):
            raise ValueError("create and patch proposals require skill_name and document")
        return self


class SkillProposal(BaseModel):
    action: Literal["create", "patch", "none"]
    skill_name: str | None = None
    reason: str
    document: SkillDocument | None = None
    proposal_hash: str | None = None
    candidate_id: UUID | None = None
    candidate_version: int | None = None
    suppressed: bool = False


class ReflectionModel(Protocol):
    async def propose(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class CandidateStore(Protocol):
    async def is_rejected_hash(self, name: str, proposal_hash: str) -> bool: ...

    async def create_candidate(
        self,
        document: SkillDocument,
        *,
        proposal_action: str | None = None,
        proposal_hash: str | None = None,
        proposal_reason: str | None = None,
    ) -> StoredSkill: ...


def _proposal_hash(action: str, name: str, document: SkillDocument) -> str:
    normalized = document.to_markdown().replace("\r\n", "\n").strip()
    payload = json.dumps([action, name, normalized], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SkillReflector:
    def __init__(self, model: ReflectionModel, store: CandidateStore) -> None:
        self._model = model
        self._store = store

    async def reflect(self, reflection_input: ReflectionInput) -> SkillProposal:
        raw = await self._model.propose(reflection_input.model_dump())
        output = ReflectionModelOutput.model_validate(raw)
        if output.action == "none":
            return SkillProposal(action="none", reason=output.reason)

        assert output.document is not None and output.skill_name is not None
        document = parse_skill(output.document)
        if document.name != output.skill_name:
            raise ValueError("proposal skill_name must match document name")
        proposal_hash = _proposal_hash(output.action, output.skill_name, document)
        if await self._store.is_rejected_hash(output.skill_name, proposal_hash):
            return SkillProposal(
                action="none", skill_name=output.skill_name, reason=output.reason,
                proposal_hash=proposal_hash, suppressed=True,
            )
        candidate = await self._store.create_candidate(
            document,
            proposal_action=output.action,
            proposal_hash=proposal_hash,
            proposal_reason=output.reason,
        )
        return SkillProposal(
            action=output.action, skill_name=output.skill_name, reason=output.reason,
            document=document, proposal_hash=proposal_hash, candidate_id=candidate.id,
            candidate_version=candidate.version,
        )

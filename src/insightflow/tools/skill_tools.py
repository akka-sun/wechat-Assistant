from typing import Protocol

from pydantic import BaseModel, Field

from insightflow.runtime.tools import ToolSpec
from insightflow.tools.models import SkillRecord


class ListSkillsInput(BaseModel):
    query: str | None = Field(default=None, max_length=500)


class LoadSkillInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class SkillToolPort(Protocol):
    async def list_skills(self) -> list[SkillRecord]: ...

    async def load_skill(self, name: str) -> SkillRecord: ...


def build_skill_tools(port: SkillToolPort) -> list[ToolSpec]:
    async def list_active(arguments: ListSkillsInput) -> list[dict]:
        records = await port.list_skills()
        query = (arguments.query or "").lower()
        return [
            {
                "name": record.name,
                "description": record.description,
                "triggers": record.triggers,
                "version": record.version,
            }
            for record in records
            if record.status == "active"
            and (not query or query in f"{record.name} {record.description}".lower())
        ]

    async def load_active(arguments: LoadSkillInput) -> dict:
        record = await port.load_skill(arguments.name)
        if record.status != "active":
            raise ValueError("skill is not active")
        return record.model_dump(mode="json")

    return [
        ToolSpec(
            name="list_skills",
            description="List active skill metadata without loading full skill documents.",
            input_model=ListSkillsInput,
            handler=list_active,
        ),
        ToolSpec(
            name="load_skill",
            description="Load one active skill document by exact name.",
            input_model=LoadSkillInput,
            handler=load_active,
        ),
    ]

import re
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

ALLOWED_SKILL_TOOLS = frozenset({
    "search_items",
    "search_web",
    "recall_memory",
    "save_candidate_memory",
    "list_skills",
    "load_skill",
})


class SkillDocument(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=128)
    description: str = Field(min_length=1, max_length=500)
    triggers: list[str] = Field(min_length=1)
    required_tools: list[str]
    procedure: str = Field(min_length=1)
    pitfalls: str = Field(min_length=1)
    verification: str = Field(min_length=1)

    @field_validator("required_tools")
    @classmethod
    def require_registered_tools(cls, tools: list[str]) -> list[str]:
        if not set(tools) <= ALLOWED_SKILL_TOOLS:
            raise ValueError("skill requests an unregistered tool")
        return tools

    @field_validator("description")
    @classmethod
    def reject_metadata_injection(cls, value: str) -> str:
        if "\n" in value or "\r" in value or "---" in value or any(
            marker in value for marker in ("`", "<", ">")
        ):
            raise ValueError("description must be safe single-line text")
        return value

    @field_validator("triggers")
    @classmethod
    def reject_trigger_injection(cls, values: list[str]) -> list[str]:
        if any(
            not value.strip()
            or any(marker in value for marker in ("\n", "\r", "---", "`", "<", ">", ","))
            for value in values
        ):
            raise ValueError("triggers must be safe single-line values")
        return values

    @field_validator("procedure", "pitfalls", "verification")
    @classmethod
    def reject_executable_body_markup(cls, value: str) -> str:
        if any(marker in value for marker in ("`", "<", ">")) or re.search(
            r"(?m)^#{1,6}\s+", value
        ):
            raise ValueError("skill sections may contain prose and lists, not code or headings")
        return value

    def to_markdown(self) -> str:
        triggers = ", ".join(self.triggers)
        tools = ", ".join(self.required_tools)
        return (
            f"---\nname: {self.name}\ndescription: {self.description}\n"
            f"triggers: [{triggers}]\nrequired_tools: [{tools}]\n---\n"
            f"## Procedure\n{self.procedure}\n\n"
            f"## Pitfalls\n{self.pitfalls}\n\n"
            f"## Verification\n{self.verification}\n"
        )


class StoredSkill(BaseModel):
    id: UUID
    name: str
    status: str
    version: int

from typing import Protocol

from pydantic import BaseModel, Field

from insightflow.runtime.tools import ToolSpec
from insightflow.tools.models import EvidenceRecord


class SearchWebInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)


class SearchWebPort(Protocol):
    async def search_web(self, query: str, limit: int) -> list[EvidenceRecord]: ...


def build_search_web_tool(port: SearchWebPort) -> ToolSpec:
    async def execute(arguments: SearchWebInput) -> list[dict]:
        records = await port.search_web(arguments.query, arguments.limit)
        return [EvidenceRecord.model_validate(item).model_dump(mode="json") for item in records]

    return ToolSpec(
        name="search_web",
        description="Search external sources and return normalized read-only evidence records.",
        input_model=SearchWebInput,
        handler=execute,
    )

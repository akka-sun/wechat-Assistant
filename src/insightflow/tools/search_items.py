from typing import Protocol

from pydantic import BaseModel, Field

from insightflow.runtime.tools import ToolSpec
from insightflow.tools.models import EvidenceRecord


class SearchItemsInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    topic: str | None = Field(default=None, max_length=256)
    limit: int = Field(default=10, ge=1, le=20)


class SearchItemsPort(Protocol):
    async def search_items(
        self,
        query: str,
        topic: str | None,
        limit: int,
    ) -> list[EvidenceRecord]: ...


def build_search_items_tool(port: SearchItemsPort) -> ToolSpec:
    async def execute(arguments: SearchItemsInput) -> list[dict]:
        records = await port.search_items(arguments.query, arguments.topic, arguments.limit)
        return [EvidenceRecord.model_validate(item).model_dump(mode="json") for item in records]

    return ToolSpec(
        name="search_items",
        description="Search normalized evidence already collected in InsightFlow.",
        input_model=SearchItemsInput,
        handler=execute,
    )

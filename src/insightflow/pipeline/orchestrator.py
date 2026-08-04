from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from insightflow.runtime.errors import MaxStepsExceeded, ModelTimeoutError


class PipelinePort(Protocol):
    async def collect(self) -> list[Any]: ...
    async def cached_items(self) -> list[Any]: ...
    async def normalize(self, items: list[Any]) -> list[Any]: ...
    async def upsert(self, items: list[Any]) -> list[Any]: ...
    async def cluster(self, items: list[Any]) -> Any: ...
    async def retrieve_context(self, cluster_id: UUID, user_id: str) -> Any: ...
    async def evidence(self, cluster_id: UUID) -> list[Any]: ...
    async def run_agent(self, cluster_id: UUID, user_id: str, context: Any) -> Any: ...
    async def fallback(self, evidence: list[Any], freshness: str) -> Any: ...
    async def validate(self, result: Any, evidence: list[Any]) -> Any: ...
    async def deliver(self, result: Any, cluster_id: UUID, user_id: str) -> Any: ...
    async def record_episode(self, result: Any, user_id: str) -> None: ...
    async def maybe_reflect(self, result: Any, user_id: str) -> None: ...


class OrchestrationOutcome(BaseModel):
    freshness: str
    result: Any
    delivery: Any


class ResearchOrchestrator:
    def __init__(self, pipeline: PipelinePort) -> None:
        self._pipeline = pipeline

    async def process(self, cluster_id: UUID, user_id: str) -> OrchestrationOutcome:
        freshness = "fresh"
        try:
            raw_items = await self._pipeline.collect()
        except Exception:
            raw_items = await self._pipeline.cached_items()
            freshness = "cached"
        normalized = await self._pipeline.normalize(raw_items)
        item_ids = await self._pipeline.upsert(normalized)
        await self._pipeline.cluster(item_ids)
        context = await self._pipeline.retrieve_context(cluster_id, user_id)
        evidence = await self._pipeline.evidence(cluster_id)
        try:
            result = await self._pipeline.run_agent(cluster_id, user_id, context)
        except (ModelTimeoutError, MaxStepsExceeded):
            result = await self._pipeline.fallback(evidence, freshness)
        result = await self._pipeline.validate(result, evidence)
        delivery = await self._pipeline.deliver(result, cluster_id, user_id)
        await self._pipeline.record_episode(result, user_id)
        await self._pipeline.maybe_reflect(result, user_id)
        return OrchestrationOutcome(freshness=freshness, result=result, delivery=delivery)

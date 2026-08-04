from uuid import UUID

import pytest

from insightflow.runtime.errors import ModelTimeoutError
from insightflow.pipeline.orchestrator import ResearchOrchestrator


class FakePipeline:
    def __init__(self, collector_fails=False, model_fails=False) -> None:
        self.calls = []
        self.collector_fails = collector_fails
        self.model_fails = model_fails

    async def collect(self):
        self.calls.append("collect")
        if self.collector_fails:
            raise RuntimeError("source unavailable")
        return ["raw"]

    async def cached_items(self):
        self.calls.append("cached")
        return ["cached-raw"]

    async def normalize(self, items):
        self.calls.append("normalize")
        return ["normalized"]

    async def upsert(self, items):
        self.calls.append("upsert")
        return ["item-1"]

    async def cluster(self, items):
        self.calls.append("cluster")
        return "clustered"

    async def retrieve_context(self, cluster_id, user_id):
        self.calls.append("context")
        return {"memory": []}

    async def evidence(self, cluster_id):
        self.calls.append("evidence")
        return ["verified-e1"]

    async def run_agent(self, cluster_id, user_id, context):
        self.calls.append("agent")
        if self.model_fails:
            raise ModelTimeoutError("timeout")
        return {"mode": "agent", "claims": ["verified-e1"]}
    async def fallback(self, evidence, freshness):
        self.calls.append("fallback")
        return {"mode": "fallback", "claims": evidence}

    async def validate(self, result, evidence):
        self.calls.append("validate")
        return result

    async def deliver(self, result, cluster_id, user_id):
        self.calls.append("deliver")
        return {"status": "sent"}

    async def record_episode(self, result, user_id):
        self.calls.append("episode")

    async def maybe_reflect(self, result, user_id):
        self.calls.append("reflect")


@pytest.mark.asyncio
async def test_orchestrator_runs_required_pipeline_order() -> None:
    pipeline = FakePipeline()
    outcome = await ResearchOrchestrator(pipeline).process(UUID(int=1), "u1")

    assert pipeline.calls == [
        "collect", "normalize", "upsert", "cluster", "context", "evidence", "agent",
        "validate", "deliver", "episode", "reflect",
    ]
    assert outcome.delivery["status"] == "sent"
    assert outcome.freshness == "fresh"


@pytest.mark.asyncio
async def test_collector_and_model_failures_use_cached_verified_fallback() -> None:
    pipeline = FakePipeline(collector_fails=True, model_fails=True)
    outcome = await ResearchOrchestrator(pipeline).process(UUID(int=1), "u1")

    assert outcome.freshness == "cached"
    assert outcome.result == {"mode": "fallback", "claims": ["verified-e1"]}
    assert pipeline.calls[:4] == ["collect", "cached", "normalize", "upsert"]
    assert pipeline.calls.index("fallback") < pipeline.calls.index("validate")

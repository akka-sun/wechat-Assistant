from datetime import UTC, datetime
from uuid import uuid4

import pytest

from insightflow.domain.models import AgentResult, Claim
from insightflow.pipeline.research import ResearchService
from insightflow.tools.models import EvidenceRecord


class EvidencePort:
    def __init__(self) -> None:
        self.research_finished = False

    async def evidence_for_cluster(self, cluster_id):
        if not self.research_finished:
            return []
        return [
            EvidenceRecord(
                id="ev-web",
                url="https://official.example/release",
                excerpt="Official release notes",
                published_at=datetime(2026, 8, 4, tzinfo=UTC),
                source_kind="official",
            )
        ]


class Runtime:
    def __init__(self, evidence_port: EvidencePort) -> None:
        self._evidence_port = evidence_port

    async def run(self, request):
        self._evidence_port.research_finished = True
        return AgentResult(
            title="Confirmed",
            summary="New evidence discovered during the run",
            output_type="alert",
            claims=[
                Claim(
                    text="released",
                    confidence=0.9,
                    verified=True,
                    evidence_ids=["ev-web"],
                )
            ],
        )


@pytest.mark.asyncio
async def test_research_service_validates_evidence_discovered_during_run() -> None:
    evidence_port = EvidencePort()
    service = ResearchService(Runtime(evidence_port), evidence_port)

    result = await service.run(uuid4(), "user-1")

    assert result.output_type == "alert"
    assert result.claims[0].evidence_ids == ["ev-web"]

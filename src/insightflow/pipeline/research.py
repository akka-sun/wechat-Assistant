from typing import Protocol
from uuid import UUID, uuid4

from insightflow.domain.models import AgentRequest, AgentResult
from insightflow.pipeline.validate_output import validate_evidence_bound_result
from insightflow.runtime.loop import AgentRuntime
from insightflow.tools.models import EvidenceRecord


class ClusterEvidencePort(Protocol):
    async def evidence_for_cluster(self, cluster_id: UUID) -> list[EvidenceRecord]: ...


class ResearchService:
    def __init__(self, runtime: AgentRuntime, evidence_port: ClusterEvidencePort) -> None:
        self._runtime = runtime
        self._evidence_port = evidence_port

    async def run(self, cluster_id: UUID, user_id: str) -> AgentResult:
        request = AgentRequest(
            run_id=str(uuid4()),
            user_id=user_id,
            objective=(
                f"Research event cluster {cluster_id}. Produce evidence-bound claims and cite "
                "only evidence IDs returned by the research tools."
            ),
        )
        result = await self._runtime.run(request)
        evidence = await self._evidence_port.evidence_for_cluster(cluster_id)
        return validate_evidence_bound_result(result, evidence)

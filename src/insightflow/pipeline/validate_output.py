from insightflow.domain.models import AgentResult
from insightflow.tools.models import EvidenceRecord


class UnknownEvidenceError(ValueError):
    pass


def validate_evidence_bound_result(
    result: AgentResult,
    evidence: list[EvidenceRecord],
) -> AgentResult:
    evidence_ids = {record.id for record in evidence}
    claimed_ids = {identifier for claim in result.claims for identifier in claim.evidence_ids}
    unknown = sorted(claimed_ids - evidence_ids)
    if unknown:
        raise UnknownEvidenceError(f"Unknown evidence IDs: {', '.join(unknown)}")

    if result.output_type != "alert":
        return result

    all_verified = bool(result.claims) and all(claim.verified for claim in result.claims)
    overall_confidence = (
        sum(claim.confidence for claim in result.claims) / len(result.claims)
        if result.claims
        else 0.0
    )
    has_official_source = any(record.source_kind == "official" for record in evidence)
    if all_verified and overall_confidence >= 0.75 and has_official_source:
        return result

    marker = "待确认：当前证据尚未满足告警发布条件。"
    summary = result.summary if marker in result.summary else f"{result.summary}\n\n{marker}"
    return result.model_copy(update={"output_type": "digest", "summary": summary})

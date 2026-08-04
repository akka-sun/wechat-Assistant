from collections.abc import Collection, Sequence
from dataclasses import field

from pydantic.dataclasses import dataclass


@dataclass(frozen=True)
class ClaimScore:
    claim_id: str
    cited_evidence_ids: set[str] = field(default_factory=set)
    supporting_evidence_ids: set[str] = field(default_factory=set)


def _at_k(predicted: Sequence[str], k: int) -> list[str]:
    if k < 1:
        raise ValueError("k must be positive")
    return list(predicted[:k])


def precision_at_k(predicted: Sequence[str], relevant: Collection[str], k: int) -> float:
    selected = _at_k(predicted, k)
    if not selected:
        return 0.0
    return len(set(selected).intersection(relevant)) / len(selected)


def recall_at_k(predicted: Sequence[str], relevant: Collection[str], k: int) -> float:
    selected = _at_k(predicted, k)
    if not relevant:
        return 1.0
    return len(set(selected).intersection(relevant)) / len(set(relevant))


def groundedness(claims: Sequence[ClaimScore]) -> float:
    if not claims:
        return 1.0
    supported = sum(
        bool(claim.cited_evidence_ids & claim.supporting_evidence_ids) for claim in claims
    )
    return supported / len(claims)


def citation_correctness(claims: Sequence[ClaimScore]) -> float:
    cited = [evidence_id for claim in claims for evidence_id in claim.cited_evidence_ids]
    if not cited:
        return 1.0 if not claims else 0.0
    correct = sum(
        evidence_id in claim.supporting_evidence_ids
        for claim in claims
        for evidence_id in claim.cited_evidence_ids
    )
    return correct / len(cited)


def citation_completeness(
    claims: Sequence[ClaimScore], required_claim_evidence: dict[str, set[str]]
) -> float:
    required_count = sum(len(evidence_ids) for evidence_ids in required_claim_evidence.values())
    if not required_count:
        return 1.0
    by_id = {claim.claim_id: claim for claim in claims}
    covered = sum(
        len(by_id[claim_id].cited_evidence_ids.intersection(evidence_ids))
        for claim_id, evidence_ids in required_claim_evidence.items()
        if claim_id in by_id
    )
    return covered / required_count


def duplicate_rate(keys: Sequence[str]) -> float:
    if not keys:
        return 0.0
    return (len(keys) - len(set(keys))) / len(keys)


def memory_recall(recalled: Sequence[str], relevant: Collection[str]) -> float:
    return recall_at_k(recalled, relevant, max(1, len(recalled)))


def memory_precision(recalled: Sequence[str], relevant: Collection[str]) -> float:
    return precision_at_k(recalled, relevant, max(1, len(recalled)))


def skill_retrieval_precision(retrieved: Sequence[str], relevant: Collection[str]) -> float:
    return precision_at_k(retrieved, relevant, max(1, len(retrieved)))


def _rate(numerator: int, denominator: int) -> float:
    if numerator < 0 or denominator < 0:
        raise ValueError("rate counts cannot be negative")
    if denominator == 0:
        return 0.0
    return min(numerator / denominator, 1.0)


def adoption_rate(activated_candidates: int, proposed_candidates: int) -> float:
    return _rate(activated_candidates, proposed_candidates)


def regression_rate(regressed_versions: int, activated_versions: int) -> float:
    return _rate(regressed_versions, activated_versions)

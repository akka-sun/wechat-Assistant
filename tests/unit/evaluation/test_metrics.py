import pytest

from insightflow.evaluation.metrics import (
    ClaimScore,
    adoption_rate,
    citation_completeness,
    citation_correctness,
    duplicate_rate,
    groundedness,
    memory_precision,
    memory_recall,
    precision_at_k,
    recall_at_k,
    regression_rate,
    skill_retrieval_precision,
)


def test_precision_and_recall_at_k() -> None:
    predicted = ["e1", "e2", "e3"]
    relevant = {"e1", "e3", "e4", "e5"}

    assert precision_at_k(predicted, relevant, 3) == pytest.approx(2 / 3)
    assert recall_at_k(predicted, relevant, 3) == pytest.approx(1 / 2)


def test_precision_does_not_count_a_duplicate_true_positive_twice() -> None:
    assert precision_at_k(["e1", "e1", "noise"], {"e1"}, 3) == pytest.approx(1 / 3)


def test_metrics_handle_empty_denominators() -> None:
    assert precision_at_k([], {"e1"}, 3) == 0.0
    assert recall_at_k(["e1"], set(), 3) == 1.0
    assert duplicate_rate([]) == 0.0


def test_groundedness_counts_supported_claims() -> None:
    claims = [
        ClaimScore("supported", cited_evidence_ids={"e1"}, supporting_evidence_ids={"e1"}),
        ClaimScore("unsupported", cited_evidence_ids={"e2"}, supporting_evidence_ids=set()),
    ]

    assert groundedness(claims) == 0.5
    assert citation_correctness(claims) == 0.5


def test_citation_completeness_counts_required_claim_evidence() -> None:
    claims = [
        ClaimScore("c1", cited_evidence_ids={"e1"}, supporting_evidence_ids={"e1"}),
        ClaimScore("c2", cited_evidence_ids=set(), supporting_evidence_ids={"e2"}),
    ]

    assert citation_completeness(claims, {"c1": {"e1"}, "c2": {"e2"}}) == 0.5


def test_citation_completeness_measures_required_evidence_coverage() -> None:
    claims = [ClaimScore("c1", cited_evidence_ids={"e1"}, supporting_evidence_ids={"e1"})]

    assert citation_completeness(claims, {"c1": {"e1", "e2"}}) == 0.5


def test_duplicate_and_learning_metrics() -> None:
    assert duplicate_rate(["e1", "e1", "e2", "e2"]) == 0.5
    assert memory_recall(["m1", "m3"], {"m1", "m2"}) == 0.5
    assert memory_precision(["m1", "m3"], {"m1", "m2"}) == 0.5
    assert skill_retrieval_precision(["s1", "s2"], {"s2"}) == 0.5
    assert adoption_rate(3, 4) == 0.75
    assert regression_rate(1, 5) == 0.2


def test_k_must_be_positive() -> None:
    with pytest.raises(ValueError, match="k"):
        precision_at_k(["e1"], {"e1"}, 0)

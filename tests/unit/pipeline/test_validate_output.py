from datetime import UTC, datetime

import pytest

from insightflow.domain.models import AgentResult, Claim
from insightflow.pipeline.validate_output import (
    UnknownEvidenceError,
    validate_evidence_bound_result,
)
from insightflow.tools.models import EvidenceRecord


def evidence(*, identifier: str = "ev-1", official: bool = True) -> EvidenceRecord:
    return EvidenceRecord(
        id=identifier,
        url="https://example.com/source",
        excerpt="Release notes confirm the change.",
        published_at=datetime(2026, 8, 4, tzinfo=UTC),
        source_kind="official" if official else "rss",
    )


def test_verified_claim_with_unknown_evidence_is_rejected() -> None:
    result = AgentResult(
        title="Update",
        summary="Breaking change",
        output_type="alert",
        claims=[
            Claim(
                text="breaking change",
                confidence=0.9,
                verified=True,
                evidence_ids=["missing"],
            )
        ],
    )

    with pytest.raises(UnknownEvidenceError, match="missing"):
        validate_evidence_bound_result(result, evidence=[])


@pytest.mark.parametrize(
    "result,evidence_records",
    [
        (
            AgentResult(
                title="Low confidence",
                summary="Possibly changed",
                output_type="alert",
                claims=[
                    Claim(
                        text="possible",
                        confidence=0.6,
                        verified=True,
                        evidence_ids=["ev-1"],
                    )
                ],
            ),
            [evidence()],
        ),
        (
            AgentResult(
                title="No official source",
                summary="Reported change",
                output_type="alert",
                claims=[
                    Claim(
                        text="reported",
                        confidence=0.9,
                        verified=True,
                        evidence_ids=["ev-1"],
                    )
                ],
            ),
            [evidence(official=False)],
        ),
        (
            AgentResult(
                title="Unverified",
                summary="Unverified change",
                output_type="alert",
                claims=[Claim(text="change", confidence=0.9, verified=False)],
            ),
            [evidence()],
        ),
    ],
)
def test_unqualified_alert_is_downgraded_to_digest(
    result: AgentResult,
    evidence_records: list[EvidenceRecord],
) -> None:
    validated = validate_evidence_bound_result(result, evidence_records)

    assert validated.output_type == "digest"
    assert "待确认" in validated.summary


def test_verified_high_confidence_official_alert_is_preserved() -> None:
    result = AgentResult(
        title="Confirmed update",
        summary="Officially confirmed",
        output_type="alert",
        claims=[
            Claim(
                text="confirmed",
                confidence=0.9,
                verified=True,
                evidence_ids=["ev-1"],
            )
        ],
    )

    validated = validate_evidence_bound_result(result, [evidence()])

    assert validated == result

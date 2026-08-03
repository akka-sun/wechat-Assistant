from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from insightflow.domain.models import Claim, Evidence, SubscriptionCreate


def test_verified_claim_requires_evidence() -> None:
    with pytest.raises(ValidationError, match="evidence_ids"):
        Claim(text="A released v2", confidence=0.9, verified=True, evidence_ids=[])


def test_unverified_claim_may_have_no_evidence() -> None:
    claim = Claim(text="A may release v2", confidence=0.4)

    assert claim.verified is False
    assert claim.evidence_ids == []


def test_evidence_rejects_non_http_url() -> None:
    with pytest.raises(ValidationError, match="url"):
        Evidence(
            id="e1",
            url="file:///tmp/a",
            excerpt="local file",
            published_at=datetime.now(UTC),
        )


def test_subscription_rejects_unknown_source() -> None:
    with pytest.raises(ValidationError, match="sources"):
        SubscriptionCreate(
            user_id="u1",
            topics=["agent memory"],
            sources=["browser"],
            digest_cron="0 9 * * *",
            alert_threshold=0.75,
        )


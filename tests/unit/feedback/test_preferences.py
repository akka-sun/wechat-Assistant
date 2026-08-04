from uuid import UUID

import pytest

from insightflow.feedback.models import FeedbackSignal, PreferenceProfile
from insightflow.feedback.preferences import PreferenceLearner


@pytest.mark.parametrize(
    ("kind", "start", "expected"),
    [("useful", 0.6, 0.7), ("useful", 0.95, 1.0), ("irrelevant", 0.6, 0.5),
     ("irrelevant", 0.05, 0.0)],
)
def test_topic_feedback_creates_bounded_candidate_without_mutating_profile(
    kind: str, start: float, expected: float
) -> None:
    profile = PreferenceProfile(user_id="u1", version=3, topics={"model_training": start})
    feedback = FeedbackSignal(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        kind=kind,
        topic="model_training",
    )

    candidate = PreferenceLearner().propose(profile, feedback)

    assert candidate.topics["model_training"] == expected
    assert profile.topics["model_training"] == start
    assert candidate.base_version == 3
    assert candidate.evidence_ids == [str(feedback.id)]


@pytest.mark.parametrize(("start", "expected"), [(0.7, 0.55), (0.1, 0.0)])
def test_less_from_source_decreases_source_weight_with_clamping(
    start: float, expected: float
) -> None:
    profile = PreferenceProfile(user_id="u1", version=1, sources={"marketing-blog": start})
    feedback = FeedbackSignal(
        id=UUID("00000000-0000-0000-0000-000000000002"),
        kind="less_from_source",
        source="marketing-blog",
    )

    candidate = PreferenceLearner().propose(profile, feedback)

    assert candidate.sources["marketing-blog"] == expected
    assert profile.sources["marketing-blog"] == start


def test_deep_dive_does_not_create_a_preference_candidate() -> None:
    profile = PreferenceProfile(user_id="u1", version=1, topics={"agents": 0.5})
    feedback = FeedbackSignal(
        id=UUID("00000000-0000-0000-0000-000000000003"), kind="deep_dive"
    )

    assert PreferenceLearner().propose(profile, feedback) is None

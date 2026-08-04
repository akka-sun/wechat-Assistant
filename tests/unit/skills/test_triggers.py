import pytest

from insightflow.skills.triggers import FeedbackHistory, RunSignals, should_reflect


@pytest.mark.parametrize(
    ("tool_calls", "recovered", "corrected", "positive_streak", "expected"),
    [
        (4, False, False, 0, True),
        (1, True, False, 0, True),
        (1, False, True, 0, True),
        (1, False, False, 2, True),
        (3, False, False, 1, False),
    ],
)
def test_reflection_trigger_matrix(
    tool_calls: int, recovered: bool, corrected: bool, positive_streak: int, expected: bool
) -> None:
    run = RunSignals(
        tool_calls=tool_calls,
        recovered_from_failure=recovered,
        user_corrected=corrected,
    )

    assert should_reflect(run, FeedbackHistory(positive_streak=positive_streak)) is expected

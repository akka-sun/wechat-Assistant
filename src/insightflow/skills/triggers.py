from pydantic import BaseModel, Field


class RunSignals(BaseModel):
    tool_calls: int = Field(ge=0)
    recovered_from_failure: bool = False
    user_corrected: bool = False


class FeedbackHistory(BaseModel):
    positive_streak: int = Field(default=0, ge=0)


def should_reflect(run: RunSignals, feedback_history: FeedbackHistory) -> bool:
    return (
        run.tool_calls >= 4
        or run.recovered_from_failure
        or run.user_corrected
        or feedback_history.positive_streak >= 2
    )

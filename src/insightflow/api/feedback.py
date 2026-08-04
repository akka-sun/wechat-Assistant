from collections.abc import AsyncIterator
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, status

from insightflow.feedback.models import FeedbackCommand, FeedbackOutcome, FeedbackRequest
from insightflow.feedback.service import (
    DigestNotFound,
    FeedbackService,
    PreferenceVersionConflict,
)

router = APIRouter(prefix="/feedback", tags=["feedback"])


class FeedbackServiceProtocol(Protocol):
    async def record(self, command: FeedbackCommand) -> FeedbackOutcome: ...


async def get_feedback_service(request: Request) -> AsyncIterator[FeedbackService]:
    factory = request.app.state.session_factory
    async with factory() as session:
        yield FeedbackService(session)


ServiceDependency = Annotated[FeedbackServiceProtocol, Depends(get_feedback_service)]


async def get_current_user_id(request: Request) -> str:
    user_id = getattr(request.state, "user_id", None)
    if not isinstance(user_id, str) or not user_id:
        raise HTTPException(status_code=401, detail="authenticated user required")
    return user_id


CurrentUserDependency = Annotated[str, Depends(get_current_user_id)]


@router.post("", response_model=FeedbackOutcome, status_code=status.HTTP_201_CREATED)
async def record_feedback(
    request_body: FeedbackRequest,
    service: ServiceDependency,
    user_id: CurrentUserDependency,
) -> FeedbackOutcome:
    try:
        return await service.record(request_body.to_command(user_id))
    except DigestNotFound as exc:
        raise HTTPException(status_code=404, detail="digest not found") from exc
    except PreferenceVersionConflict as exc:
        raise HTTPException(status_code=409, detail="preference version conflict") from exc

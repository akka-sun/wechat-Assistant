import hashlib
import hmac
import time
from collections.abc import AsyncIterator
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import SkillVersionRow
from insightflow.delivery.wecom import (
    CallbackCommand,
    FeedbackCallbackCommand,
    InvalidCallbackCommand,
    parse_callback_command,
)
from insightflow.feedback.models import FeedbackCommand
from insightflow.feedback.service import DigestNotFound, FeedbackService
from insightflow.skills.evaluator import ReplayLimits, SkillEvaluator
from insightflow.skills.lifecycle import (
    ApprovalRequired,
    EvaluationRejected,
    SkillLifecycle,
)
from insightflow.skills.models import StoredSkill

router = APIRouter(prefix="/wecom", tags=["wecom"])


class WeComCallbackRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1_000)


class WeComPermissionDenied(PermissionError):
    pass


class WeComCommandServiceProtocol(Protocol):
    async def execute(self, user_id: str, command: CallbackCommand) -> dict: ...


class WeComCommandService:
    def __init__(self, session: AsyncSession, admin_user_ids: set[str]) -> None:
        self._session = session
        self._admin_user_ids = admin_user_ids

    async def execute(self, user_id: str, command: CallbackCommand) -> dict:
        if isinstance(command, FeedbackCallbackCommand):
            outcome = await FeedbackService(self._session).record(FeedbackCommand(
                user_id=user_id,
                digest_id=command.digest_id,
                kind=command.kind,
                topic=command.topic,
                source=command.source,
            ))
            return {"status": "accepted", **outcome.model_dump(mode="json")}
        if user_id not in self._admin_user_ids:
            raise WeComPermissionDenied("skill approval requires an administrator")
        version = await self._session.get(SkillVersionRow, command.candidate_id)
        if version is None:
            raise KeyError(command.candidate_id)
        candidate = StoredSkill(
            id=version.skill_id,
            name="candidate",
            status=version.status,
            version=version.version,
        )
        lifecycle = SkillLifecycle(self._session, SkillEvaluator(ReplayLimits()))
        if command.action == "approve":
            await lifecycle.approve(candidate, human_approved=True)
        else:
            await lifecycle.reject(candidate, reason=f"Rejected by WeCom admin {user_id}")
        return {"status": command.action, "candidate_id": str(command.candidate_id)}


async def get_wecom_command_service(request: Request) -> AsyncIterator[WeComCommandService]:
    async with request.app.state.session_factory() as session:
        yield WeComCommandService(
            session,
            admin_user_ids=set(request.app.state.settings.wecom_admin_user_ids),
        )


CommandServiceDependency = Annotated[
    WeComCommandServiceProtocol, Depends(get_wecom_command_service)
]


async def get_verified_wecom_user(request: Request) -> str:
    secret = request.app.state.settings.wecom_callback_secret
    user_id = request.headers.get("x-wecom-user-id", "")
    timestamp = request.headers.get("x-wecom-timestamp", "")
    signature = request.headers.get("x-wecom-signature", "")
    try:
        timestamp_value = int(timestamp)
    except ValueError:
        timestamp_value = 0
    if (
        secret is None
        or not user_id
        or not signature
        or abs(int(time.time()) - timestamp_value) > 300
    ):
        raise HTTPException(status_code=401, detail="invalid callback signature")
    body = await request.body()
    message = b"\n".join([timestamp.encode(), user_id.encode(), body])
    expected = hmac.new(
        secret.get_secret_value().encode(), message, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=401, detail="invalid callback signature")
    return user_id


VerifiedWeComUser = Annotated[str, Depends(get_verified_wecom_user)]


@router.post("/callback")
async def handle_wecom_callback(
    body: WeComCallbackRequest,
    service: CommandServiceDependency,
    user_id: VerifiedWeComUser,
) -> dict:
    try:
        command = parse_callback_command(body.text)
        return await service.execute(user_id, command)
    except InvalidCallbackCommand as exc:
        raise HTTPException(status_code=422, detail="unsupported command") from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="invalid command arguments") from exc
    except WeComPermissionDenied as exc:
        raise HTTPException(status_code=403, detail="administrator required") from exc
    except (DigestNotFound, KeyError) as exc:
        raise HTTPException(status_code=404, detail="target not found") from exc
    except (ApprovalRequired, EvaluationRejected) as exc:
        raise HTTPException(status_code=409, detail="skill lifecycle conflict") from exc

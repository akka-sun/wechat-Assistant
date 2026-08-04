from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from insightflow.demo import LearningLoopSystem

router = APIRouter(prefix="/demo", tags=["demo"])


class ResearchRequest(BaseModel):
    user_id: str = Field(default="demo-user", min_length=1, max_length=128)
    objective: str = Field(min_length=1, max_length=500)


class FeedbackRequest(BaseModel):
    user_id: str = Field(default="demo-user", min_length=1, max_length=128)
    digest_id: UUID


class RunRequest(BaseModel):
    user_id: str = Field(default="demo-user", min_length=1, max_length=128)
    run_id: UUID


class CandidateRequest(BaseModel):
    user_id: str = Field(default="demo-user", min_length=1, max_length=128)
    candidate_id: UUID


@asynccontextmanager
async def _system(request: Request, user_id: str):
    async with request.app.state.session_factory() as session:
        yield LearningLoopSystem(session=session, redis=request.app.state.redis, user_id=user_id)


@router.post("/research")
async def research(command: ResearchRequest, request: Request):
    async with _system(request, command.user_id) as system:
        return await system.ingest_and_research(command.objective)


@router.post("/feedback")
async def feedback(command: FeedbackRequest, request: Request) -> dict[str, str]:
    async with _system(request, command.user_id) as system:
        await system.feedback(command.digest_id, "useful")
    return {"status": "recorded"}


@router.post("/reflect")
async def reflect(command: RunRequest, request: Request):
    async with _system(request, command.user_id) as system:
        return await system.reflect(command.run_id)


@router.post("/evaluate")
async def evaluate(command: CandidateRequest, request: Request):
    async with _system(request, command.user_id) as system:
        return await system.evaluate(command.candidate_id)


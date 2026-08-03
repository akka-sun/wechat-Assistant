from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from insightflow.db.repositories.subscriptions import (
    SubscriptionRepository,
    SubscriptionRepositoryProtocol,
)
from insightflow.domain.models import SubscriptionCreate, SubscriptionRead

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


async def get_subscription_repository(request: Request) -> AsyncIterator[SubscriptionRepository]:
    factory = request.app.state.session_factory
    async with factory() as session:
        yield SubscriptionRepository(session)


RepositoryDependency = Annotated[
    SubscriptionRepositoryProtocol, Depends(get_subscription_repository)
]


@router.post("", response_model=SubscriptionRead, status_code=status.HTTP_201_CREATED)
async def create_subscription(
    command: SubscriptionCreate, repository: RepositoryDependency
) -> SubscriptionRead | dict:
    return await repository.create(command)


@router.get("/{subscription_id}", response_model=SubscriptionRead)
async def get_subscription(
    subscription_id: str, repository: RepositoryDependency
) -> SubscriptionRead | dict:
    subscription = await repository.get(subscription_id)
    if subscription is None:
        raise HTTPException(status_code=404, detail="subscription not found")
    return subscription

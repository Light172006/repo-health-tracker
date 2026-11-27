from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.dependencies import get_github_client
from app.github.client import GitHubClient
from app.schemas import BulkSyncResponse, SnapshotResponse
from app.services.sync_service import SyncService

router = APIRouter(tags=["sync"])


@router.post(
    "/repos/{repo_id}/sync",
    response_model=SnapshotResponse,
    status_code=status.HTTP_201_CREATED,
)
async def sync_repo(
    repo_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    github_client: Annotated[GitHubClient, Depends(get_github_client)],
) -> SnapshotResponse:
    snapshot = await SyncService(session).sync_repo(repo_id, github_client)
    return SnapshotResponse.model_validate(snapshot)


@router.post(
    "/sync",
    response_model=BulkSyncResponse,
    status_code=status.HTTP_200_OK,
)
async def sync_all_repos(
    session: Annotated[AsyncSession, Depends(get_session)],
    github_client: Annotated[GitHubClient, Depends(get_github_client)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> BulkSyncResponse:
    return await SyncService(session).sync_all(
        github_client=github_client,
        concurrency=settings.sync_concurrency,
    )

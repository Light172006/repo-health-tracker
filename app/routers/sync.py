from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.dependencies import get_github_client
from app.github.client import GitHubClient
from app.schemas import SnapshotResponse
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

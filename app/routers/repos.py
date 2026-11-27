from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.schemas import (
    RepoDetailResponse,
    RepoListResponse,
    RepoResponse,
    SnapshotResponse,
)
from app.services.repo_service import RepoService

router = APIRouter(prefix="/repos", tags=["repos"])


@router.get("", response_model=RepoListResponse)
async def list_repos(
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RepoListResponse:
    items, total = await RepoService(session).list_repos(limit=limit, offset=offset)
    return RepoListResponse(
        items=[RepoResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{repo_id}", response_model=RepoDetailResponse)
async def get_repo(
    repo_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RepoDetailResponse:
    repo, latest_snapshot = await RepoService(session).get_repo(repo_id)
    repo_data = RepoResponse.model_validate(repo).model_dump()
    snapshot_data = (
        SnapshotResponse.model_validate(latest_snapshot) if latest_snapshot is not None else None
    )
    return RepoDetailResponse(**repo_data, latest_snapshot=snapshot_data)


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repo(
    repo_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    await RepoService(session).delete_repo(repo_id)

from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import RepoNotFound
from app.models import Repo, Snapshot
from app.repositories.repo_repository import RepoRepository


class RepoService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo_repo = RepoRepository(session)

    async def list_repos(self, limit: int, offset: int) -> tuple[list[Repo], int]:
        return await self.repo_repo.list_repos(limit=limit, offset=offset)

    async def get_repo(self, repo_id: int) -> tuple[Repo, Snapshot | None]:
        repo = await self.repo_repo.get_by_id(repo_id)
        if repo is None:
            raise RepoNotFound(f"Repository {repo_id} not found.")
        latest_snapshot = await self.repo_repo.get_latest_snapshot(repo_id)
        return repo, latest_snapshot

    async def delete_repo(self, repo_id: int) -> None:
        repo = await self.repo_repo.get_by_id(repo_id)
        if repo is None:
            raise RepoNotFound(f"Repository {repo_id} not found.")
        await self.repo_repo.delete(repo)
        await self.session.commit()

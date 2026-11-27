from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import RepoAlreadyTracked, RepoNotFound, RepoNotOnGitHub
from app.github.client import GitHubClient, GitHubNotFound
from app.models import Repo, Snapshot
from app.repositories.repo_repository import RepoRepository
from app.repositories.snapshot_repository import SnapshotRepository
from app.schemas import TrendResponse
from app.services.trend_service import calculate_trend


class RepoService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo_repo = RepoRepository(session)
        self.snapshot_repo = SnapshotRepository(session)

    async def register_repo(
        self, owner: str, name: str, github_client: GitHubClient
    ) -> Repo:
        try:
            gh_repo = await github_client.fetch_repo(owner, name)
        except GitHubNotFound as exc:
            raise RepoNotOnGitHub(
                f"Repository {owner}/{name} does not exist on GitHub."
            ) from exc

        existing = await self.repo_repo.get_by_github_id(gh_repo.id)
        if existing is None:
            existing = await self.repo_repo.get_by_owner_name_lower(
                gh_repo.owner.login, gh_repo.name
            )
        if existing is not None:
            raise RepoAlreadyTracked(
                f"Repository {gh_repo.owner.login}/{gh_repo.name} is already tracked."
            )

        try:
            repo = await self.repo_repo.create(
                github_id=gh_repo.id,
                owner=gh_repo.owner.login,
                name=gh_repo.name,
            )
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise RepoAlreadyTracked(
                f"Repository {gh_repo.owner.login}/{gh_repo.name} is already tracked."
            ) from exc
        return repo

    async def list_repos(self, limit: int, offset: int) -> tuple[list[Repo], int]:
        return await self.repo_repo.list_repos(limit=limit, offset=offset)

    async def get_repo(self, repo_id: int) -> tuple[Repo, Snapshot | None]:
        repo = await self.repo_repo.get_by_id(repo_id)
        if repo is None:
            raise RepoNotFound(f"Repository {repo_id} not found.")
        latest_snapshot = await self.snapshot_repo.get_latest_for_repo(repo_id)
        return repo, latest_snapshot

    async def delete_repo(self, repo_id: int) -> None:
        repo = await self.repo_repo.get_by_id(repo_id)
        if repo is None:
            raise RepoNotFound(f"Repository {repo_id} not found.")
        await self.repo_repo.delete(repo)
        await self.session.commit()

    async def get_trend(self, repo_id: int, days: int) -> TrendResponse:
        repo = await self.repo_repo.get_by_id(repo_id)
        if repo is None:
            raise RepoNotFound(f"Repository {repo_id} not found.")
        now = datetime.now(UTC)
        since = now - timedelta(days=days)
        snapshots = await self.snapshot_repo.get_in_window(repo_id, since)
        return calculate_trend(snapshots, days=days, now=now)

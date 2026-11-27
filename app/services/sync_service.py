from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import RepoNotFound, RepoNotOnGitHub
from app.github.client import GitHubClient, GitHubNotFound
from app.models import Snapshot
from app.repositories.repo_repository import RepoRepository
from app.repositories.snapshot_repository import SnapshotRepository


class SyncService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo_repo = RepoRepository(session)
        self.snapshot_repo = SnapshotRepository(session)

    async def sync_repo(self, repo_id: int, github_client: GitHubClient) -> Snapshot:
        repo = await self.repo_repo.get_by_id(repo_id)
        if repo is None:
            raise RepoNotFound(f"Repository {repo_id} not found.")

        try:
            stats = await github_client.fetch_stats(repo.owner, repo.name)
        except GitHubNotFound as exc:
            raise RepoNotOnGitHub(
                f"Repository {repo.owner}/{repo.name} does not exist on GitHub."
            ) from exc

        snapshot = await self.snapshot_repo.create(
            repo_id=repo.id,
            stars=stats.stars,
            forks=stats.forks,
            open_issues=stats.open_issues,
            open_prs=stats.open_prs,
            last_push_at=stats.last_push_at,
        )
        repo.owner = stats.owner
        repo.name = stats.name
        repo.last_synced_at = snapshot.taken_at
        await self.session.commit()
        return snapshot

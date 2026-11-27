import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import RepoNotFound, RepoNotOnGitHub
from app.github.client import GitHubClient, GitHubError, GitHubNotFound, GitHubRepoStats
from app.models import Repo, Snapshot
from app.repositories.repo_repository import RepoRepository
from app.repositories.snapshot_repository import SnapshotRepository
from app.repositories.sync_run_repository import SyncRunRepository
from app.schemas import BulkSyncRepoResult, BulkSyncResponse

logger = logging.getLogger(__name__)


class SyncService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo_repo = RepoRepository(session)
        self.snapshot_repo = SnapshotRepository(session)
        self.sync_run_repo = SyncRunRepository(session)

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

        snapshot = await self._record_snapshot(repo, stats)
        await self.session.commit()
        return snapshot

    async def sync_all(
        self, github_client: GitHubClient, concurrency: int
    ) -> BulkSyncResponse:
        repos = await self.repo_repo.list_all()
        sync_run = await self.sync_run_repo.create()
        semaphore = asyncio.Semaphore(concurrency)

        async def fetch_one(
            repo: Repo,
        ) -> tuple[Repo, GitHubRepoStats | None, GitHubError | None]:
            async with semaphore:
                try:
                    stats = await github_client.fetch_stats(repo.owner, repo.name)
                    return (repo, stats, None)
                except GitHubError as exc:
                    return (repo, None, exc)

        fetched = await asyncio.gather(*(fetch_one(repo) for repo in repos))

        results: list[BulkSyncRepoResult] = []
        repos_ok = 0
        repos_failed = 0

        # Sequential DB writes: AsyncSession is not safe for concurrent use across tasks.
        for repo, stats, err in fetched:
            if err is not None or stats is None:
                repos_failed += 1
                results.append(
                    BulkSyncRepoResult(
                        repo_id=repo.id,
                        owner=repo.owner,
                        name=repo.name,
                        status="failed",
                        error=str(err),
                    )
                )
            else:
                snapshot = await self._record_snapshot(repo, stats)
                repos_ok += 1
                results.append(
                    BulkSyncRepoResult(
                        repo_id=repo.id,
                        owner=repo.owner,
                        name=repo.name,
                        status="ok",
                        snapshot_id=snapshot.id,
                    )
                )

        await self.sync_run_repo.finish(
            sync_run, repos_ok=repos_ok, repos_failed=repos_failed
        )
        await self.session.commit()
        logger.info(
            "sync_run id=%d repos_ok=%d repos_failed=%d",
            sync_run.id,
            repos_ok,
            repos_failed,
        )
        return BulkSyncResponse(
            sync_run_id=sync_run.id,
            repos_ok=repos_ok,
            repos_failed=repos_failed,
            results=results,
        )

    async def _record_snapshot(self, repo: Repo, stats: GitHubRepoStats) -> Snapshot:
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
        return snapshot

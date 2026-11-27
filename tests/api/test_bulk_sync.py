import asyncio
from collections.abc import AsyncGenerator

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.config import Settings, get_settings
from app.db import get_session
from app.dependencies import get_github_client
from app.github.client import GitHubClient, GitHubRepoStats
from app.main import create_app
from app.models import Repo, Snapshot, SyncRun


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine(
        "postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
    )
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            if trans.is_active:
                await trans.rollback()
            await engine.dispose()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[httpx.AsyncClient, None]:
    app = create_app()
    gh_http = httpx.AsyncClient(base_url=GitHubClient.BASE_URL, follow_redirects=True)
    gh_client = GitHubClient(gh_http, retry_backoff_seconds=0)
    settings = Settings(
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
        SYNC_CONCURRENCY=2,
    )

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_github_client] = lambda: gh_client
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as async_client:
            yield async_client
    finally:
        await gh_http.aclose()


@respx.mock
async def test_bulk_sync_partial_failures_and_sync_run_audit(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_ok = Repo(github_id=8001, owner="octocat", name="good-repo")
    repo_rate = Repo(github_id=8002, owner="octocat", name="rate-repo")
    repo_down = Repo(github_id=8003, owner="octocat", name="down-repo")
    db_session.add_all([repo_ok, repo_rate, repo_down])
    await db_session.flush()

    respx.get("https://api.github.com/repos/octocat/good-repo").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 8001,
                "owner": {"login": "octocat"},
                "name": "good-repo",
                "stargazers_count": 50,
                "forks_count": 10,
                "open_issues_count": 3,
                "pushed_at": "2026-11-20T00:00:00Z",
            },
        )
    )
    respx.get("https://api.github.com/repos/octocat/good-repo/pulls").mock(
        return_value=httpx.Response(200, json=[{"id": 1}])
    )
    respx.get("https://api.github.com/repos/octocat/rate-repo").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "60"})
    )
    respx.get("https://api.github.com/repos/octocat/down-repo").mock(
        return_value=httpx.Response(503)
    )

    resp = await client.post("/sync")
    assert resp.status_code == 200
    body = resp.json()
    assert body["repos_ok"] == 1
    assert body["repos_failed"] == 2

    by_name = {item["name"]: item for item in body["results"]}
    assert by_name["good-repo"]["status"] == "ok"
    assert by_name["good-repo"]["snapshot_id"] is not None
    assert by_name["rate-repo"]["status"] == "failed"
    assert "rate limit" in by_name["rate-repo"]["error"].lower()
    assert by_name["down-repo"]["status"] == "failed"

    sync_run = (
        await db_session.execute(select(SyncRun).where(SyncRun.id == body["sync_run_id"]))
    ).scalar_one()
    assert sync_run.finished_at is not None
    assert sync_run.repos_ok == 1
    assert sync_run.repos_failed == 2

    snaps = (await db_session.execute(select(Snapshot))).scalars().all()
    assert len(snaps) == 1
    assert snaps[0].repo_id == repo_ok.id
    assert snaps[0].open_issues == 2
    assert snaps[0].open_prs == 1


async def test_bulk_sync_respects_concurrency_bound(db_session: AsyncSession) -> None:
    for idx in range(4):
        db_session.add(Repo(github_id=8100 + idx, owner="org", name=f"repo-{idx}"))
    await db_session.flush()

    app = create_app()
    active = 0
    max_active = 0

    class SlowFakeGitHubClient:
        async def fetch_stats(self, owner: str, name: str) -> GitHubRepoStats:
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.03)
            active -= 1
            return GitHubRepoStats(
                github_id=1,
                owner=owner,
                name=name,
                stars=10,
                forks=1,
                open_issues=0,
                open_prs=0,
                last_push_at=None,
            )

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_github_client] = lambda: SlowFakeGitHubClient()
    app.dependency_overrides[get_settings] = lambda: Settings(
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
        SYNC_CONCURRENCY=2,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.post("/sync")

    assert resp.status_code == 200
    assert resp.json()["repos_ok"] == 4
    assert max_active == 2


async def test_bulk_sync_empty_database(client: httpx.AsyncClient) -> None:
    resp = await client.post("/sync")
    assert resp.status_code == 200
    body = resp.json()
    assert body["repos_ok"] == 0
    assert body["repos_failed"] == 0
    assert body["results"] == []

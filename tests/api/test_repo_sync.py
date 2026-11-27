from collections.abc import AsyncGenerator

import httpx
import pytest
import respx
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import get_session
from app.dependencies import get_github_client
from app.github.client import GitHubClient
from app.main import create_app
from app.models import Repo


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

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_github_client] = lambda: gh_client

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as async_client:
            yield async_client
    finally:
        await gh_http.aclose()


@respx.mock
async def test_sync_repo_creates_snapshot_and_updates_last_synced(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo = Repo(github_id=7001, owner="Octocat", name="Hello-World")
    db_session.add(repo)
    await db_session.flush()

    respx.get("https://api.github.com/repos/Octocat/Hello-World").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 7001,
                "owner": {"login": "Octocat"},
                "name": "Hello-World",
                "stargazers_count": 300,
                "forks_count": 40,
                "open_issues_count": 15,
                "pushed_at": "2026-11-25T09:30:00Z",
            },
        )
    )
    respx.get(
        "https://api.github.com/repos/Octocat/Hello-World/pulls",
        params={"state": "open", "per_page": "1"},
    ).mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 1}],
            headers={
                "Link": '<https://api.github.com/repos/Octocat/Hello-World/pulls?state=open&per_page=1&page=5>; rel="last"'
            },
        )
    )

    resp = await client.post(f"/repos/{repo.id}/sync")
    assert resp.status_code == 201
    body = resp.json()
    assert body["repo_id"] == repo.id
    assert body["stars"] == 300
    assert body["forks"] == 40
    assert body["open_prs"] == 5
    # open_issues_count (15) - open_prs (5) = 10 issues-only
    assert body["open_issues"] == 10

    await db_session.refresh(repo)
    assert repo.last_synced_at is not None


async def test_sync_repo_not_tracked_returns_404(client: httpx.AsyncClient) -> None:
    resp = await client.post("/repos/999999/sync")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "repo_not_found"


@respx.mock
async def test_sync_repo_maps_github_errors(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo = Repo(github_id=7002, owner="octocat", name="err-repo")
    db_session.add(repo)
    await db_session.flush()

    respx.get("https://api.github.com/repos/octocat/err-repo").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "20"}),
            httpx.Response(502),
            httpx.Response(502),
            httpx.Response(200, json={"unexpected": "shape"}),
        ]
    )

    rate_resp = await client.post(f"/repos/{repo.id}/sync")
    assert rate_resp.status_code == 503
    assert rate_resp.headers["Retry-After"] == "20"
    assert rate_resp.json()["error"]["code"] == "github_rate_limited"

    unavail_resp = await client.post(f"/repos/{repo.id}/sync")
    assert unavail_resp.status_code == 502
    assert unavail_resp.json()["error"]["code"] == "github_unavailable"

    bad_resp = await client.post(f"/repos/{repo.id}/sync")
    assert bad_resp.status_code == 502
    assert bad_resp.json()["error"]["code"] == "github_bad_response"

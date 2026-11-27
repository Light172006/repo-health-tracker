from collections.abc import AsyncGenerator

import httpx
import pytest
import respx
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import get_session
from app.dependencies import get_github_client
from app.github.client import GitHubClient
from app.main import create_app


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


def _gh_repo_json(repo_id: int, owner: str, name: str) -> dict[str, object]:
    return {
        "id": repo_id,
        "owner": {"login": owner},
        "name": name,
        "stargazers_count": 100,
        "forks_count": 25,
        "open_issues_count": 4,
        "pushed_at": "2026-11-20T12:00:00Z",
    }


@respx.mock
async def test_create_repo_stores_canonical_casing(client: httpx.AsyncClient) -> None:
    respx.get("https://api.github.com/repos/octocat/hello-world").mock(
        return_value=httpx.Response(200, json=_gh_repo_json(1296269, "Octocat", "Hello-World"))
    )

    resp = await client.post("/repos", json={"owner": "octocat", "name": "hello-world"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["github_id"] == 1296269
    assert body["owner"] == "Octocat"
    assert body["name"] == "Hello-World"
    assert body["last_synced_at"] is None


@respx.mock
async def test_create_repo_duplicate_casing_and_renamed_github_id_return_409(
    client: httpx.AsyncClient,
) -> None:
    respx.get("https://api.github.com/repos/Octocat/Hello-World").mock(
        return_value=httpx.Response(200, json=_gh_repo_json(1296269, "Octocat", "Hello-World"))
    )
    respx.get("https://api.github.com/repos/octocat/hello-world").mock(
        return_value=httpx.Response(200, json=_gh_repo_json(1296269, "Octocat", "Hello-World"))
    )
    respx.get("https://api.github.com/repos/neworg/renamed-repo").mock(
        return_value=httpx.Response(200, json=_gh_repo_json(1296269, "neworg", "renamed-repo"))
    )

    first = await client.post("/repos", json={"owner": "Octocat", "name": "Hello-World"})
    assert first.status_code == 201

    dup_case = await client.post("/repos", json={"owner": "octocat", "name": "hello-world"})
    assert dup_case.status_code == 409
    assert dup_case.json()["error"]["code"] == "repo_already_tracked"

    dup_github_id = await client.post("/repos", json={"owner": "neworg", "name": "renamed-repo"})
    assert dup_github_id.status_code == 409
    assert dup_github_id.json()["error"]["code"] == "repo_already_tracked"


@respx.mock
async def test_create_repo_not_on_github_returns_404(client: httpx.AsyncClient) -> None:
    respx.get("https://api.github.com/repos/octocat/nope").mock(
        return_value=httpx.Response(404)
    )

    resp = await client.post("/repos", json={"owner": "octocat", "name": "nope"})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "github_repo_not_found"


async def test_create_repo_invalid_payload_returns_422(client: httpx.AsyncClient) -> None:
    resp = await client.post("/repos", json={"owner": "-invalid", "name": "repo"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


@respx.mock
async def test_create_repo_maps_github_errors(client: httpx.AsyncClient) -> None:
    respx.get("https://api.github.com/repos/octocat/limited").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "30"})
    )
    respx.get("https://api.github.com/repos/octocat/down").mock(
        return_value=httpx.Response(503)
    )

    limited_resp = await client.post("/repos", json={"owner": "octocat", "name": "limited"})
    assert limited_resp.status_code == 503
    assert limited_resp.headers["Retry-After"] == "30"
    assert limited_resp.json()["error"]["code"] == "github_rate_limited"

    down_resp = await client.post("/repos", json={"owner": "octocat", "name": "down"})
    assert down_resp.status_code == 502
    assert down_resp.json()["error"]["code"] == "github_unavailable"

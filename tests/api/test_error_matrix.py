from collections.abc import AsyncGenerator

import httpx
import pytest
import respx
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import get_session
from app.dependencies import get_github_client
from app.errors import ErrorResponse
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
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as async_client:
            yield async_client
    finally:
        await gh_http.aclose()


def _assert_error_shape(
    response: httpx.Response, expected_status: int, expected_code: str
) -> None:
    assert response.status_code == expected_status
    parsed = ErrorResponse.model_validate(response.json())
    assert parsed.error.code == expected_code
    assert parsed.error.message
    assert "Traceback" not in response.text


async def test_row1_validation_error_422(client: httpx.AsyncClient) -> None:
    resp = await client.post("/repos", json={"owner": "bad/owner", "name": "repo"})
    _assert_error_shape(resp, 422, "validation_error")


async def test_row2_repo_not_found_404(client: httpx.AsyncClient) -> None:
    resp = await client.get("/repos/999999")
    _assert_error_shape(resp, 404, "repo_not_found")


@respx.mock
async def test_row3_github_repo_not_found_404(client: httpx.AsyncClient) -> None:
    respx.get("https://api.github.com/repos/octocat/missing").mock(
        return_value=httpx.Response(404)
    )
    resp = await client.post("/repos", json={"owner": "octocat", "name": "missing"})
    _assert_error_shape(resp, 404, "github_repo_not_found")


@respx.mock
async def test_row4_repo_already_tracked_409(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Repo(github_id=9501, owner="Octocat", name="Tracked"))
    await db_session.flush()
    respx.get("https://api.github.com/repos/octocat/tracked").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 9501,
                "owner": {"login": "Octocat"},
                "name": "Tracked",
                "stargazers_count": 1,
                "forks_count": 0,
                "open_issues_count": 0,
            },
        )
    )
    resp = await client.post("/repos", json={"owner": "octocat", "name": "tracked"})
    _assert_error_shape(resp, 409, "repo_already_tracked")


@respx.mock
async def test_row5_github_rate_limited_503_with_retry_after(
    client: httpx.AsyncClient,
) -> None:
    respx.get("https://api.github.com/repos/octocat/rl").mock(
        return_value=httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})
    )
    resp = await client.post("/repos", json={"owner": "octocat", "name": "rl"})
    _assert_error_shape(resp, 503, "github_rate_limited")
    assert "Retry-After" in resp.headers


@respx.mock
async def test_row6_github_unavailable_502(client: httpx.AsyncClient) -> None:
    respx.get("https://api.github.com/repos/octocat/timeout").mock(
        side_effect=httpx.ConnectTimeout("connect timed out")
    )
    resp = await client.post("/repos", json={"owner": "octocat", "name": "timeout"})
    _assert_error_shape(resp, 502, "github_unavailable")


@respx.mock
async def test_row7_github_bad_response_502(client: httpx.AsyncClient) -> None:
    respx.get("https://api.github.com/repos/octocat/corrupt").mock(
        return_value=httpx.Response(200, content=b"{invalid json")
    )
    resp = await client.post("/repos", json={"owner": "octocat", "name": "corrupt"})
    _assert_error_shape(resp, 502, "github_bad_response")


async def test_row8_database_unavailable_503() -> None:
    app = create_app()

    class BrokenSession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    async def override_get_session() -> AsyncGenerator[BrokenSession, None]:
        yield BrokenSession()

    app.dependency_overrides[get_session] = override_get_session
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.get("/health")
    _assert_error_shape(resp, 503, "database_unavailable")


async def test_row9_unexpected_internal_error_500() -> None:
    app = create_app()

    @app.get("/_unexpected")
    async def unexpected() -> None:
        raise ZeroDivisionError("internal detail")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.get("/_unexpected")

    _assert_error_shape(resp, 500, "internal_error")
    assert "internal detail" not in resp.text

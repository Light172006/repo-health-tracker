from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import get_session
from app.main import create_app
from app.models import Repo, Snapshot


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

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_get_session

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        yield async_client


async def test_get_trend_returns_deltas_and_health_score(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo = Repo(github_id=9001, owner="octocat", name="trend-repo")
    db_session.add(repo)
    await db_session.flush()

    now = datetime.now(UTC)
    db_session.add_all(
        [
            # Outside default 30-day window; must be excluded.
            Snapshot(
                repo_id=repo.id,
                taken_at=now - timedelta(days=45),
                stars=10,
                forks=1,
                open_issues=50,
                open_prs=5,
                last_push_at=now - timedelta(days=45),
            ),
            Snapshot(
                repo_id=repo.id,
                taken_at=now - timedelta(days=20),
                stars=100,
                forks=20,
                open_issues=10,
                open_prs=4,
                last_push_at=now - timedelta(days=20),
            ),
            Snapshot(
                repo_id=repo.id,
                taken_at=now - timedelta(days=1),
                stars=125,
                forks=25,
                open_issues=8,
                open_prs=2,
                last_push_at=now - timedelta(days=2),
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(f"/repos/{repo.id}/trend")
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_data"] is False
    assert body["days"] == 30
    assert body["snapshot_count"] == 2
    assert body["deltas"]["stars"] == {
        "start": 100,
        "end": 125,
        "absolute": 25,
        "percent": 25.0,
    }
    assert body["deltas"]["open_issues"]["absolute"] == -2
    assert body["health_score"]["activity_only"] is False
    assert body["health_score"]["total"] == 100

    # Restricting window to 7 days leaves only 1 snapshot -> insufficient_data=True.
    short_resp = await client.get(f"/repos/{repo.id}/trend?days=7")
    assert short_resp.status_code == 200
    short_body = short_resp.json()
    assert short_body["insufficient_data"] is True
    assert short_body["snapshot_count"] == 1
    assert short_body["deltas"] is None
    assert short_body["health_score"]["activity_only"] is True
    assert short_body["health_score"]["total"] == 40
    assert short_body["health_score"]["issue_pressure"] is None
    assert short_body["health_score"]["star_momentum"] is None


async def test_get_trend_zero_snapshots_and_errors(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo = Repo(github_id=9002, owner="octocat", name="empty-trend")
    db_session.add(repo)
    await db_session.flush()

    empty_resp = await client.get(f"/repos/{repo.id}/trend")
    assert empty_resp.status_code == 200
    assert empty_resp.json()["insufficient_data"] is True
    assert empty_resp.json()["health_score"]["total"] == 0

    missing_resp = await client.get("/repos/999999/trend")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "repo_not_found"

    for bad_days in (0, 366):
        bad_resp = await client.get(f"/repos/{repo.id}/trend?days={bad_days}")
        assert bad_resp.status_code == 422
        assert bad_resp.json()["error"]["code"] == "validation_error"

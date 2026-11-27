from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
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


async def test_list_repos_pagination_and_validation(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    for idx in range(3):
        db_session.add(Repo(github_id=1000 + idx, owner="octocat", name=f"repo-{idx}"))
    await db_session.flush()

    resp_default = await client.get("/repos")
    assert resp_default.status_code == 200
    body = resp_default.json()
    assert body["total"] == 3
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert [r["name"] for r in body["items"]] == ["repo-0", "repo-1", "repo-2"]

    resp_page = await client.get("/repos?limit=1&offset=1")
    assert resp_page.status_code == 200
    assert [r["name"] for r in resp_page.json()["items"]] == ["repo-1"]

    bad_resp = await client.get("/repos?limit=101")
    assert bad_resp.status_code == 422
    assert bad_resp.json()["error"]["code"] == "validation_error"


async def test_get_repo_returns_latest_snapshot_or_null(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo = Repo(github_id=2001, owner="Octocat", name="Hello-World")
    db_session.add(repo)
    await db_session.flush()

    resp_no_snap = await client.get(f"/repos/{repo.id}")
    assert resp_no_snap.status_code == 200
    assert resp_no_snap.json()["latest_snapshot"] is None

    now = datetime.now(UTC)
    db_session.add(
        Snapshot(
            repo_id=repo.id,
            taken_at=now - timedelta(days=1),
            stars=10,
            forks=2,
            open_issues=1,
            open_prs=0,
        )
    )
    db_session.add(
        Snapshot(
            repo_id=repo.id,
            taken_at=now,
            stars=25,
            forks=5,
            open_issues=3,
            open_prs=1,
        )
    )
    await db_session.flush()

    resp_with_snap = await client.get(f"/repos/{repo.id}")
    assert resp_with_snap.status_code == 200
    assert resp_with_snap.json()["latest_snapshot"]["stars"] == 25

    resp_missing = await client.get("/repos/999999")
    assert resp_missing.status_code == 404
    assert resp_missing.json()["error"]["code"] == "repo_not_found"


async def test_delete_repo_cascades_and_returns_404_when_missing(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo = Repo(github_id=3001, owner="org", name="to-delete")
    db_session.add(repo)
    await db_session.flush()
    db_session.add(
        Snapshot(repo_id=repo.id, stars=1, forks=0, open_issues=0, open_prs=0)
    )
    await db_session.flush()

    del_resp = await client.delete(f"/repos/{repo.id}")
    assert del_resp.status_code == 204
    assert del_resp.content == b""

    snaps = await db_session.execute(select(Snapshot).where(Snapshot.repo_id == repo.id))
    assert snaps.scalar_one_or_none() is None

    second_del = await client.delete(f"/repos/{repo.id}")
    assert second_del.status_code == 404
    assert second_del.json()["error"]["code"] == "repo_not_found"

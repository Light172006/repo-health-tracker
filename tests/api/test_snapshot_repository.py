from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models import Snapshot
from app.repositories.repo_repository import RepoRepository
from app.repositories.snapshot_repository import SnapshotRepository


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine(
        "postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
    )
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            await session.close()
            if trans.is_active:
                await trans.rollback()
            await engine.dispose()


async def test_snapshot_repository_create_and_latest(db_session: AsyncSession) -> None:
    repo = await RepoRepository(db_session).create(
        github_id=501, owner="octocat", name="snap-repo"
    )
    snap_db = SnapshotRepository(db_session)

    assert await snap_db.get_latest_for_repo(repo.id) is None

    push_ts = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    first = await snap_db.create(
        repo_id=repo.id,
        stars=10,
        forks=2,
        open_issues=3,
        open_prs=1,
        last_push_at=push_ts,
    )
    assert first.id > 0
    assert first.stars == 10
    assert first.taken_at is not None

    second = await snap_db.create(
        repo_id=repo.id,
        stars=20,
        forks=4,
        open_issues=5,
        open_prs=2,
        last_push_at=push_ts,
    )
    latest = await snap_db.get_latest_for_repo(repo.id)
    assert latest is not None
    assert latest.id == second.id
    assert latest.stars == 20


async def test_snapshot_repository_get_in_window_orders_chronologically(
    db_session: AsyncSession,
) -> None:
    repo = await RepoRepository(db_session).create(
        github_id=502, owner="octocat", name="window-repo"
    )
    now = datetime.now(UTC)

    db_session.add_all(
        [
            Snapshot(
                repo_id=repo.id,
                taken_at=now - timedelta(days=40),
                stars=5,
                forks=1,
                open_issues=0,
                open_prs=0,
            ),
            Snapshot(
                repo_id=repo.id,
                taken_at=now - timedelta(days=1),
                stars=15,
                forks=2,
                open_issues=2,
                open_prs=1,
            ),
            Snapshot(
                repo_id=repo.id,
                taken_at=now - timedelta(days=10),
                stars=10,
                forks=1,
                open_issues=1,
                open_prs=0,
            ),
        ]
    )
    await db_session.flush()

    in_window = await SnapshotRepository(db_session).get_in_window(
        repo.id, since=now - timedelta(days=30)
    )
    assert [s.stars for s in in_window] == [10, 15]

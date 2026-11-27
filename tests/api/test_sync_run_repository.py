from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.repositories.sync_run_repository import SyncRunRepository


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


async def test_sync_run_repository_create_and_finish(db_session: AsyncSession) -> None:
    repo = SyncRunRepository(db_session)
    run = await repo.create()

    assert run.id > 0
    assert run.started_at is not None
    assert run.finished_at is None
    assert run.repos_ok == 0
    assert run.repos_failed == 0

    finished = await repo.finish(run, repos_ok=4, repos_failed=1)
    assert finished.id == run.id
    assert finished.finished_at is not None
    assert finished.repos_ok == 4
    assert finished.repos_failed == 1

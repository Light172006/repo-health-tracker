from collections.abc import AsyncGenerator

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models import Snapshot
from app.repositories.repo_repository import RepoRepository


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


async def test_repo_repository_create_and_lookup(db_session: AsyncSession) -> None:
    repo_db = RepoRepository(db_session)
    created = await repo_db.create(github_id=101, owner="Octocat", name="Hello-World")

    assert created.id > 0
    assert created.github_id == 101
    assert created.owner == "Octocat"
    assert created.name == "Hello-World"

    by_id = await repo_db.get_by_id(created.id)
    assert by_id is not None and by_id.id == created.id

    by_gh = await repo_db.get_by_github_id(101)
    assert by_gh is not None and by_gh.id == created.id

    by_lower = await repo_db.get_by_owner_name_lower("octocat", "hello-world")
    assert by_lower is not None and by_lower.id == created.id

    assert await repo_db.get_by_id(999999) is None


async def test_repo_repository_list_pagination(db_session: AsyncSession) -> None:
    repo_db = RepoRepository(db_session)
    await repo_db.create(github_id=201, owner="org", name="repo-1")
    await repo_db.create(github_id=202, owner="org", name="repo-2")
    await repo_db.create(github_id=203, owner="org", name="repo-3")

    items, total = await repo_db.list_repos(limit=2, offset=1)
    assert total == 3
    assert [item.name for item in items] == ["repo-2", "repo-3"]


async def test_repo_repository_delete_cascades_snapshots(db_session: AsyncSession) -> None:
    repo_db = RepoRepository(db_session)
    repo = await repo_db.create(github_id=301, owner="org", name="cascade-repo")
    snap = Snapshot(repo_id=repo.id, stars=10, forks=2, open_issues=1, open_prs=0)
    db_session.add(snap)
    await db_session.flush()

    await repo_db.delete(repo)

    assert await repo_db.get_by_id(repo.id) is None
    remaining = await db_session.execute(select(Snapshot).where(Snapshot.repo_id == repo.id))
    assert remaining.scalar_one_or_none() is None


async def test_repo_repository_duplicate_raises_integrity_error(
    db_session: AsyncSession,
) -> None:
    repo_db = RepoRepository(db_session)
    await repo_db.create(github_id=401, owner="Octocat", name="Dup-Repo")

    with pytest.raises(IntegrityError):
        await repo_db.create(github_id=402, owner="octocat", name="dup-repo")
    await db_session.rollback()

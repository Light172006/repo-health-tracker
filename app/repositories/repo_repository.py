from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Repo, Snapshot


class RepoRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, repo_id: int) -> Repo | None:
        result = await self.session.execute(select(Repo).where(Repo.id == repo_id))
        return result.scalar_one_or_none()

    async def get_by_github_id(self, github_id: int) -> Repo | None:
        result = await self.session.execute(select(Repo).where(Repo.github_id == github_id))
        return result.scalar_one_or_none()

    async def get_by_owner_name_lower(self, owner: str, name: str) -> Repo | None:
        stmt = select(Repo).where(
            func.lower(Repo.owner) == owner.lower(),
            func.lower(Repo.name) == name.lower(),
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(self, github_id: int, owner: str, name: str) -> Repo:
        repo = Repo(github_id=github_id, owner=owner, name=name)
        self.session.add(repo)
        await self.session.flush()
        await self.session.refresh(repo)
        return repo

    async def list_repos(self, limit: int, offset: int) -> tuple[list[Repo], int]:
        total_result = await self.session.execute(select(func.count()).select_from(Repo))
        total = total_result.scalar_one()

        stmt = select(Repo).order_by(Repo.id).limit(limit).offset(offset)
        items_result = await self.session.execute(stmt)
        return list(items_result.scalars().all()), total

    async def delete(self, repo: Repo) -> None:
        await self.session.delete(repo)
        await self.session.flush()

    async def get_latest_snapshot(self, repo_id: int) -> Snapshot | None:
        stmt = (
            select(Snapshot)
            .where(Snapshot.repo_id == repo_id)
            .order_by(Snapshot.taken_at.desc(), Snapshot.id.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

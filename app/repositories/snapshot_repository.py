from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Snapshot


class SnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        repo_id: int,
        stars: int,
        forks: int,
        open_issues: int,
        open_prs: int,
        last_push_at: datetime | None,
    ) -> Snapshot:
        snapshot = Snapshot(
            repo_id=repo_id,
            stars=stars,
            forks=forks,
            open_issues=open_issues,
            open_prs=open_prs,
            last_push_at=last_push_at,
        )
        self.session.add(snapshot)
        await self.session.flush()
        await self.session.refresh(snapshot)
        return snapshot

    async def get_latest_for_repo(self, repo_id: int) -> Snapshot | None:
        stmt = (
            select(Snapshot)
            .where(Snapshot.repo_id == repo_id)
            .order_by(Snapshot.taken_at.desc(), Snapshot.id.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_in_window(self, repo_id: int, since: datetime) -> list[Snapshot]:
        stmt = (
            select(Snapshot)
            .where(Snapshot.repo_id == repo_id, Snapshot.taken_at >= since)
            .order_by(Snapshot.taken_at.asc(), Snapshot.id.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

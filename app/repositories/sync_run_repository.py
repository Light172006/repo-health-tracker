from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SyncRun


class SyncRunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self) -> SyncRun:
        sync_run = SyncRun()
        self.session.add(sync_run)
        await self.session.flush()
        await self.session.refresh(sync_run)
        return sync_run

    async def finish(
        self, sync_run: SyncRun, *, repos_ok: int, repos_failed: int
    ) -> SyncRun:
        sync_run.finished_at = datetime.now(UTC)
        sync_run.repos_ok = repos_ok
        sync_run.repos_failed = repos_failed
        await self.session.flush()
        await self.session.refresh(sync_run)
        return sync_run

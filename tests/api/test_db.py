import pytest
from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine, get_session, get_session_maker


async def test_get_session_executes_select_1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
    )
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_maker.cache_clear()

    try:
        async for session in get_session():
            result = await session.execute(text("SELECT 1"))
            assert result.scalar_one() == 1
    finally:
        await get_engine().dispose()
        get_session_maker.cache_clear()
        get_engine.cache_clear()
        get_settings.cache_clear()

from collections.abc import AsyncGenerator

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db import get_engine, get_session, get_session_maker
from app.main import create_app


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
    )
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_maker.cache_clear()


async def test_health_returns_200_when_db_reachable(configured_db: None) -> None:
    app = create_app()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
    finally:
        await get_engine().dispose()
        get_session_maker.cache_clear()
        get_engine.cache_clear()
        get_settings.cache_clear()


async def test_health_returns_503_when_db_unreachable() -> None:
    app = create_app()

    class BrokenSession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    async def override_get_session() -> AsyncGenerator[BrokenSession, None]:
        yield BrokenSession()

    app.dependency_overrides[get_session] = override_get_session

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "Database is unreachable.",
            "details": None,
        }
    }


async def test_unhandled_exception_returns_500_without_internals() -> None:
    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret connection string should never leak")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/boom")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert "secret" not in response.text
    assert "RuntimeError" not in response.text

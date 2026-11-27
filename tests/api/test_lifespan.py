from typing import Annotated

import httpx
import pytest
from fastapi import Depends

from app.config import get_settings
from app.db import get_engine, get_session_maker
from app.dependencies import get_github_client
from app.github.client import GitHubClient
from app.main import create_app, lifespan


async def test_lifespan_initializes_and_closes_github_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health",
    )
    monkeypatch.setenv("GITHUB_TIMEOUT_SECONDS", "15")
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_maker.cache_clear()

    app = create_app()

    @app.get("/_check-gh")
    async def check_gh(
        gh: Annotated[GitHubClient, Depends(get_github_client)],
    ) -> dict[str, bool]:
        return {"has_client": isinstance(gh, GitHubClient)}

    try:
        async with lifespan(app):
            gh_client = app.state.github_client
            assert isinstance(gh_client, GitHubClient)
            assert gh_client._client.timeout.read == 15.0
            assert not gh_client._client.is_closed

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                resp = await client.get("/_check-gh")
                assert resp.status_code == 200
                assert resp.json() == {"has_client": True}

        assert gh_client._client.is_closed
    finally:
        get_session_maker.cache_clear()
        get_engine.cache_clear()
        get_settings.cache_clear()

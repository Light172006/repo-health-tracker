import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost:5432/test_db")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("SYNC_CONCURRENCY", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    settings = Settings()  # type: ignore[call-arg]
    assert settings.database_url == "postgresql+asyncpg://user:pass@localhost:5432/test_db"
    assert settings.github_token is None
    assert settings.github_timeout_seconds == 10.0
    assert settings.sync_concurrency == 5
    assert settings.log_level == "INFO"


def test_settings_custom_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost:5432/test_db")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secrettoken123")
    monkeypatch.setenv("GITHUB_TIMEOUT_SECONDS", "25.5")
    monkeypatch.setenv("SYNC_CONCURRENCY", "12")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = Settings()  # type: ignore[call-arg]
    assert settings.github_token == "ghp_secrettoken123"
    assert settings.github_timeout_seconds == 25.5
    assert settings.sync_concurrency == 12
    assert settings.log_level == "DEBUG"


def test_settings_missing_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)  # type: ignore[call-arg]

    errors = exc_info.value.errors()
    assert any(err["loc"] == ("DATABASE_URL",) for err in errors)

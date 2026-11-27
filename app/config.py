from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(default=..., alias="DATABASE_URL")
    github_token: str | None = Field(default=None, alias="GITHUB_TOKEN")
    github_timeout_seconds: float = Field(default=10.0, alias="GITHUB_TIMEOUT_SECONDS")
    sync_concurrency: int = Field(default=5, alias="SYNC_CONCURRENCY")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]

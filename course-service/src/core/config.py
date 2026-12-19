"""Настройки сервиса из переменных окружения и файла .env."""

import functools
from typing import final

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Параметры приложения, передаются в конструктор FastAPI."""

    title: str = "Course service title"
    description: str = "Course service description"
    summary: str = "Course service summary"
    version: str = "0.1.0"
    debug: bool = False
    docs_url: str = "/docs"
    openapi_url: str = "/openapi.json"


@final
class Settings(BaseSettings):
    """Корневые настройки сервиса."""

    app: AppSettings = AppSettings()

    jwt_secret: SecretStr | None = Field(default=None, min_length=32)
    webhook_secret: SecretStr | None = Field(default=None, min_length=32)
    external_url: str = "http://127.0.0.1:8889"
    timeout: float = Field(default=3.0, gt=0)
    concurrency: int = Field(default=4, ge=1)
    retries: int = Field(default=2, ge=0, le=10)
    threshold: int = Field(default=3, ge=1)
    cooldown: float = Field(default=10.0, gt=0)
    outbox_interval: float | None = Field(default=0.3, gt=0)
    redis_url: str | None = None
    cache_enabled: bool = True
    cache_ttl: int = Field(default=60, gt=0)
    rate_limit: int = Field(default=120, gt=0)
    rate_window: int = Field(default=60, gt=0)
    database_url: str = "sqlite+aiosqlite:///./course.db"

    model_config = SettingsConfigDict(
        extra="allow",
        env_file=".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )


@functools.lru_cache
def get_settings() -> Settings:
    """Создаёт настройки при первом вызове и дальше возвращает их из кэша."""
    return Settings()

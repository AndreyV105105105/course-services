"""Жизненный цикл: код при запуске и остановке приложения."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.core.config import Settings
from src.db.database import Database
from src.integrations.client import ArtifactClient

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan_service_router(_app: FastAPI) -> AsyncIterator[None]:
    """Запуск и остановка ресурсов роутера service."""
    logger.debug("Lifespan (service router) startup")
    yield
    logger.debug("Lifespan (service router) shutdown")


@asynccontextmanager
async def lifespan_app(app: FastAPI) -> AsyncIterator[None]:
    """Запуск и остановка ресурсов всего приложения."""
    settings: Settings = app.state.settings
    app.state.database = Database(settings.database_url)
    if settings.database_url.endswith("/:memory:"):
        await app.state.database.create_schema()
    app.state.write_lock = asyncio.Lock()
    app.state.client = ArtifactClient(settings.external_url, settings.timeout, settings.concurrency)
    logger.debug("Lifespan (app) startup")
    try:
        yield
    finally:
        await app.state.client.close()
        await app.state.database.close()
        logger.debug("Lifespan (app) shutdown")

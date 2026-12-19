"""Жизненный цикл: код при запуске и остановке приложения."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from src.core.config import Settings
from src.db.database import Database
from src.integrations.cache import Cache
from src.integrations.client import ArtifactClient, RetryPolicy
from src.integrations.outbox import send_pending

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
    app.state.cache = Cache(settings)
    app.state.write_lock = asyncio.Lock()
    policy = RetryPolicy(settings.retries, settings.threshold, settings.cooldown)
    app.state.client = ArtifactClient(
        settings.external_url, settings.timeout, settings.concurrency, policy
    )
    worker = None
    try:
        if settings.outbox_interval is not None:
            worker = asyncio.create_task(
                send_pending(
                    app.state.database,
                    app.state.client,
                    app.state.write_lock,
                    settings.outbox_interval,
                )
            )
        logger.debug("Lifespan (app) startup")
        yield
    finally:
        if worker:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
        await app.state.cache.close()
        await app.state.client.close()
        await app.state.database.close()
        logger.debug("Lifespan (app) shutdown")

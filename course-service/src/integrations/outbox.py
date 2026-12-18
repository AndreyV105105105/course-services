"""Доставка зафиксированных заявок. Работает одна задача на приложение."""

import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

from src.core.errors import ConflictError
from src.core.transactions import deliver
from src.db.database import Database
from src.integrations.client import ArtifactClient, ExternalError

logger = logging.getLogger(__name__)


async def send_pending(
    database: Database, client: ArtifactClient, lock: asyncio.Lock, interval: float
) -> None:
    """Событие остаётся в БД до подтверждения. Повторяем и после перезапуска."""
    while True:
        try:
            async with database.uow() as db:
                pending = await db.outbox.find(sent=False)
            for event in pending:
                try:
                    await deliver(event, client, database.uow, lock)
                except ExternalError as exc:
                    logger.warning("Повторим отправку события %s позднее. %s", event.id, exc)
        except (SQLAlchemyError, ConflictError):
            logger.exception("Не удалось обработать очередь. Проверьте миграции и подключение")
            await asyncio.sleep(5)
        await asyncio.sleep(interval)

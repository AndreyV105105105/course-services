"""Границы локальной записи и отправки исходящих событий."""

from asyncio import Lock
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from src.core.models import Outbox, now
from src.core.ports import CheckSender, UnitOfWork

Factory = Callable[[], UnitOfWork]


@asynccontextmanager
async def transaction(factory: Factory, lock: Lock) -> AsyncIterator[UnitOfWork]:
    """При ошибке не доходим до commit, выход из Unit of Work отменяет запись."""
    async with lock, factory() as db:
        yield db
        await db.commit()


async def deliver(event: Outbox, client: CheckSender, factory: Factory, lock: Lock) -> None:
    """Сетевое ожидание происходит без блокировки и открытой транзакции."""
    await client.request_check(event.id, event.submission_id, event.repository_url)
    async with transaction(factory, lock) as db:
        saved = await db.outbox.get(event.id)
        if saved is None or saved.sent:
            return
        saved.sent = True
        await db.outbox.save(saved)
        item = await db.submissions.get(event.submission_id)
        # Результат мог прийти раньше ответа на POST.
        if item and item.status == "SUBMITTED":
            item.status = "PROCESSING"
            item.updated_at = now()
            await db.submissions.save(item)

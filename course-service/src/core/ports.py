"""Какие операции с данными нужны прикладным сценариям."""

from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from src.core import models


class Repository[T](Protocol):
    """Получение и сохранение записей одного вида."""

    async def get(self, key: UUID) -> T | None:
        """Найти запись по ключу."""

    async def find(self, **filters: object) -> list[T]:
        """Найти записи с указанными значениями полей."""

    async def save(self, item: T) -> None:
        """Подготовить запись к фиксации."""

    async def delete(self, key: UUID) -> None:
        """Удалить по ключу."""


class UnitOfWork(Protocol):
    """Изменения в общей транзакции. Без commit они отменяются."""

    courses: Repository[models.Course]
    assignments: Repository[models.Assignment]
    submissions: Repository[models.Submission]
    reviews: Repository[models.Review]
    enrollments: Repository[models.Enrollment]
    keys: Repository[models.Idempotency]
    outbox: Repository[models.Outbox]
    receipts: Repository[models.Receipt]

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None:
        """Зафиксировать все изменения."""


class CheckSender(Protocol):
    """Транспорт заявки на внешнюю проверку."""

    async def request_check(self, event_id: UUID, submission_id: UUID, repository_url: str) -> None:
        """Успех означает, что принимающая сторона подтвердила запрос."""

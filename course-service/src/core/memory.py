"""Хранилище в памяти для первого запуска и изолированных тестов."""

from copy import deepcopy
from types import TracebackType
from typing import Self
from uuid import UUID

from src.core import models
from src.core.ports import Repository, UnitOfWork


class MemoryRepository[T: models.Record]:
    """Доступ к записям одной коллекции по UUID."""

    def __init__(self) -> None:
        self.items: dict[UUID, T] = {}

    async def get(self, key: UUID) -> T | None:
        """Получить запись или None."""
        return self.items.get(key)

    async def find(self, **filters: object) -> list[T]:
        """Найти все записи с указанными значениями полей."""
        return [
            item
            for item in self.items.values()
            if all(getattr(item, name) == value for name, value in filters.items())
        ]

    async def save(self, item: T) -> None:
        """Создать или заменить запись."""
        self.items[item.id] = item

    async def delete(self, key: UUID) -> None:
        """Удалить запись по ключу."""
        self.items.pop(key, None)


class MemoryStore:  # pylint: disable=too-many-instance-attributes
    """Данные одного экземпляра приложения."""

    def __init__(self) -> None:
        self.courses = MemoryRepository[models.Course]()
        self.assignments = MemoryRepository[models.Assignment]()
        self.enrollments = MemoryRepository[models.Enrollment]()
        self.submissions = MemoryRepository[models.Submission]()
        self.reviews = MemoryRepository[models.Review]()
        self.keys = MemoryRepository[models.Idempotency]()
        self.receipts = MemoryRepository[models.Receipt]()
        self.outbox = MemoryRepository[models.Outbox]()


class MemoryDatabase:
    """Снимок последней зафиксированной версии данных."""

    def __init__(self) -> None:
        self.state = MemoryStore()

    def uow(self) -> UnitOfWork:
        """Каждая операция работает с отдельной копией."""
        return MemoryUnit(self)


class MemoryUnit:  # pylint: disable=too-many-instance-attributes
    """До commit изменения видны только текущему сценарию."""

    def __init__(self, database: MemoryDatabase) -> None:
        self.database = database
        self.snapshot = deepcopy(database.state)
        self.courses: Repository[models.Course] = self.snapshot.courses
        self.assignments: Repository[models.Assignment] = self.snapshot.assignments
        self.enrollments: Repository[models.Enrollment] = self.snapshot.enrollments
        self.submissions: Repository[models.Submission] = self.snapshot.submissions
        self.reviews: Repository[models.Review] = self.snapshot.reviews
        self.keys: Repository[models.Idempotency] = self.snapshot.keys
        self.outbox: Repository[models.Outbox] = self.snapshot.outbox
        self.receipts: Repository[models.Receipt] = self.snapshot.receipts

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # При исключении менялась только копия. Отменять в общей базе нечего.
        return None

    async def commit(self) -> None:
        """Опубликовать новый снимок целиком."""
        self.database.state = deepcopy(self.snapshot)

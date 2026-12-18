"""Хранилище в памяти для первого запуска и изолированных тестов."""

from uuid import UUID

from src.core import models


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

"""Доступ к таблицам из сценариев сервиса."""

from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import ConflictError
from src.db.models import Base


class SqlRepository[T: BaseModel]:
    """Читает ORM-строки, а в бизнес-логику возвращает только данные модели."""

    def __init__(
        self, session: AsyncSession, row: type[Base], model: type[T], *, insert_only: bool = False
    ) -> None:
        self.session = session
        self.row = row
        self.model = model
        self.insert_only = insert_only

    async def get(self, key: UUID) -> T | None:
        """Получить запись по первичному ключу."""
        row = await self.session.get(self.row, key)
        return self.model.model_validate(row) if row is not None else None

    async def find(self, **filters: object) -> list[T]:
        """Применить условия равенства в самой базе данных."""
        query = select(self.row).filter_by(**filters)
        rows = await self.session.scalars(query)
        return [self.model.model_validate(row) for row in rows]

    async def save(self, item: T) -> None:
        """Проверить ограничения в БД, оставив решение о commit сценарию."""
        row = self.row(**item.model_dump())
        try:
            if self.insert_only:
                # Повторный ключ или webhook не должен затирать первую запись.
                self.session.add(row)
            else:
                await self.session.merge(row)
            await self.session.flush()
        except IntegrityError as error:
            raise ConflictError("DB_CONFLICT", "Нарушено ограничение базы данных") from error

    async def delete(self, key: UUID) -> None:
        """Удалить запись вместе с дочерними строками по правилам ON DELETE."""
        query = delete(self.row).where(self.row.id == key)
        await self.session.execute(query)

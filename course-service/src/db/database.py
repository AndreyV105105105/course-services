"""Соединения с SQLite и границы транзакций."""

from types import TracebackType
from typing import Any, Self

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.core import models
from src.core.ports import UnitOfWork
from src.db import models as tables
from src.db.repository import SqlRepository


def _enable_foreign_keys(connection: Any, _record: object) -> None:
    # В SQLite проверка внешних ключей включается для каждого соединения.
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


class Database:
    """Общий движок приложения. Для каждой операции создаётся своя сессия."""

    def __init__(self, url: str) -> None:
        self.engine = create_async_engine(url)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine.sync_engine, "connect", _enable_foreign_keys)

    def uow(self) -> UnitOfWork:
        """Открыть доступ к одной транзакции."""
        return SqlUnitOfWork(AsyncSession(self.engine, expire_on_commit=False))

    async def create_schema(self) -> None:
        """Создать таблицы для тестов. При обычном запуске применяются миграции."""
        async with self.engine.begin() as connection:
            await connection.run_sync(tables.Base.metadata.create_all)

    async def close(self) -> None:
        """Освободить пул соединений при остановке приложения."""
        await self.engine.dispose()


class SqlUnitOfWork(UnitOfWork):  # pylint: disable=too-many-instance-attributes
    """Репозитории одной операции используют общую сессию."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.courses = SqlRepository(session, tables.CourseRow, models.Course)
        self.assignments = SqlRepository(session, tables.AssignmentRow, models.Assignment)
        self.enrollments = SqlRepository(session, tables.EnrollmentRow, models.Enrollment)
        self.submissions = SqlRepository(session, tables.SubmissionRow, models.Submission)
        self.reviews = SqlRepository(session, tables.ReviewRow, models.Review)
        self.outbox = SqlRepository(session, tables.OutboxRow, models.Outbox)
        self.keys = SqlRepository(
            session, tables.IdempotencyRow, models.Idempotency, insert_only=True
        )
        self.receipts = SqlRepository(session, tables.ReceiptRow, models.Receipt, insert_only=True)

    async def __aenter__(self) -> Self:
        return self

    async def commit(self) -> None:
        """Подтвердить все изменения текущего сценария."""
        await self.session.commit()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if self.session.in_transaction():
                await self.session.rollback()
        finally:
            await self.session.close()

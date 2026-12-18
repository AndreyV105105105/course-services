"""Сравнить число SELECT на одних и тех же курсах в отдельной БД в памяти."""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import selectinload

from src.db.models import AssignmentRow, Base, CourseRow


async def seed(engine: AsyncEngine) -> None:
    """Создать три курса с одним заданием в каждом."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    now = datetime.now(UTC)
    async with AsyncSession(engine) as session:
        for index in range(1, 4):
            course = CourseRow(
                id=uuid4(),
                title=f"Основы программирования, часть {index}",
                description="Курс для демонстрации загрузки связанных объектов.",
                teacher_id=uuid4(),
                status="ACTIVE",
                created_at=now,
                updated_at=now,
            )
            course.assignments.append(
                AssignmentRow(
                    id=uuid4(),
                    title=f"Лабораторная работа {index}",
                    description="Реализовать учебный пример и сравнить число запросов.",
                    attempts_limit=3,
                    materials_url="https://example.org/materials",
                    date_start=now.date(),
                    date_end=now.date(),
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(course)
        await session.commit()


async def measure(engine: AsyncEngine, *, preload: bool) -> tuple[list[str], int]:
    """Для каждого замера открыть новую сессию без уже загруженных объектов."""
    count = 0

    def count_selects(_conn, _cursor, statement, _params, _context, _many):
        nonlocal count
        if statement.lstrip().upper().startswith("SELECT"):
            count += 1

    query = select(CourseRow).order_by(CourseRow.title)
    if preload:
        query = query.options(selectinload(CourseRow.assignments))

    event.listen(engine.sync_engine, "before_cursor_execute", count_selects)
    try:
        async with AsyncSession(engine) as session:
            courses = await session.scalars(query)
            titles = []
            for course in courses:
                assignments = await course.awaitable_attrs.assignments
                titles.extend(item.title for item in assignments)
            return titles, count
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count_selects)


async def main() -> None:
    """Проверить, что способ загрузки меняет только число запросов."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        await seed(engine)
        lazy, before = await measure(engine, preload=False)
        eager, after = await measure(engine, preload=True)
        assert lazy == eager and len(lazy) == 3
        print(f"Задания совпадают. Ленивый вариант — {before} SELECT, selectinload — {after}.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

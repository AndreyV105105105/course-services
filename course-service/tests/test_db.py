"""Проверки SQLite, транзакций и миграций на временных базах."""

import sqlite3
from contextlib import closing
from datetime import date
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config

from scripts.n_plus_one import measure, seed
from src.core.config import get_settings
from src.core.errors import ConflictError
from src.core.models import Assignment, Course, Enrollment, Idempotency, Outbox, Receipt, Submission
from src.db.database import Database

pytestmark = pytest.mark.integration


@pytest.fixture
async def database(tmp_path):
    db = Database(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/test.db")
    try:
        await db.create_schema()
        yield db
    finally:
        await db.close()


@pytest.fixture
def course():
    return Course(
        title="Программирование на Python",
        description="Курс для второго года обучения студентов.",
        teacher_id=uuid4(),
    )


async def test_commit_and_rollback(database, course):
    async with database.uow() as uow:
        await uow.courses.save(course)

    async with database.uow() as uow:
        assert await uow.courses.get(course.id) is None
        await uow.courses.save(course)
        await uow.commit()

    async with database.uow() as uow:
        # В том числе проверяем восстановление часового пояса SQLite.
        assert await uow.courses.get(course.id) == course
        course.status = "ACTIVE"
        await uow.courses.save(course)
        await uow.commit()

    async with database.uow() as uow:
        assert await uow.courses.find(status="ACTIVE") == [course]


async def test_unique_enrollment_rolls_back_whole_transaction(database, course):
    student_id = uuid4()
    with pytest.raises(ConflictError):
        async with database.uow() as uow:
            await uow.courses.save(course)
            for _ in range(2):
                await uow.enrollments.save(Enrollment(course_id=course.id, student_id=student_id))
            await uow.commit()

    async with database.uow() as uow:
        assert await uow.courses.find() == []
        assert await uow.enrollments.find() == []


async def test_atomic_submission_and_cascade(database, course):
    task = Assignment(
        course_id=course.id,
        title="Проверка работы сервиса",
        description="Проверить сервис с помощью набора тестов.",
        date_start=date.today(),
        date_end=date.today(),
        materials_url="https://example.org/task",
    )
    work = Submission(
        assignment_id=task.id,
        student_id=uuid4(),
        repository_url="https://example.org/repo",
        attempt=1,
    )
    event = Outbox(submission_id=work.id, repository_url=work.repository_url)
    async with database.uow() as uow:
        await uow.courses.save(course)
        await uow.assignments.save(task)
        await uow.commit()

    with pytest.raises(ConflictError):
        async with database.uow() as uow:
            await uow.submissions.save(work)
            await uow.outbox.save(event)
            await uow.submissions.save(work.model_copy(update={"id": uuid4()}))
            await uow.commit()

    async with database.uow() as uow:
        assert not await uow.submissions.find()
        assert not await uow.outbox.find()
        await uow.submissions.save(work)
        await uow.outbox.save(event)
        await uow.commit()

    async with database.uow() as uow:
        assert await uow.outbox.find(sent=False) == [event]
        await uow.courses.delete(course.id)
        await uow.commit()

    async with database.uow() as uow:
        assert not await uow.assignments.find()
        assert not await uow.submissions.find()
        assert not await uow.outbox.find()


@pytest.mark.parametrize(
    "name,record",
    [
        ("keys", Idempotency(digest="first", response="{}")),
        ("receipts", Receipt(digest="first")),
    ],
)
async def test_saved_key_cannot_be_overwritten(database, name, record):
    async with database.uow() as uow:
        await getattr(uow, name).save(record)
        await uow.commit()

    with pytest.raises(ConflictError):
        async with database.uow() as uow:
            await getattr(uow, name).save(record.model_copy(update={"digest": "second"}))
            await uow.commit()

    async with database.uow() as uow:
        assert await getattr(uow, name).get(record.id) == record


async def test_n_plus_one(database):
    await seed(database.engine)
    lazy, before = await measure(database.engine, preload=False)
    eager, after = await measure(database.engine, preload=True)
    assert lazy == eager and len(lazy) == 3
    assert (before, after) == (4, 2)


def test_migrations(tmp_path, monkeypatch):
    file = tmp_path / "alembic.db"
    url = f"sqlite+aiosqlite:///{file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config("alembic.ini")
    get_settings.cache_clear()
    try:
        assert get_settings().database_url == url
        command.upgrade(config, "head")
        command.check(config)
        with closing(sqlite3.connect(file)) as connection:
            connection.execute(
                "INSERT INTO receipts (id, digest) VALUES (?, ?)", (uuid4().hex, "x")
            )
            connection.commit()
        command.downgrade(config, "0001")
        command.upgrade(config, "head")
        with closing(sqlite3.connect(file)) as connection:
            assert connection.execute("SELECT digest FROM receipts").fetchall() == [("x",)]
        command.downgrade(config, "base")
    finally:
        get_settings.cache_clear()

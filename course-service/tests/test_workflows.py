"""Проверки правил без FastAPI, SQLite и сети."""

from asyncio import Lock
from datetime import timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.core.access import Session
from src.core.idempotency import PostKey
from src.core.memory import MemoryDatabase
from src.core.models import Assignment, Course, Enrollment, Receipt, Submission, User, now
from src.core.submissions import best_attempt, finish_check, submit
from src.core.transactions import deliver, transaction

pytestmark = pytest.mark.unit


@pytest.fixture
async def example():
    database = MemoryDatabase()
    user = User(id=uuid4(), role="student")
    course = Course(title="Python", description="Курс", teacher_id=uuid4(), status="ACTIVE")
    task = Assignment(
        course_id=course.id,
        title="REST API",
        description="Сделать API",
        materials_url="https://example.org",
        date_start=now().date() - timedelta(days=1),
        date_end=now().date(),
    )
    async with database.uow() as db:
        await db.courses.save(course)
        await db.enrollments.save(Enrollment(course_id=course.id, student_id=user.id))
        await db.assignments.save(task)
        await db.commit()
    return database, user, task


async def test_failure_after_submit_rolls_back_everything(example):
    database, user, task = example
    key = PostKey(uuid4(), "body")
    with pytest.raises(RuntimeError, match="сбой"):
        async with transaction(database.uow, Lock()) as db:
            await submit(Session(user, db), task.id, "https://example.org", key)
            raise RuntimeError("сбой")
    async with database.uow() as db:
        assert not await db.submissions.find()
        assert not await db.outbox.find()
        assert not await db.keys.find()


@pytest.mark.parametrize("early_event", [True, False])
async def test_failed_delivery_can_be_repeated(example, early_event):
    database, user, task = example
    lock = Lock()
    async with transaction(database.uow, lock) as db:
        item = await submit(
            Session(user, db), task.id, "https://example.org", PostKey(uuid4(), "x")
        )
    async with database.uow() as db:
        (event,) = await db.outbox.find(sent=False)

    client = AsyncMock()
    client.request_check.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        await deliver(event, client, database.uow, lock)
    async with transaction(database.uow, lock) as db:
        assert await db.outbox.find(sent=False) == [event]
        if early_event:
            await finish_check(db, Receipt(digest="event"), item.id, 95)
    client.request_check.side_effect = None
    await deliver(event, client, database.uow, lock)
    assert client.request_check.await_args_list[0] == client.request_check.await_args_list[1]
    async with database.uow() as db:
        assert not await db.outbox.find(sent=False)
        row = await db.submissions.get(item.id)
        assert row.status == ("COMPLETED" if early_event else "PROCESSING")


def test_best_attempt_respects_ties():
    first = Submission(
        assignment_id=uuid4(),
        student_id=uuid4(),
        repository_url="https://example.org/repo",
        attempt=1,
        status="COMPLETED",
        auto_mark=70,
    )
    second = first.model_copy(update={"attempt": 2})
    failed = first.model_copy(update={"status": "FAILED", "auto_mark": None})
    assert best_attempt([failed]) is None
    assert best_attempt([second, failed, first]) == first

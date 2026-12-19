"""Восстановление отложенной отправки после закрытия локальной базы."""

import asyncio
from contextlib import suppress
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.core.models import Assignment, Course, Outbox, Submission
from src.db.database import Database
from src.integrations.client import ExternalError
from src.integrations.outbox import send_pending

pytestmark = pytest.mark.integration


async def test_worker_retries_saved_event_after_restart(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/checks.db"
    db = Database(url)
    await db.create_schema()
    course = Course(title="Backend", description="Сервис курсов", teacher_id=uuid4())
    task = Assignment(
        course_id=course.id,
        title="Решение",
        description="Ссылка на проект",
        date_start=date.today(),
        date_end=date.today(),
        materials_url="https://example.org",
    )
    work = Submission(
        assignment_id=task.id,
        student_id=uuid4(),
        repository_url="https://example.org/repo",
        attempt=1,
    )
    event = Outbox(submission_id=work.id, repository_url=work.repository_url)
    async with db.uow() as unit:
        await unit.courses.save(course)
        await unit.assignments.save(task)
        await unit.submissions.save(work)
        await unit.outbox.save(event)
        await unit.commit()
    await db.close()

    db = Database(url)
    client = AsyncMock()
    client.request_check.side_effect = [ExternalError("нет связи"), None]
    worker = asyncio.create_task(send_pending(db, client, asyncio.Lock(), 0.02))
    try:
        async with asyncio.timeout(5):
            while True:
                async with db.uow() as unit:
                    if not await unit.outbox.find(sent=False):
                        row = await unit.submissions.get(work.id)
                        assert row.status == "PROCESSING"
                        break
                await asyncio.sleep(0.01)
        first, second = client.request_check.await_args_list
        assert first == second
        assert first.args == (event.id, work.id, work.repository_url)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        await db.close()

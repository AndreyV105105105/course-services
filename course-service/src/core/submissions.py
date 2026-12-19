"""Приём работ, результаты проверок и оценки преподавателя."""

from uuid import UUID

from src.core.access import Session
from src.core.errors import ConflictError, NotFoundError
from src.core.idempotency import PostKey
from src.core.models import Outbox, Receipt, Review, Submission, now
from src.core.ports import UnitOfWork


async def submit(
    session: Session, assignment_id: UUID, repository_url: str, key: PostKey
) -> Submission:
    """У каждого студента свой счётчик попыток для каждого задания."""
    session.require("student")
    task = await session.assignment(assignment_id)
    if previous := await key.previous(session.db, Submission):
        return previous
    course = await session.course(task.course_id)
    if course.status != "ACTIVE":
        raise ConflictError("COURSE_CLOSED", "Курс не принимает работы")
    if not task.date_start <= now().date() <= task.date_end:
        raise ConflictError("DEADLINE", "Сейчас нельзя сдавать это задание")
    attempts = await session.db.submissions.find(assignment_id=task.id, student_id=session.user.id)
    if len(attempts) >= task.attempts_limit:
        raise ConflictError("ATTEMPTS_LIMIT", "Попытки исчерпаны")
    item = Submission(
        assignment_id=assignment_id,
        student_id=session.user.id,
        repository_url=repository_url,
        attempt=len(attempts) + 1,
    )
    await session.db.submissions.save(item)
    await session.db.outbox.save(Outbox(submission_id=item.id, repository_url=repository_url))
    await key.remember(session.db, item)
    return item


async def finish_check(
    db: UnitOfWork, receipt: Receipt, submission_id: UUID, mark: float | None
) -> bool:
    """Вернуть True только при первой обработке события."""
    saved = await db.receipts.get(receipt.id)
    if saved:
        if receipt.digest != saved.digest:
            raise ConflictError("EVENT_CONFLICT", "Событие с таким ID уже обработано")
        return False
    item = await db.submissions.get(submission_id)
    if not item:
        raise NotFoundError("SUBMISSION_NOT_FOUND", "Сдача не найдена")
    if item.status in {"COMPLETED", "FAILED"}:
        raise ConflictError("CHECK_FINISHED", "Проверка уже завершена")
    item.status = "FAILED" if mark is None else "COMPLETED"
    item.auto_mark = mark
    item.updated_at = now()
    await db.submissions.save(item)
    await db.receipts.save(receipt)
    return True


def best_attempt(attempts: list[Submission]) -> Submission | None:
    """При равных баллах выигрывает более ранняя попытка."""
    completed = [item for item in attempts if item.status == "COMPLETED"]
    return max(completed, key=lambda x: (x.auto_mark or 0, -x.attempt), default=None)


async def check_review(session: Session, item: Submission) -> None:
    """Дожидаемся дедлайна и результатов, чтобы выбрать лучшую сдачу."""
    task = await session.assignment(item.assignment_id)
    if now().date() <= task.date_end:
        raise ConflictError("DEADLINE", "Оценка доступна после окончания приёма работ")
    attempts = await session.db.submissions.find(assignment_id=task.id, student_id=item.student_id)
    if any(row.status in {"SUBMITTED", "PROCESSING"} for row in attempts):
        raise ConflictError("CHECK_PENDING", "Дождитесь результатов остальных проверок")
    if best_attempt(attempts) != item:
        raise ConflictError("NOT_BEST_ATTEMPT", "Оценить можно только лучшую завершённую попытку")


async def get_review(session: Session, submission_id: UUID) -> Review:
    """У одной сдачи не больше одного итогового отзыва."""
    await session.submission(submission_id)
    rows = await session.db.reviews.find(submission_id=submission_id)
    if not rows:
        raise NotFoundError("REVIEW_NOT_FOUND", "Отзыв ещё не создан")
    return rows[0]


async def create_review(session: Session, review: Review, key: PostKey) -> Review:
    """Итоговую оценку ставит преподаватель курса."""
    session.require("professor")
    item = await session.submission(review.submission_id)
    if previous := await key.previous(session.db, Review):
        return previous
    await check_review(session, item)
    if await session.db.reviews.find(submission_id=item.id):
        raise ConflictError("REVIEW_EXISTS", "Отзыв уже существует")
    await session.db.reviews.save(review)
    await key.remember(session.db, review)
    return review


async def update_review(
    session: Session, submission_id: UUID, changes: dict[str, object]
) -> Review:
    """Обновить указанные поля существующего отзыва."""
    session.require("professor")
    item = await session.submission(submission_id)
    await check_review(session, item)
    review = await get_review(session, submission_id)
    updated = review.model_copy(update={**changes, "updated_at": now()})
    await session.db.reviews.save(updated)
    return updated

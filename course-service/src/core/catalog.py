"""Сценарии управления курсами, зачислением и заданиями."""

from uuid import UUID

from src.core.access import Session
from src.core.errors import ConflictError, InputError, NotFoundError
from src.core.idempotency import PostKey
from src.core.models import Assignment, Course, Enrollment, now


async def courses(session: Session, status: str | None = None) -> list[Course]:
    """Отобрать доступные курсы до разбиения на страницы."""
    user = session.user
    rows = await session.db.courses.find()
    if user.role == "professor":
        rows = [c for c in rows if c.teacher_id == user.id]
    if user.role == "student":
        links = await session.db.enrollments.find(student_id=user.id)
        allowed = {link.course_id for link in links}
        rows = [c for c in rows if c.id in allowed and c.status != "DRAFT"]
    return [c for c in rows if status is None or c.status == status]


async def create_course(session: Session, course: Course, key: PostKey) -> Course:
    """Только администратор создаёт курс и назначает преподавателя."""
    session.require("admin")
    if previous := await key.previous(session.db, Course):
        return previous
    await session.db.courses.save(course)
    await key.remember(session.db, course)
    return course


async def update_course(session: Session, course_id: UUID, changes: dict[str, object]) -> Course:
    """Редактировать доступный курс."""
    session.require("admin", "professor")
    course = await session.course(course_id)
    updated = course.model_copy(update={**changes, "updated_at": now()})
    await session.db.courses.save(updated)
    return updated


async def delete_course(session: Session, course_id: UUID) -> None:
    """Удалить существующий курс."""
    session.require("admin")
    await session.course(course_id)
    await session.db.courses.delete(course_id)


async def students(session: Session, course_id: UUID) -> list[UUID]:
    """Список студентов доступен администрации и преподавателю курса."""
    session.require("admin", "professor")
    await session.course(course_id)
    return [row.student_id for row in await session.db.enrollments.find(course_id=course_id)]


async def enroll(session: Session, link: Enrollment, key: PostKey) -> Enrollment:
    """Повторная запись с новым ключом запрещена."""
    session.require("admin")
    await session.course(link.course_id)
    if previous := await key.previous(session.db, Enrollment):
        return previous
    if await session.db.enrollments.find(course_id=link.course_id, student_id=link.student_id):
        raise ConflictError("ALREADY_ENROLLED", "Студент уже записан на курс")
    await session.db.enrollments.save(link)
    await key.remember(session.db, link)
    return link


async def remove_student(session: Session, course_id: UUID, student_id: UUID) -> None:
    """Прекратить доступ студента, сохранив историю его работ."""
    session.require("admin")
    await session.course(course_id)
    links = await session.db.enrollments.find(course_id=course_id, student_id=student_id)
    if not links:
        raise NotFoundError("ENROLLMENT_NOT_FOUND", "Студент не записан на курс")
    await session.db.enrollments.delete(links[0].id)


async def assignments(session: Session, course_id: UUID | None) -> list[Assignment]:
    """Ограничить выдачу курсами пользователя без запроса на каждое задание."""
    allowed = {course.id for course in await courses(session)}
    rows = await session.db.assignments.find()
    return [row for row in rows if row.course_id in allowed and course_id in (None, row.course_id)]


def check_dates(item: Assignment) -> None:
    """Проверять пару дат и при создании, и при частичном изменении."""
    if item.date_start > item.date_end:
        raise InputError("VALIDATION_ERROR", "Начало задания позже его окончания")


async def create_assignment(session: Session, item: Assignment, key: PostKey) -> Assignment:
    """Создать задание в курсе преподавателя."""
    session.require("professor")
    await session.course(item.course_id)
    if previous := await key.previous(session.db, Assignment):
        return previous
    check_dates(item)
    await session.db.assignments.save(item)
    await key.remember(session.db, item)
    return item


async def update_assignment(
    session: Session, assignment_id: UUID, changes: dict[str, object]
) -> Assignment:
    """Проверить итоговое состояние, включая неизменённые поля."""
    session.require("professor")
    item = await session.assignment(assignment_id)
    updated = item.model_copy(update={**changes, "updated_at": now()})
    check_dates(updated)
    if updated.attempts_limit < item.attempts_limit or updated.date_end > item.date_end:
        works = await session.db.submissions.find(assignment_id=item.id)
        if any(work.attempt > updated.attempts_limit for work in works):
            raise ConflictError("ATTEMPTS_USED", "Лимит меньше числа уже сданных работ")
        if item.date_end < now().date() <= updated.date_end:
            work_ids = {work.id for work in works}
            if any(row.submission_id in work_ids for row in await session.db.reviews.find()):
                raise ConflictError("ALREADY_GRADED", "После оценки нельзя возобновить приём")
    await session.db.assignments.save(updated)
    return updated


async def delete_assignment(session: Session, assignment_id: UUID) -> None:
    """Удалить задание своего курса."""
    session.require("professor")
    await session.assignment(assignment_id)
    await session.db.assignments.delete(assignment_id)

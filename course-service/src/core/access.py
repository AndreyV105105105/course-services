"""Проверки роли и принадлежности конкретному курсу."""

from dataclasses import dataclass
from uuid import UUID

from src.core.errors import ForbiddenError, NotFoundError
from src.core.memory import MemoryStore
from src.core.models import Assignment, Course, Submission, User


@dataclass
class Session:
    """Доступ пользователя к данным текущей операции."""

    user: User
    db: MemoryStore

    def require(self, *roles: str) -> None:
        """Проверить, входит ли роль пользователя в список разрешённых."""
        if self.user.role not in roles:
            raise ForbiddenError()

    async def course(self, course_id: UUID) -> Course:
        """Преподаватель видит свои курсы, студент — те, куда записан."""
        course = await self.db.courses.get(course_id)
        if course is None:
            raise NotFoundError("COURSE_NOT_FOUND", "Курс не найден")
        if self.user.role == "professor" and course.teacher_id != self.user.id:
            raise ForbiddenError()
        if self.user.role == "student":
            enrolled = await self.db.enrollments.find(course_id=course_id, student_id=self.user.id)
            if not enrolled or course.status == "DRAFT":
                raise ForbiddenError()
        return course

    async def assignment(self, assignment_id: UUID) -> Assignment:
        """Задание наследует права доступа к курсу."""
        item = await self.db.assignments.get(assignment_id)
        if item is None:
            raise NotFoundError("ASSIGNMENT_NOT_FOUND", "Задание не найдено")
        await self.course(item.course_id)
        return item

    async def submission(self, submission_id: UUID) -> Submission:
        """Студент может открыть только свою попытку."""
        item = await self.db.submissions.get(submission_id)
        if item is None:
            raise NotFoundError("SUBMISSION_NOT_FOUND", "Сдача не найдена")
        if self.user.role == "student" and item.student_id != self.user.id:
            raise ForbiddenError()
        await self.assignment(item.assignment_id)
        return item

"""HTTP-интерфейс курсов и заданий."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field

from src.core import catalog
from src.core.models import Assignment, Course, CourseStatus, Enrollment, Resource
from src.web.dependencies import Context, Key
from src.web.inputs import AssignmentCreate, AssignmentUpdate, CourseCreate, CourseUpdate

router = APIRouter(prefix="/api/v1")
ItemId = Annotated[UUID, Path(alias="id")]


class Page(BaseModel):
    """Положение страницы в выдаче."""

    limit: int
    offset: int
    total: int


class Result[T](BaseModel):
    """Доступные записи и число строк до обрезки."""

    data: list[T]
    pagination: Page


class Options(BaseModel):
    """Параметры запроса списка."""

    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    sort: Literal["created_at:desc", "created_at:asc"] = "created_at:desc"

    def page[T: Resource](self, items: list[T]) -> Result[T]:
        """При совпадении дат выбираем стабильный порядок по UUID."""
        items.sort(key=lambda row: (row.created_at, row.id), reverse=self.sort == "created_at:desc")
        return Result(
            data=items[self.offset : self.offset + self.limit],
            pagination=Page(total=len(items), limit=self.limit, offset=self.offset),
        )


class CourseStudents(BaseModel):
    """Состав курса."""

    course_id: UUID
    students_ids: list[UUID]


class StudentLink(BaseModel):
    """Публичные поля записи на курс."""

    course_id: UUID
    student_id: UUID


@router.get("/courses", tags=["Courses"])
async def list_courses(
    session: Context, options: Annotated[Options, Depends()], status: CourseStatus | None = None
) -> Result[Course]:
    """Доступные пользователю курсы."""
    return options.page(await catalog.courses(session, status))


@router.post("/courses", status_code=201, tags=["Courses"])
async def create_course(body: CourseCreate, session: Context, key: Key) -> Course:
    """Создать курс и назначить преподавателя."""
    course = Course.model_validate(body.model_dump())
    return await catalog.create_course(session, course, key)


@router.get("/courses/{id}", tags=["Courses"])
async def get_course(course_id: ItemId, session: Context) -> Course:
    """Получить курс."""
    return await session.course(course_id)


@router.patch("/courses/{id}", tags=["Courses"])
async def update_course(course_id: ItemId, body: CourseUpdate, session: Context) -> Course:
    """Изменить курс."""
    return await catalog.update_course(session, course_id, body.model_dump(exclude_unset=True))


@router.delete("/courses/{id}", status_code=204, tags=["Courses"])
async def delete_course(course_id: ItemId, session: Context) -> None:
    """Удалить курс."""
    await catalog.delete_course(session, course_id)


@router.get("/courses/{id}/students", tags=["Courses"])
async def get_students(course_id: ItemId, session: Context) -> CourseStudents:
    """Получить список студентов."""
    return CourseStudents(
        course_id=course_id, students_ids=await catalog.students(session, course_id)
    )


@router.post("/courses/{id}/students/{student_id}", status_code=201, tags=["Courses"])
async def enroll_student(
    course_id: ItemId, student_id: UUID, session: Context, key: Key
) -> StudentLink:
    """Записать студента на курс."""
    link = Enrollment(course_id=course_id, student_id=student_id)
    saved = await catalog.enroll(session, link, key)
    return StudentLink(course_id=saved.course_id, student_id=saved.student_id)


@router.delete("/courses/{id}/students/{student_id}", status_code=204, tags=["Courses"])
async def remove_student(course_id: ItemId, student_id: UUID, session: Context) -> None:
    """Исключить студента с курса."""
    await catalog.remove_student(session, course_id, student_id)


@router.get("/assignments", tags=["Assignments"])
async def list_assignments(
    session: Context, options: Annotated[Options, Depends()], course_id: UUID | None = None
) -> Result[Assignment]:
    """Доступные пользователю задания."""
    return options.page(await catalog.assignments(session, course_id))


@router.post("/assignments", status_code=201, tags=["Assignments"])
async def create_assignment(body: AssignmentCreate, session: Context, key: Key) -> Assignment:
    """Добавить задание."""
    task = Assignment.model_validate(body.model_dump(mode="json"))
    return await catalog.create_assignment(session, task, key)


@router.get("/assignments/{id}", tags=["Assignments"])
async def get_assignment(assignment_id: ItemId, session: Context) -> Assignment:
    """Получить задание."""
    return await session.assignment(assignment_id)


@router.patch("/assignments/{id}", tags=["Assignments"])
async def update_assignment(
    assignment_id: ItemId, body: AssignmentUpdate, session: Context
) -> Assignment:
    """Изменить задание."""
    changes = body.model_dump(exclude_unset=True)
    if body.materials_url:
        changes["materials_url"] = str(body.materials_url)
    return await catalog.update_assignment(session, assignment_id, changes)


@router.delete("/assignments/{id}", status_code=204, tags=["Assignments"])
async def delete_assignment(assignment_id: ItemId, session: Context) -> None:
    """Удалить задание."""
    await catalog.delete_assignment(session, assignment_id)

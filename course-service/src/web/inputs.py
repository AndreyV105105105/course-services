"""Схемы входных данных по openapi.yaml."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator
from pydantic.json_schema import SkipJsonSchema

from src.core.models import CourseStatus, ReviewStatus

Title = Annotated[str, Field(min_length=1, max_length=255)]
Text = Annotated[str, Field(min_length=1, max_length=4096)]
CourseTitle = Annotated[str, Field(min_length=15, max_length=255)]
Description = Annotated[str, Field(min_length=32, max_length=4096)]
Limit = Annotated[int, Field(ge=3, le=10, strict=True)]
Mark = Annotated[float, Field(ge=0, le=100, strict=True)]


class Input(BaseModel):
    """Запрещаем незнакомые поля и обрезаем пробелы по краям."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Changes(Input):
    """В PATCH передают хотя бы одно поле с непустым значением."""

    model_config = ConfigDict(json_schema_extra={"minProperties": 1})

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        """Отличаем пропуск поля от явного null."""
        fields = self.model_dump(exclude_unset=True)
        if not fields or None in fields.values():
            raise ValueError("Передайте изменения без null")
        return self


class CourseCreate(Input):
    """Новый курс."""

    title: CourseTitle
    description: Description
    teacher_id: UUID
    status: CourseStatus = "DRAFT"


class CourseUpdate(Changes):
    """Назначенный преподаватель не меняется."""

    # None отмечает пропуск поля в Python. В JSON передавать null нельзя.
    title: CourseTitle | SkipJsonSchema[None] = None
    description: Description | SkipJsonSchema[None] = None
    status: CourseStatus | SkipJsonSchema[None] = None


class AssignmentCreate(Input):
    """Условия задания."""

    course_id: UUID
    title: Title
    description: Text
    attempts_limit: Limit = 3
    date_start: date
    date_end: date
    materials_url: HttpUrl


class AssignmentUpdate(Changes):
    """Задание остаётся в исходном курсе."""

    title: Title | SkipJsonSchema[None] = None
    description: Text | SkipJsonSchema[None] = None
    attempts_limit: Limit | SkipJsonSchema[None] = None
    date_start: date | SkipJsonSchema[None] = None
    date_end: date | SkipJsonSchema[None] = None
    materials_url: HttpUrl | SkipJsonSchema[None] = None


class SubmissionCreate(Input):
    """Автор сдачи определяется токеном."""

    assignment_id: UUID
    repository_url: HttpUrl


class ReviewCreate(Input):
    """Балл, комментарий и решение преподавателя."""

    feedback: Text
    mark: Mark
    status: ReviewStatus


class ReviewUpdate(Changes):
    """Изменения ручной оценки."""

    feedback: Text | SkipJsonSchema[None] = None
    mark: Mark | SkipJsonSchema[None] = None
    status: ReviewStatus | SkipJsonSchema[None] = None


class CheckEvent(Input):
    """Уведомление от системы проверки."""

    event_id: UUID
    submission_id: UUID
    status: Literal["COMPLETED", "FAILED"]
    mark: Mark | None = None

    @model_validator(mode="after")
    def check_mark(self) -> Self:
        """Успешная проверка всегда имеет числовой результат."""
        if (self.status == "COMPLETED") != (self.mark is not None):
            raise ValueError("Балл нужен только для COMPLETED")
        return self

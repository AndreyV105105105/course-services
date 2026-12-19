"""Данные курса и его проверки. Ссылки на пользователей храним как UUID из JWT."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def now() -> datetime:
    """Все отметки времени записываем в UTC."""
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """SQLite при чтении не возвращает часовой пояс."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


Timestamp = Annotated[datetime, AfterValidator(as_utc)]
CourseStatus = Literal["DRAFT", "ACTIVE", "CLOSED"]
ReviewStatus = Literal["PASSED", "FAILED"]


class User(BaseModel):
    """Проверенные данные о вызывающем пользователе."""

    id: UUID
    role: Literal["admin", "professor", "student"]


class Record(BaseModel):
    """Запись с собственным идентификатором."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID = Field(default_factory=uuid4)


class Resource(Record):
    """Ресурс с датами создания и последнего изменения."""

    # В ответе присутствуют и поля, которые сервер заполняет автоматически.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    created_at: Timestamp = Field(default_factory=now)
    updated_at: Timestamp = Field(default_factory=now)


class Course(Resource):
    """Курс ведёт один преподаватель."""

    title: str
    description: str
    teacher_id: UUID
    status: CourseStatus = "DRAFT"


class Enrollment(Record):
    """Запись студента на курс."""

    course_id: UUID
    student_id: UUID


class Assignment(Resource):
    """Задание с периодом приёма решений."""

    course_id: UUID
    title: str
    description: str
    attempts_limit: int = Field(default=3, ge=3, le=10)
    date_start: date
    date_end: date
    materials_url: str


class Submission(Resource):
    """Одна попытка сдачи."""

    assignment_id: UUID
    student_id: UUID
    repository_url: str
    submitted_at: Timestamp = Field(default_factory=now)
    attempt: int
    status: Literal["SUBMITTED", "PROCESSING", "COMPLETED", "FAILED"] = "SUBMITTED"
    auto_mark: float | None = Field(default=None, ge=0, le=100)


class Review(Resource):
    """Итоговый отзыв преподавателя."""

    submission_id: UUID
    type: Literal["manual"] = "manual"
    feedback: str
    mark: float = Field(ge=0, le=100)
    status: ReviewStatus


class Idempotency(Record):
    """Отпечаток запроса и ответ на первый успешный POST."""

    digest: str
    response: str


class Outbox(Record):
    """Заявка на проверку, сохранённая вместе с попыткой."""

    submission_id: UUID
    repository_url: str
    sent: bool = False


class Receipt(Record):
    """Идентификатор и отпечаток принятого уведомления."""

    digest: str

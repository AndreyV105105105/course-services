"""Таблицы сервиса. Внешние ключи отвечают за связи и удаление дочерних записей."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(AsyncAttrs, DeclarativeBase):
    """Каждая запись получает UUID из модели предметной области."""

    id: Mapped[UUID] = mapped_column(primary_key=True)


class Timestamps:
    """Время создания и последнего изменения в UTC."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CourseRow(Timestamps, Base):
    """Курс и его задания."""

    __tablename__ = "courses"

    title: Mapped[str]
    description: Mapped[str]
    teacher_id: Mapped[UUID] = mapped_column(index=True)
    status: Mapped[str]
    assignments: Mapped[list[AssignmentRow]] = relationship(passive_deletes="all")


class AssignmentRow(Timestamps, Base):
    """Задание со сроками сдачи и лимитом попыток."""

    __tablename__ = "assignments"
    __table_args__ = (
        CheckConstraint("attempts_limit BETWEEN 3 AND 10"),
        CheckConstraint("date_start <= date_end"),
    )

    course_id: Mapped[UUID] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str]
    description: Mapped[str]
    attempts_limit: Mapped[int]
    date_start: Mapped[date]
    date_end: Mapped[date]
    materials_url: Mapped[str]


class EnrollmentRow(Base):
    """Один студент может записаться на курс только один раз."""

    __tablename__ = "enrollments"
    __table_args__ = (UniqueConstraint("course_id", "student_id"),)

    course_id: Mapped[UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    student_id: Mapped[UUID] = mapped_column(index=True)


class SubmissionRow(Timestamps, Base):
    """Попытка студента по конкретному заданию."""

    __tablename__ = "submissions"
    __table_args__ = (
        UniqueConstraint("assignment_id", "student_id", "attempt"),
        CheckConstraint("attempt >= 1"),
    )

    assignment_id: Mapped[UUID] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"))
    student_id: Mapped[UUID]
    repository_url: Mapped[str]
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str]
    auto_mark: Mapped[float | None]
    attempt: Mapped[int]


class ReviewRow(Timestamps, Base):
    """Единственное итоговое заключение по сдаче."""

    __tablename__ = "reviews"

    submission_id: Mapped[UUID] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), unique=True
    )
    type: Mapped[str]
    feedback: Mapped[str]
    mark: Mapped[float]
    status: Mapped[str]


class OutboxRow(Base):
    """Событие, которое нужно передать на проверку."""

    __tablename__ = "outbox"

    submission_id: Mapped[UUID] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), index=True
    )
    repository_url: Mapped[str]
    sent: Mapped[bool]


class IdempotencyRow(Base):
    """Отпечаток POST-запроса и сохранённый ответ."""

    __tablename__ = "idempotency_keys"

    digest: Mapped[str]
    response: Mapped[str]


class ReceiptRow(Base):
    """Идентификатор и отпечаток обработанного уведомления."""

    __tablename__ = "receipts"

    digest: Mapped[str]

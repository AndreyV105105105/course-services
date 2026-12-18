"""Маршруты попыток, итоговых оценок и уведомлений."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request

from src.core import submissions
from src.core.access import Session
from src.core.models import Receipt, Review, Submission
from src.db.database import Database
from src.integrations.client import ArtifactClient
from src.web.dependencies import Actor, Context, Key, Store, verify_signature
from src.web.inputs import CheckEvent, ReviewCreate, ReviewUpdate, SubmissionCreate

router = APIRouter(prefix="/api/v1")
SubmissionId = Annotated[UUID, Path(alias="id")]


@router.post("/submissions", status_code=201, tags=["Submissions"])
async def create_submission(body: SubmissionCreate, session: Context, key: Key) -> Submission:
    """Отправить ссылку на репозиторий."""
    return await submissions.submit(session, body.assignment_id, str(body.repository_url), key)


@router.get("/submissions/{id}", tags=["Submissions"])
async def get_submission(submission_id: SubmissionId, session: Context) -> Submission:
    """Узнать статус попытки."""
    return await session.submission(submission_id)


@router.get("/submissions/{id}/artifacts", tags=["Submissions"])
async def get_artifacts(
    submission_id: SubmissionId, user: Actor, request: Request
) -> dict[str, list[str]]:
    """Проверить доступ перед запросом во внешнее хранилище."""
    database: Database = request.app.state.database
    async with database.uow() as db:
        await Session(user, db).submission(submission_id)
    client: ArtifactClient = request.app.state.client
    return {"artifacts": await client.get_artifacts(submission_id)}


@router.get("/submissions/{id}/review", tags=["Reviews"])
async def get_review(submission_id: SubmissionId, session: Context) -> Review:
    """Получить отзыв преподавателя."""
    return await submissions.get_review(session, submission_id)


@router.post("/submissions/{id}/review", status_code=201, tags=["Reviews"])
async def create_review(
    submission_id: SubmissionId, body: ReviewCreate, session: Context, key: Key
) -> Review:
    """Оценить лучшую попытку."""
    review = Review.model_validate({"submission_id": submission_id, **body.model_dump()})
    return await submissions.create_review(session, review, key)


@router.patch("/submissions/{id}/review", tags=["Reviews"])
async def update_review(
    submission_id: SubmissionId, body: ReviewUpdate, session: Context
) -> Review:
    """Исправить оценку или отзыв."""
    return await submissions.update_review(
        session, submission_id, body.model_dump(exclude_unset=True)
    )


@router.post("/webhooks/checks", tags=["Webhooks"])
async def receive_check(
    body: CheckEvent, digest: Annotated[str, Depends(verify_signature)], store: Store
) -> dict[str, bool]:
    """Принять подписанный результат проверки."""
    receipt = Receipt(id=body.event_id, digest=digest)
    await submissions.finish_check(store, receipt, body.submission_id, body.mark)
    return {"received": True}

"""Учебное HTTP-хранилище. Отчёт имитируется, код студента не запускается."""

import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel

app = FastAPI(title="Демонстрационное хранилище отчётов")


class Check(BaseModel):
    """Заявка на проверку, полученная из course-service."""

    submission_id: UUID
    repository_url: str


events: dict[UUID, Check] = {}


@app.post("/checks", status_code=204)
async def accept_check(check: Check, idempotency_key: Annotated[UUID, Header()]) -> Response:
    """Одна запись на ключ события. Повтор с другим телом запрещён."""
    if idempotency_key in events and events[idempotency_key] != check:
        raise HTTPException(409, "Конфликт ключа события")
    events[idempotency_key] = check
    return Response(status_code=204)


def ensure_known(submission_id: UUID) -> None:
    """Хранилище выдаёт отчёты только по полученным заявкам."""
    if not any(event.submission_id == submission_id for event in events.values()):
        raise HTTPException(404, "Заявка не найдена")


@app.get("/submissions/{submission_id}/artifacts")
async def artifacts(submission_id: UUID, request: Request) -> dict[str, list[str]]:
    """Имитация чтения из хранилища для опыта с конкурентностью."""
    ensure_known(submission_id)
    await asyncio.sleep(0.1)
    url = request.url_for("report", submission_id=str(submission_id))
    return {"artifacts": [str(url)]}


@app.get("/reports/{submission_id}")
async def report(submission_id: UUID) -> dict[str, str | UUID]:
    """Демонстрационный отчёт без данных реальной проверки."""
    ensure_known(submission_id)
    return {"submission_id": submission_id, "message": "Демонстрационный отчёт"}

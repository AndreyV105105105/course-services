"""Учебное HTTP-хранилище. Отчёт имитируется, код студента не запускается."""

import asyncio
from uuid import UUID

from fastapi import FastAPI, Request

app = FastAPI(title="Демонстрационное хранилище отчётов")


@app.get("/submissions/{submission_id}/artifacts")
async def artifacts(submission_id: UUID, request: Request):
    """Имитация чтения из хранилища для опыта с конкурентностью."""
    await asyncio.sleep(0.1)
    url = request.url_for("report", submission_id=str(submission_id))
    return {"artifacts": [str(url)]}


@app.get("/reports/{submission_id}")
async def report(submission_id: UUID):
    """Демонстрационный отчёт без данных реальной проверки."""
    return {"submission_id": submission_id, "message": "Демонстрационный отчёт"}

"""Асинхронное чтение ссылок на отчёты."""

import asyncio
from uuid import UUID

import httpx
from pydantic import BaseModel, HttpUrl, ValidationError


class ExternalError(Exception):
    """Хранилище недоступно или прислало некорректный ответ."""


class ExternalTimeoutError(ExternalError):
    """Истекло время ожидания хранилища."""


class ArtifactList(BaseModel):
    """Формат данных внешнего хранилища."""

    artifacts: list[HttpUrl]


class ArtifactClient:
    """Один HTTP-клиент и общий лимит одновременных запросов на приложение."""

    def __init__(self, url: str, timeout: float, concurrency: int) -> None:
        self._http = httpx.AsyncClient(base_url=url, timeout=timeout, trust_env=False)
        self._timeout = timeout
        self._slots = asyncio.Semaphore(concurrency)

    async def close(self) -> None:
        """Освободить соединения при остановке приложения."""
        await self._http.aclose()

    async def get_artifacts(self, submission_id: UUID) -> list[str]:
        """Ограничить время ожидания вместе с очередью на семафоре."""
        try:
            async with asyncio.timeout(self._timeout), self._slots:
                response = await self._http.get(f"/submissions/{submission_id}/artifacts")
                response.raise_for_status()
                result = ArtifactList.model_validate_json(response.content)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise ExternalTimeoutError("Хранилище не ответило вовремя") from exc
        except (httpx.HTTPError, ValidationError) as exc:
            raise ExternalError("Не удалось получить отчёт") from exc
        return [str(url) for url in result.artifacts]

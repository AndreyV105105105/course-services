"""Отправка заявок и чтение внешних отчётов по HTTP."""

import asyncio
from dataclasses import dataclass
from time import monotonic
from typing import Literal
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


@dataclass(frozen=True)
class RetryPolicy:
    """Число повторов, порог отказов и пауза перед пробным запросом."""

    retries: int = 2
    threshold: int = 3
    cooldown: float = 10.0


class CircuitBreaker:
    """После серии сбоев разрешить только один пробный вызов по окончании паузы."""

    def __init__(self, policy: RetryPolicy) -> None:
        self.policy = policy
        self.failures = 0
        self.retry_at = 0.0
        self.probing = False

    def start(self) -> None:
        """Пока цепь разомкнута, возвращаем ошибку без обращения к сети."""
        if self.probing or monotonic() < self.retry_at:
            raise ExternalError("Вызовы хранилища временно приостановлены")
        self.probing = self.failures >= self.policy.threshold

    def failed(self) -> None:
        """Считаем один сбой на весь вызов с повторами."""
        self.failures += 1
        if self.failures >= self.policy.threshold:
            self.retry_at = monotonic() + self.policy.cooldown

    def succeeded(self) -> None:
        """Связь с хранилищем восстановлена."""
        self.failures = 0
        self.retry_at = 0.0


class ArtifactClient:
    """Один HTTP-клиент и общий лимит одновременных запросов на приложение."""

    def __init__(
        self, url: str, timeout: float, concurrency: int, policy: RetryPolicy | None = None
    ) -> None:
        self._http = httpx.AsyncClient(base_url=url, timeout=timeout, trust_env=False)
        self._timeout = timeout
        self._slots = asyncio.Semaphore(concurrency)
        self._breaker = CircuitBreaker(policy or RetryPolicy())

    async def close(self) -> None:
        """Освободить соединения при остановке приложения."""
        await self._http.aclose()

    async def _send(self, request: httpx.Request) -> httpx.Response:
        """Повторяем временные сетевые ошибки и ответы 5xx."""
        attempt = 0
        while True:
            try:
                response = await self._http.send(request)
                if response.status_code < 500:
                    return response
                response.raise_for_status()
            except httpx.HTTPError:
                if attempt >= self._breaker.policy.retries:
                    raise
                await asyncio.sleep(0.05 * 2**attempt)
                attempt += 1

    async def request(
        self,
        method: Literal["GET", "POST"],
        path: str,
        *,
        event_id: UUID | None = None,
        payload: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Общий таймаут включает ожидание места, отправку и все повторы."""
        if method == "POST" and event_id is None:
            raise ValueError("Для повтора POST нужен идентификатор события")
        headers = {"Idempotency-Key": str(event_id)} if event_id else {}
        request = self._http.build_request(method, path, headers=headers, json=payload)
        self._breaker.start()
        try:
            async with asyncio.timeout(self._timeout), self._slots:
                response = await self._send(request)
        except (TimeoutError, httpx.TimeoutException) as exc:
            self._breaker.failed()
            raise ExternalTimeoutError("Хранилище не ответило вовремя") from exc
        except httpx.HTTPError as exc:
            self._breaker.failed()
            raise ExternalError("Сбой хранилища отчётов") from exc
        finally:
            self._breaker.probing = False
        self._breaker.succeeded()
        if not response.is_success:
            raise ExternalError(f"Хранилище вернуло HTTP {response.status_code}")
        return response

    async def get_artifacts(self, submission_id: UUID) -> list[str]:
        """Проверить ответ хранилища и вернуть только ссылки на отчёты."""
        response = await self.request("GET", f"/submissions/{submission_id}/artifacts")
        try:
            result = ArtifactList.model_validate_json(response.content)
        except ValidationError as exc:
            raise ExternalError("Неверный формат отчёта") from exc
        return [str(url) for url in result.artifacts]

    async def request_check(self, event_id: UUID, submission_id: UUID, repository_url: str) -> None:
        """При повторной доставке сохраняем исходный идентификатор события."""
        await self.request(
            "POST",
            "/checks",
            event_id=event_id,
            payload={"submission_id": str(submission_id), "repository_url": repository_url},
        )

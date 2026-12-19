"""Сопоставление запроса с логами и единое представление ошибок."""

import logging
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from src.core.errors import AuthError, ConflictError, ForbiddenError, InputError, NotFoundError
from src.integrations.client import ExternalError, ExternalTimeoutError

logger = logging.getLogger(__name__)
STATUS = {
    AuthError: 401,
    ForbiddenError: 403,
    NotFoundError: 404,
    ConflictError: 409,
    InputError: 422,
    ExternalError: 503,
    ExternalTimeoutError: 504,
}


async def correlate(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Передать клиенту тот же UUID, который попадёт в журнал."""
    request_id = str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info("%s %s %s %s", request_id, request.method, request.url.path, response.status_code)
    return response


async def problem(request: Request, exc: Exception) -> Response:
    """Скрыть внутренние детали реализации и выделить машинный код."""
    code = getattr(exc, "code", "EXTERNAL_ERROR")
    message = str(exc)
    status = STATUS.get(type(exc), 422)
    headers = {"WWW-Authenticate": "Bearer"} if code.startswith("TOKEN_") else {}
    if isinstance(exc, HTTPException):
        if not request.url.path.startswith("/api/v1/"):
            return await http_exception_handler(request, exc)
        status = exc.status_code
        code = {405: "METHOD_NOT_ALLOWED", 429: "RATE_LIMITED"}.get(status, "HTTP_ERROR")
        message = str(exc.detail)
        headers.update(exc.headers or {})
    if isinstance(exc, RequestValidationError):
        code = "VALIDATION_ERROR"
        error = exc.errors()[0]
        field = ".".join(map(str, error["loc"]))
        message = f"Проверьте поле {field}. {error['msg']}"
    error_body = {
        "code": code,
        "message": message,
        "path": request.url.path,
        "status": status,
        "request_id": request.state.request_id,
    }
    return JSONResponse(
        {"error": error_body},
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )

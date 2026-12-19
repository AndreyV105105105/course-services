"""Фабрика FastAPI-приложения."""

from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from src.core.config import Settings
from src.core.errors import ServiceError
from src.integrations.client import ExternalError
from src.web import catalog, submissions
from src.web.handlers import correlate, problem


def create_app(settings: Settings, routers: Iterable[APIRouter], **params: Any) -> FastAPI:
    """Создаёт приложение из настроек и подключает к нему роутеры."""
    app_params = {**settings.app.model_dump(), **params}
    app = FastAPI(**app_params)
    app.state.settings = settings
    app.middleware("http")(correlate)
    for error in (ServiceError, RequestValidationError, ExternalError, HTTPException):
        app.add_exception_handler(error, problem)
    app.include_router(catalog.router)
    app.include_router(submissions.router)
    for router in routers:
        app.include_router(router)
    document_api(app)
    return app


@lru_cache
def contract() -> dict[str, Any]:
    """Прочитать проектный контракт один раз на процесс."""
    return dict(yaml.safe_load(Path("openapi.yaml").read_text(encoding="utf-8")))


def document_api(app: FastAPI) -> None:
    """Дополнить схему FastAPI заголовками и ошибками из контракта."""
    schema = app.openapi()
    spec = contract()
    components = spec["components"]
    schema["components"]["schemas"]["ErrorResponse"] = components["schemas"]["ErrorResponse"]
    schema["components"]["responses"] = components["responses"]
    schema["components"]["headers"] = components["headers"]
    # Отсутствие подписи обрабатывает verify_signature (401), поэтому FastAPI
    # не может определить обязательность заголовка по значению по умолчанию.
    signature = components["parameters"]["Signature"]
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            route = schema["paths"][path][method]
            for parameter in route.get("parameters", []):
                if parameter["in"] == "header" and parameter["name"] == signature["name"]:
                    parameter.update(signature)
            responses = route["responses"]
            for code, response in operation["responses"].items():
                if code.startswith("2"):
                    responses[code]["headers"] = response["headers"]
                else:
                    responses[code] = response

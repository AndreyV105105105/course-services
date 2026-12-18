"""Фабрика FastAPI-приложения."""

from collections.abc import Iterable
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError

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
    for error in (ServiceError, RequestValidationError, ExternalError):
        app.add_exception_handler(error, problem)
    app.include_router(catalog.router)
    app.include_router(submissions.router)
    for router in routers:
        app.include_router(router)
    return app

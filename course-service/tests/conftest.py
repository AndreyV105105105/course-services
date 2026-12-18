import pytest
from fastapi.testclient import TestClient

from src.core.config import Settings
from src.web.app import create_app
from src.web.lifespans import lifespan_app
from src.web.routers import service_router


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        outbox_interval=None,
        database_url="sqlite+aiosqlite:///:memory:",
        jwt_secret="jwt-test-" * 5,
        webhook_secret="webhook-test-" * 4,
    )


@pytest.fixture
def routers():
    return (service_router,)


@pytest.fixture
def app(settings, routers):
    return create_app(settings, routers, lifespan=lifespan_app)


@pytest.fixture
def app_client(app):
    with TestClient(app) as client:
        yield client

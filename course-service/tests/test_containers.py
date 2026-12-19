"""Временные PostgreSQL и Redis для -m integration или RUN_CONTAINERS=1."""

import os
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from redis import Redis
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import ExecWaitStrategy

from src.core.config import get_settings
from src.integrations.cache import course_key
from src.web.app import create_app
from src.web.lifespans import lifespan_app
from tests.test_api import COURSE, COURSES, STUDENT, created, headers

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def infrastructure(pytestconfig):
    """Docker выбирает свободные порты. Тестовые данные удаляются вместе с контейнерами."""
    if pytestconfig.getoption("markexpr") != "integration" and os.getenv("RUN_CONTAINERS") != "1":
        pytest.skip(
            "Для Testcontainers запустите Docker и укажите -m integration или RUN_CONTAINERS=1"
        )
    password = token_hex(16)
    db = (
        DockerContainer("postgres:19-alpine")
        .with_env("POSTGRES_PASSWORD", password)
        .with_exposed_ports(5432)
        .waiting_for(ExecWaitStrategy(["pg_isready", "-h", "127.0.0.1", "-U", "postgres"]))
    )
    cache = (
        DockerContainer("redis:7-alpine")
        .with_command(["redis-server", "--requirepass", password])
        .with_env("REDISCLI_AUTH", password)
        .with_exposed_ports(6379)
        .waiting_for(ExecWaitStrategy(["redis-cli", "ping"]))
    )
    with db, cache:
        db_address = f"{db.get_container_host_ip()}:{db.get_exposed_port(5432)}"
        cache_address = f"{cache.get_container_host_ip()}:{cache.get_exposed_port(6379)}"
        database_url = f"postgresql+asyncpg://postgres:{password}@{db_address}/postgres"
        redis_url = f"redis://:{password}@{cache_address}/0"
        with pytest.MonkeyPatch.context() as env:
            env.setenv("DATABASE_URL", database_url)
            get_settings.cache_clear()
            try:
                command.upgrade(Config("alembic.ini"), "head")
            finally:
                get_settings.cache_clear()
        yield database_url, redis_url


@pytest.fixture
def services(infrastructure, settings, routers):
    settings.database_url, settings.redis_url = infrastructure
    settings.outbox_interval = None
    settings.cache_enabled = True
    settings.cache_ttl = 90
    settings.rate_limit = 15
    settings.rate_window = 60
    app = create_app(settings, routers, lifespan=lifespan_app)
    with TestClient(app) as client, Redis.from_url(settings.redis_url) as redis:
        yield client, redis


def test_course_cache_and_access(services, settings):
    client, redis = services
    admin = headers()
    student = headers("student")
    cid = created(client.post(COURSES, json=COURSE, headers=admin))
    url = f"{COURSES}/{cid}"
    key = course_key(UUID(cid))

    first = client.get(url, headers=admin)
    assert first.status_code == 200 and first.headers["X-Cache"] == "MISS"
    assert 0 < redis.ttl(key) <= settings.cache_ttl
    repeated = client.get(url, headers=admin)
    assert repeated.headers["X-Cache"] == "HIT"
    assert repeated.json() == first.json()

    # Наличие общей карточки в Redis не даёт прав на курс.
    assert client.get(url, headers=student).status_code == 403
    enrollment = f"{url}/students/{STUDENT}"
    assert client.post(enrollment, headers=headers()).status_code == 201
    assert client.get(url, headers=student).status_code == 200
    assert client.delete(enrollment, headers=admin).status_code == 204
    assert client.get(url, headers=student).status_code == 403

    patch = client.patch(url, json={"status": "CLOSED"}, headers=admin)
    assert patch.status_code == 200
    assert not redis.exists(key)
    refreshed = client.get(url, headers=admin)
    assert refreshed.headers["X-Cache"] == "MISS"
    assert refreshed.json()["status"] == "CLOSED"
    assert client.delete(url, headers=admin).status_code == 204
    assert not redis.exists(key)


def test_redis_rate_limit(services, settings, monkeypatch):
    client, redis = services
    # Фиксируем начало окна, чтобы счётчик не сбросился посреди теста.
    monkeypatch.setattr("src.integrations.cache.time", lambda: 60)
    user_id = uuid4()
    auth = headers("student", user=str(user_id))
    for _ in range(settings.rate_limit):
        assert client.get(COURSES, headers=auth).status_code == 200
    blocked = client.get(COURSES, headers=auth)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) == settings.rate_window
    assert 0 < redis.ttl(f"course:limit:{user_id}:1") <= settings.rate_window
    assert client.get(COURSES, headers=headers("student", user=str(uuid4()))).status_code == 200
    monkeypatch.setattr("src.integrations.cache.time", lambda: 120)
    assert client.get(COURSES, headers=auth).status_code == 200

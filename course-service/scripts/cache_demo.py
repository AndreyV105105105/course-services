"""Сравнить число SELECT при повторных обращениях через один и тот же API."""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import event

from src.core.config import Settings
from src.web.app import create_app
from src.web.lifespans import lifespan_app
from tests.test_api import COURSE, COURSES, created, headers


def measure(enabled: bool) -> None:
    """Изолировать опыт от рабочих курсов и использовать отдельный UUID."""
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        jwt_secret="jwt-test-" * 5,
        outbox_interval=None,
        cache_enabled=enabled,
    )
    if not settings.redis_url:
        raise ValueError("Для опыта задайте REDIS_URL")
    auth = headers(user=str(uuid4()))
    app = create_app(settings, (), lifespan=lifespan_app)
    reads = 0

    def count(_conn, _cursor, statement, _params, _context, _many):
        nonlocal reads
        if statement.lstrip().upper().startswith("SELECT"):
            reads += 1

    with TestClient(app) as client:
        key = created(client.post(COURSES, json=COURSE, headers=auth))
        path = f"{COURSES}/{key}"
        event.listen(app.state.database.engine.sync_engine, "before_cursor_execute", count)
        states = []
        for _ in range(5):
            result = client.get(path, headers=auth)
            assert result.json()["id"] == key
            states.append(result.headers["X-Cache"])
        print(f"CACHE_ENABLED={enabled}, {reads} SELECT, {', '.join(states)}")
        assert reads == (1 if enabled else 5)
        assert client.patch(path, json={"status": "CLOSED"}, headers=auth).status_code == 200
        current = client.get(path, headers=auth)
        assert current.json()["status"] == "CLOSED"
        print("После PATCH", current.headers["X-Cache"], current.json()["status"])
        assert client.delete(path, headers=auth).status_code == 204
        assert client.get(path, headers=auth).status_code == 404


if __name__ == "__main__":
    measure(False)
    measure(True)

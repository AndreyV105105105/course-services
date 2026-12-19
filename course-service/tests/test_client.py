"""Ограничение конкурентности и времени ожидания хранилища."""

import asyncio
import socket
import subprocess
import sys
import time
from contextlib import suppress
from uuid import uuid4

import httpx
import pytest

from scripts.artifact_server import app, events
from src.integrations.client import ArtifactClient, ExternalError, ExternalTimeoutError, RetryPolicy


@pytest.fixture
async def storage(monkeypatch):
    """Подменяем транспорт HTTPX, сохраняя настоящий код клиента."""
    original = httpx.AsyncClient
    clients = []

    def build(handler, **params):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=transport, **kw))
        client = ArtifactClient("http://storage", **params)
        clients.append(client)
        return client

    yield build
    for client in clients:
        await client.close()


@pytest.mark.unit
async def test_concurrency_limit(storage):
    active = peak = 0

    async def reply(request):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(200, json={"artifacts": ["https://example.org/report"]})

    client = storage(reply, timeout=2, concurrency=2)
    results = await asyncio.gather(*(client.get_artifacts(uuid4()) for _ in range(6)))
    assert peak == 2
    assert results == [["https://example.org/report"]] * 6


@pytest.mark.unit
async def test_timeout_releases_slot(storage):
    calls = 0

    async def slow_first(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(1)
        return httpx.Response(200, json={"artifacts": []})

    client = storage(slow_first, timeout=0.05, concurrency=1)
    with pytest.raises(ExternalTimeoutError):
        await client.get_artifacts(uuid4())
    assert await client.get_artifacts(uuid4()) == []


@pytest.mark.unit
async def test_invalid_artifact_link(storage):
    async def reply(request):
        return httpx.Response(200, json={"artifacts": ["file:///tmp/report"]})

    client = storage(reply, timeout=1, concurrency=1)
    with pytest.raises(ExternalError):
        await client.get_artifacts(uuid4())


@pytest.mark.unit
async def test_retry_uses_the_same_key(storage):
    keys = []

    async def unstable(request):
        keys.append(request.headers["Idempotency-Key"])
        if len(keys) == 1:
            raise httpx.ConnectError("Нет соединения")
        if len(keys) == 2:
            return httpx.Response(503)
        return httpx.Response(204)

    client = storage(unstable, timeout=1, concurrency=1)
    event = uuid4()
    await client.request_check(event, uuid4(), "https://example.org/repository")
    assert keys == [str(event)] * 3


@pytest.mark.unit
async def test_no_retry_for_missing_report(storage):
    calls = 0

    async def missing(request):
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    client = storage(missing, timeout=1, concurrency=1)
    with pytest.raises(ExternalError, match="404"):
        await client.get_artifacts(uuid4())
    assert calls == 1


@pytest.mark.unit
async def test_circuit_opens_and_recovers(storage, monkeypatch):
    calls = 0

    async def recovering(request):
        nonlocal calls
        calls += 1
        if calls <= 2:
            return httpx.Response(500)
        return httpx.Response(200, json={"artifacts": []})

    now = 100
    monkeypatch.setattr("src.integrations.client.monotonic", lambda: now)
    policy = RetryPolicy(retries=0, threshold=2, cooldown=10)
    client = storage(recovering, timeout=1, concurrency=1, policy=policy)
    for _ in range(2):
        with pytest.raises(ExternalError):
            await client.get_artifacts(uuid4())
    with pytest.raises(ExternalError, match="приостановлены"):
        await client.get_artifacts(uuid4())
    assert calls == 2
    now += 11
    assert await client.get_artifacts(uuid4()) == []
    assert await client.get_artifacts(uuid4()) == []
    assert calls == 4


@pytest.mark.integration
async def test_demo_server_deduplicates_checks(monkeypatch):
    original = httpx.AsyncClient
    transport = httpx.ASGITransport(app=app)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=transport, **kw))
    client = ArtifactClient("http://storage", timeout=1, concurrency=1)
    event, submission = uuid4(), uuid4()
    try:
        for _ in range(2):
            await client.request_check(event, submission, "https://example.org/repository")
        assert len(events) == 1
        with pytest.raises(ExternalError, match="409"):
            await client.request_check(event, uuid4(), "https://example.org/repository")
        assert await client.get_artifacts(submission) == [f"http://storage/reports/{submission}"]
    finally:
        events.clear()
        await client.close()


@pytest.fixture
def unstable_server():
    """Каждый тест запускает свой экземпляр стенда из задания на свободном порту."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "scripts.unstable_server:app",
        "--host",
        host,
        "--port",
        str(port),
        "--log-level",
        "critical",
    ]
    with subprocess.Popen(command) as server:
        try:
            deadline = time.monotonic() + 10
            while server.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection((host, port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                pytest.fail("Стенд не запустился")
            yield f"http://{host}:{port}", server
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()


@pytest.mark.integration
async def test_failures_over_real_http(unstable_server):
    unstable_url, _ = unstable_server
    client = ArtifactClient(unstable_url, 0.4, 1, RetryPolicy(retries=0, threshold=10))
    try:
        assert (await client.request("GET", "/")).status_code == 200
        for query in ("status_code=500", "broken_content=true", "broken_stream=true"):
            with pytest.raises(ExternalError) as error:
                await client.request("GET", f"/?{query}")
            assert not isinstance(error.value, ExternalTimeoutError)
        with pytest.raises(ExternalTimeoutError):
            await client.request("GET", "/?delay=2")
    finally:
        await client.close()


@pytest.mark.integration
async def test_request_crash(unstable_server):
    url, _ = unstable_server
    client = ArtifactClient(url, 2, 1, RetryPolicy(retries=0))
    try:
        with pytest.raises(ExternalError):
            await client.request("GET", "/?bet_on_fail=1")
    finally:
        await client.close()


@pytest.mark.integration
async def test_service_stops(unstable_server):
    url, process = unstable_server
    client = ArtifactClient(url, 2, 1, RetryPolicy(retries=0))
    try:
        # Uvicorn может завершить текущий ответ перед остановкой по SIGTERM.
        with suppress(ExternalError):
            await client.request("GET", "/?shutdown=true")
        await asyncio.to_thread(process.wait, timeout=5)
        with pytest.raises(ExternalError):
            await client.request("GET", "/")
    finally:
        await client.close()

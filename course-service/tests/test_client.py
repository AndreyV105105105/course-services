"""Ограничение конкурентности и времени ожидания хранилища."""

import asyncio
from uuid import uuid4

import httpx
import pytest

from src.integrations.client import ArtifactClient, ExternalError, ExternalTimeoutError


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


async def test_invalid_artifact_link(storage):
    async def reply(request):
        return httpx.Response(200, json={"artifacts": ["file:///tmp/report"]})

    client = storage(reply, timeout=1, concurrency=1)
    with pytest.raises(ExternalError):
        await client.get_artifacts(uuid4())

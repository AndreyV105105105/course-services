"""Работа без внешней инфраструктуры и при недоступности Redis."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from src.integrations.cache import Cache

pytestmark = pytest.mark.unit


async def test_local_window(settings, monkeypatch):
    settings.rate_limit = 2
    settings.rate_window = 10
    cache = Cache(settings)
    user = uuid4()
    monkeypatch.setattr("src.integrations.cache.time", lambda: 107)
    assert await cache.retry_after(user) == 0
    assert await cache.retry_after(user) == 0
    assert await cache.retry_after(user) == 3
    assert await cache.retry_after(uuid4()) == 0
    monkeypatch.setattr("src.integrations.cache.time", lambda: 110)
    assert await cache.retry_after(user) == 0


async def test_redis_failure(settings):
    cache = Cache(settings)
    cache.redis = AsyncMock()
    for method in (cache.redis.get, cache.redis.set, cache.redis.delete):
        method.side_effect = RedisConnectionError()
    assert await cache.get("card") is None
    await cache.put("card", "{}")
    await cache.invalidate("card")
    await cache.close()
    cache.redis.aclose.assert_awaited_once()


@pytest.mark.parametrize("enabled", [True, False])
async def test_no_redis(settings, enabled):
    settings.cache_enabled = enabled
    settings.redis_url = None
    cache = Cache(settings)
    assert not cache.enabled
    await cache.put("course:card:1", "{}")
    assert await cache.get("course:card:1") is None

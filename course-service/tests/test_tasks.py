"""Прогрев отчёта. Celery выполняет задачу локально без брокера и внешнего HTTP."""

import json
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest
from kombu.exceptions import OperationalError

from src.core.config import Settings
from src.integrations import tasks
from src.integrations.client import ExternalError

pytestmark = pytest.mark.unit


@pytest.fixture
def settings(monkeypatch):
    config = Settings(_env_file=None, redis_url="redis://test/0", cache_enabled=True, cache_ttl=45)
    monkeypatch.setattr(tasks, "get_settings", lambda: config)
    return config


@pytest.fixture
def storage(monkeypatch, settings):
    connect = MagicMock()
    monkeypatch.setattr(tasks.Redis, "from_url", connect)
    cache = connect.return_value.__enter__.return_value
    cache.lock.return_value.acquire.return_value = True
    cache.exists.return_value = False
    return cache


@pytest.fixture
def report_client(monkeypatch):
    client = AsyncMock()
    client.get_artifacts.return_value = ["https://example.org/report"]
    monkeypatch.setattr(tasks, "ArtifactClient", Mock(return_value=client))
    return client


def test_repeated_delivery_skips_loading(storage, report_client):
    work_id = uuid4()
    key = f"course:report:{work_id}"
    storage.exists.side_effect = [False, True]
    for _ in range(2):
        tasks.warm_report.apply(args=(str(work_id),), throw=True)
    links = report_client.get_artifacts.return_value
    report_client.get_artifacts.assert_awaited_once_with(work_id)
    report_client.close.assert_awaited_once()
    storage.set.assert_called_once_with(key, json.dumps(links), ex=45, nx=True)
    assert storage.lock.return_value.release.call_count == 2


def test_another_worker_owns_the_lock(storage, report_client):
    storage.lock.return_value.acquire.return_value = False
    tasks.warm_report.apply(args=(str(uuid4()),), throw=True)
    report_client.get_artifacts.assert_not_awaited()
    storage.set.assert_not_called()
    storage.lock.return_value.release.assert_not_called()


def test_stops_after_two_retries(storage, report_client):
    report_client.get_artifacts.side_effect = ExternalError("Нет связи")
    result = tasks.warm_report.apply(args=(str(uuid4()),), throw=False)
    assert result.failed()
    assert isinstance(result.result, ExternalError)
    assert report_client.get_artifacts.await_count == 3
    assert report_client.close.await_count == 3
    assert storage.lock.return_value.release.call_count == 3
    storage.set.assert_not_called()


async def test_broker_failure_does_not_break_webhook(settings, monkeypatch, caplog):
    publish = Mock(side_effect=OperationalError("redis offline"))
    monkeypatch.setattr(tasks.warm_report, "apply_async", publish)
    work_id = uuid4()
    await tasks.enqueue_report(work_id)
    publish.assert_called_once_with(args=(str(work_id),), expires=45, retry=False)
    assert str(work_id) in caplog.text


@pytest.mark.parametrize("disabled", ["redis_url", "cache_enabled"])
async def test_no_cache_no_queue(settings, disabled, monkeypatch):
    if disabled == "redis_url":
        settings.redis_url = None
    else:
        settings.cache_enabled = False
    publish = Mock()
    monkeypatch.setattr(tasks.warm_report, "apply_async", publish)
    await tasks.enqueue_report(uuid4())
    publish.assert_not_called()

"""После автоматической проверки заранее получить ссылки на отчёты."""

import asyncio
import json
import logging
from uuid import UUID

from celery import Celery  # type: ignore[import-untyped]
from kombu.exceptions import OperationalError
from redis import Redis
from redis.exceptions import RedisError

from src.core.config import get_settings
from src.integrations.client import ArtifactClient, ExternalError, RetryPolicy

logger = logging.getLogger(__name__)
celery_app = Celery("course", broker=get_settings().redis_url or "memory://")
celery_app.conf.update(
    task_default_queue="course_reports",
    task_ignore_result=True,
    broker_transport_options={"socket_connect_timeout": 1, "socket_timeout": 2, "max_retries": 0},
)


async def _load_report(submission_id: UUID) -> list[str]:
    settings = get_settings()
    # Повторяет Celery, поэтому каждая попытка делает один HTTP-запрос.
    client = ArtifactClient(settings.external_url, settings.timeout, 1, RetryPolicy(retries=0))
    try:
        return await client.get_artifacts(submission_id)
    finally:
        await client.close()


@celery_app.task(  # type: ignore[untyped-decorator]
    name="course.warm_report",
    autoretry_for=(ExternalError, RedisError),
    max_retries=2,
    retry_backoff=True,
    retry_jitter=False,
)
def warm_report(submission_id: str) -> None:
    """Загрузить отчёт один раз, даже если пришли две задачи для одной сдачи."""
    settings = get_settings()
    if not settings.redis_url or not settings.cache_enabled:
        return

    work_id = UUID(submission_id)
    key = f"course:report:{work_id}"
    with Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=2) as cache:
        lock = cache.lock(f"{key}:lock", timeout=settings.timeout + 5)
        if not lock.acquire(blocking=False):
            return
        try:
            if not cache.exists(key):
                links = asyncio.run(_load_report(work_id))
                # За время ожидания отчёт мог загрузить сам студент через GET.
                cache.set(key, json.dumps(links), ex=settings.cache_ttl, nx=True)
        finally:
            lock.release()


async def enqueue_report(submission_id: UUID) -> None:
    """При сбое брокера студент всё равно сможет получить отчёт обычным GET."""
    settings = get_settings()
    if not settings.redis_url or not settings.cache_enabled:
        return
    try:
        await asyncio.to_thread(
            warm_report.apply_async,
            args=(str(submission_id),),
            retry=False,
            expires=settings.cache_ttl,
        )
    except (OperationalError, RedisError, OSError):
        logger.warning("Не удалось поставить в очередь отчёт по сдаче %s", submission_id)

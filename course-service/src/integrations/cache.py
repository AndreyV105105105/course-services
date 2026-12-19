"""Cache Aside и лимит запросов по идентификатору пользователя."""

import logging
from time import time
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.core.config import Settings

logger = logging.getLogger(__name__)


def course_key(course_id: UUID) -> str:
    """Общая карточка курса без сведений о зачислении."""
    return f"course:card:{course_id}"


class Cache:
    """Redis дополняет сервис. При сбоях данные можно получить напрямую."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.redis = (
            Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
            if settings.redis_url
            else None
        )
        self.window = -1
        self.counts: dict[UUID, int] = {}

    @property
    def enabled(self) -> bool:
        """Лимит запросов работает и при выключенном кеше."""
        return self.settings.cache_enabled and self.redis is not None

    async def get(self, key: str) -> str | None:
        """Отсутствие значения и недоступность кеша приводят к обычному чтению."""
        if self.enabled and self.redis:
            try:
                value = await self.redis.get(key)
                if isinstance(value, str):
                    return value
            except RedisError:
                logger.warning("Чтение Redis недоступно")
        return None

    async def put(self, key: str, data: str) -> None:
        """Срок хранения ограничен. Параллельные загрузки не затирают результат."""
        if self.enabled and self.redis:
            try:
                await self.redis.set(key, data, ex=self.settings.cache_ttl, nx=True)
            except RedisError:
                logger.warning("Не удалось записать данные в кеш")

    async def invalidate(self, key: str) -> None:
        """Удалить старую версию после фиксации изменения."""
        if self.redis:
            try:
                await self.redis.delete(key)
            except RedisError:
                logger.warning("Удаление из кеша не удалось, запись истечёт по TTL")

    async def retry_after(self, user_id: UUID) -> int:
        """Вернуть 0 при доступе или секунды до следующего фиксированного окна."""
        length = self.settings.rate_window
        window, elapsed = divmod(int(time()), length)
        if self.redis:
            try:
                key = f"course:limit:{user_id}:{window}"
                async with self.redis.pipeline(transaction=True) as pipe:
                    pipe.incr(key)
                    pipe.expire(key, length)
                    count, _ = await pipe.execute()
                return length - elapsed if count > self.settings.rate_limit else 0
            except RedisError:
                logger.warning("Используется локальный счётчик запросов")
        # Локальный режим с одним процессом. Между чтением и записью нет await.
        if self.window != window:
            self.window = window
            self.counts.clear()
        total = self.counts.get(user_id, 0) + 1
        self.counts[user_id] = total
        return length - elapsed if total > self.settings.rate_limit else 0

    async def close(self) -> None:
        """Вернуть соединения Redis при остановке приложения."""
        if self.redis:
            await self.redis.aclose()

"""Измерить, как лимит параллельных обращений влияет на общее ожидание."""

import asyncio
from time import perf_counter
from uuid import uuid4

from src.core.config import get_settings
from src.integrations.client import ArtifactClient


async def main() -> None:
    """Отправить шесть запросов к локальному хранилищу с разными лимитами."""
    settings = get_settings()
    submission_id = uuid4()
    event_id = uuid4()
    for limit in (1, 3, 6):
        client = ArtifactClient(settings.external_url, settings.timeout, limit)
        try:
            await client.request_check(event_id, submission_id, "https://example.org/repository")
            started = perf_counter()
            await asyncio.gather(*(client.get_artifacts(submission_id) for _ in range(6)))
            print(f"Лимит {limit}, 6 запросов за {perf_counter() - started:.3f} с")
        finally:
            await client.close()


if __name__ == "__main__":
    asyncio.run(main())

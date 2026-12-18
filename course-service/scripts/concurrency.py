"""Измерить, как лимит параллельных обращений влияет на общее ожидание."""

import asyncio
from time import perf_counter
from uuid import uuid4

from src.integrations.client import ArtifactClient


async def main() -> None:
    """Отправить шесть запросов к локальному хранилищу с разными лимитами."""
    submission_id = uuid4()
    for limit in (1, 3, 6):
        client = ArtifactClient("http://127.0.0.1:8889", timeout=5.0, concurrency=limit)
        try:
            started = perf_counter()
            await asyncio.gather(*(client.get_artifacts(submission_id) for _ in range(6)))
            print(f"Лимит {limit}, 6 запросов за {perf_counter() - started:.3f} с")
        finally:
            await client.close()


if __name__ == "__main__":
    asyncio.run(main())

"""Стенд из лабораторной № 6. Запускать отдельным процессом только на localhost."""

import asyncio
import os
import random
import signal
import sys
import time
from collections.abc import AsyncIterator

from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse

app = FastAPI()


async def not_stable_stream(delay: int) -> AsyncIterator[bytes]:
    """Отдать неполное тело и оборвать соединение."""
    yield b"1" * 1000
    yield b"2" * 1000
    await asyncio.sleep(delay)
    raise ConnectionResetError


# Сохраняем все шесть параметров тестового сервера из задания.
@app.get("/")
async def unstable(  # pylint: disable=too-many-arguments
    *,
    status_code: int = 200,
    delay: int = 0,
    bet_on_fail: float = 0,
    broken_content: bool = False,
    broken_stream: bool = False,
    shutdown: bool = False,
) -> Response:
    """Имитировать задержку, остановку процесса, ошибки статуса или тела ответа."""
    if delay:
        time.sleep(delay)
    if bet_on_fail and random.random() < bet_on_fail:
        sys.exit()
    if broken_content:
        return Response(status_code=status_code, headers={"Content-Length": "1"})
    if broken_stream:
        return StreamingResponse(not_stable_stream(delay))
    if shutdown:
        await asyncio.sleep(delay)
        os.kill(os.getpid(), signal.SIGTERM)
    return Response(status_code=status_code)

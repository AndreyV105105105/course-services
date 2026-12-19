"""Проверка всего стенда Docker Compose через опубликованный HTTP-порт."""

import os

import httpx
import pytest

from scripts import e2e

pytestmark = pytest.mark.system


def test_course_to_report(pytestconfig):
    """От создания курса до получения отчёта, включая Redis и внешний стенд."""
    if pytestconfig.getoption("markexpr") != "system" and os.getenv("RUN_SYSTEM") != "1":
        pytest.skip("Для сквозной проверки запустите Compose и укажите -m system или RUN_SYSTEM=1")
    base_url = os.getenv("BASE_URL", "http://127.0.0.1:8888")
    with httpx.Client(base_url=base_url, timeout=10, trust_env=False) as client:
        e2e.wait_ready(client)
        e2e.run(client)

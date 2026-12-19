"""Сквозная проверка запущенного Compose через единственный открытый порт API."""

import hmac
import json
import os
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import jwt
from pydantic import SecretStr

from src.core.config import get_settings


def secret_value(key: SecretStr | None) -> str:
    """Использовать ключи того же стенда, что и у приложения."""
    if not key:
        raise ValueError("Нужны ключи JWT и webhook. Запустите python -m scripts.demo")
    return key.get_secret_value()


def auth(role: str, user_id: UUID) -> dict[str, str]:
    """Выдать короткоживущий токен только для этого прогона."""
    key = secret_value(get_settings().jwt_secret)
    expires = datetime.now(UTC) + timedelta(minutes=5)
    claims = {"sub": str(user_id), "role": role, "exp": expires}
    token = jwt.encode(claims, key, algorithm="HS256")
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid4())}


def expect(response: httpx.Response, status: int = 200) -> httpx.Response:
    """При сбое показать метод, путь и фактический код без ключей и токенов."""
    if response.status_code != status:
        request = response.request
        raise AssertionError(
            f"{request.method} {request.url.path} ожидался {status}, получен {response.status_code}"
        )
    return response


def wait_ready(client: httpx.Client) -> None:
    """Дождаться запуска приложения после миграций."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if client.get("/service/", timeout=2).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)
    raise TimeoutError("Сервис не запустился за минуту")


def complete(client: httpx.Client, work_id: str, student: dict[str, str]) -> None:
    """Дождаться доставки заявки и отправить подписанный результат проверки."""
    url = f"/api/v1/submissions/{work_id}"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if expect(client.get(url, headers=student)).json()["status"] == "PROCESSING":
            break
        time.sleep(0.5)
    else:
        raise TimeoutError("Заявка не дошла до стенда за 20 секунд")

    secret = secret_value(get_settings().webhook_secret)
    event = {"event_id": str(uuid4()), "submission_id": work_id, "status": "COMPLETED", "mark": 95}
    body = json.dumps(event).encode()
    signature = hmac.new(secret.encode(), body, "sha256").hexdigest()
    headers = {"Content-Type": "application/json", "X-Signature": signature}
    expect(client.post("/api/v1/webhooks/checks", content=body, headers=headers))
    result = expect(client.get(url, headers=student)).json()
    assert result["status"] == "COMPLETED" and result["auto_mark"] == 95

    # Если задача ещё не успела, первый GET сам наполнит кэш.
    time.sleep(1)
    report = expect(client.get(url + "/artifacts", headers=student))
    assert report.json()["artifacts"]
    print("Кэш отчёта при первом GET", report.headers["X-Cache"])
    repeat = expect(client.get(url + "/artifacts", headers=student))
    assert repeat.headers["X-Cache"] == "HIT" and repeat.json() == report.json()


def submit(
    client: httpx.Client, course_id: str, teacher: dict[str, str], student: dict[str, str]
) -> str:
    """Создать задание от преподавателя и сдать решение от студента."""
    today = datetime.now(UTC).date()
    task = {
        "course_id": course_id,
        "title": "Проверка API",
        "description": "Отправьте ссылку на репозиторий",
        "date_start": str(today),
        "date_end": str(today + timedelta(days=1)),
        "materials_url": "https://example.org/materials",
    }
    created = expect(client.post("/api/v1/assignments", json=task, headers=teacher), 201)
    work = {"assignment_id": created.json()["id"], "repository_url": "https://example.org/repo"}
    submitted = expect(client.post("/api/v1/submissions", json=work, headers=student), 201)
    return str(submitted.json()["id"])


def run(client: httpx.Client) -> None:
    """Создать отдельный курс для проверки и удалить его со связанными данными."""
    teacher_id, student_id = uuid4(), uuid4()
    admin_id = uuid4()
    admin = auth("admin", admin_id)
    teacher = auth("professor", teacher_id)
    student = auth("student", student_id)
    courses = "/api/v1/courses"
    expect(client.get(courses), 401)
    course = {
        "title": "Сквозная проверка курса",
        "description": "Проверка от публикации курса до получения отчёта",
        "teacher_id": str(teacher_id),
    }
    course_id = expect(client.post(courses, json=course, headers=admin), 201).json()["id"]
    url = f"{courses}/{course_id}"
    try:
        for state in ("MISS", "HIT"):
            response = expect(client.get(url, headers=teacher))
            assert response.headers["X-Cache"] == state and response.json()["status"] == "DRAFT"
        expect(client.get(url, headers=student), 403)
        expect(client.patch(url, headers=teacher, json={"status": "ACTIVE"}))
        response = expect(client.get(url, headers=teacher))
        assert response.headers["X-Cache"] == "MISS" and response.json()["status"] == "ACTIVE"
        print("Права и кэш курса проверены")

        expect(client.post(f"{url}/students/{student_id}", headers=auth("admin", admin_id)), 201)
        work_id = submit(client, course_id, teacher, student)
        complete(client, work_id, student)
    finally:
        expect(client.delete(url, headers=admin), 204)
    expect(client.get(url, headers=teacher), 404)
    print("Сквозная проверка прошла. Тестовый курс удалён.")


if __name__ == "__main__":
    base = os.getenv("BASE_URL", "http://127.0.0.1:8888")
    with httpx.Client(base_url=base, timeout=10, trust_env=False) as api:
        wait_ready(api)
        run(api)

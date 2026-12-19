"""Сквозные сценарии от имени трёх ролей."""

import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import jwt
import pytest
import yaml

from src.core.models import now
from src.integrations.client import ExternalError, ExternalTimeoutError

pytestmark = pytest.mark.integration

COURSES = "/api/v1/courses"
TASKS = "/api/v1/assignments"
WORKS = "/api/v1/submissions"
CHECKS = "/api/v1/webhooks/checks"
TEACHER = str(UUID(int=2))
STUDENT = str(UUID(int=3))
COURSE = {
    "title": "Самостоятельная работа по Python",
    "description": "Практические занятия по разработке API сервиса курсов",
    "teacher_id": TEACHER,
    "status": "ACTIVE",
}
REVIEW = {"status": "PASSED", "mark": 85, "feedback": "Задание выполнено"}


def headers(role="admin", *, user=None, expires=60):
    number = {"admin": 1, "professor": 2, "student": 3}[role]
    claims = {
        "sub": user or str(UUID(int=number)),
        "role": role,
        "exp": now() + timedelta(seconds=expires),
    }
    token = jwt.encode(claims, "jwt-test-" * 5, algorithm="HS256")
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid4())}


def day(offset):
    return str(now().date() + timedelta(days=offset))


def created(response):
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def course(app_client):
    cid = created(app_client.post(COURSES, json=COURSE, headers=headers()))
    response = app_client.post(f"{COURSES}/{cid}/students/{STUDENT}", headers=headers())
    assert response.json() == {"course_id": cid, "student_id": STUDENT}
    return cid


@pytest.fixture
def task(app_client, course):
    body = {
        "course_id": course,
        "title": "REST API",
        "description": "Спроектировать контракт",
        "date_start": day(-2),
        "date_end": day(0),
        "materials_url": "https://example.org/task",
    }
    return created(app_client.post(TASKS, json=body, headers=headers("professor")))


def send(app_client, task, auth=None):
    body = {"assignment_id": task, "repository_url": "https://example.org/solution"}
    return app_client.post(WORKS, json=body, headers=auth or headers("student"))


def event(app_client, sid, mark, event_id=None, secret="webhook-test-" * 4):
    data = {"submission_id": sid, "event_id": event_id or str(uuid4()), "status": "FAILED"}
    if mark is not None:
        data.update(status="COMPLETED", mark=mark)
    body = json.dumps(data).encode()
    signature = hmac.new(secret.encode(), body, "sha256").hexdigest()
    return app_client.post(
        CHECKS, content=body, headers={"Content-Type": "application/json", "X-Signature": signature}
    )


def test_authentication_and_errors(app_client):
    for auth, code in [
        ({}, "TOKEN_MISSING"),
        ({"Authorization": "Bearer broken"}, "TOKEN_INVALID"),
        (headers(expires=-60), "TOKEN_EXPIRED"),
        (headers(user="not-a-uuid"), "TOKEN_INVALID"),
    ]:
        response = app_client.get(COURSES, headers=auth)
        assert response.status_code == 401
        assert response.headers["content-type"] == "application/problem+json"
        error = response.json()["error"]
        assert error["code"] == code
        assert error["request_id"] == response.headers["X-Request-ID"]
    assert app_client.post(COURSES, headers=headers("student"), json=COURSE).status_code == 403
    auth = headers()
    del auth["Idempotency-Key"]
    assert app_client.post(COURSES, headers=auth, json=COURSE).status_code == 422


def test_repeated_post(app_client):
    auth = headers()
    first = app_client.post(COURSES, json=COURSE, headers=auth)
    assert first.status_code == 201
    assert app_client.post(COURSES, json=COURSE, headers=auth).json() == first.json()
    changed = app_client.post(COURSES, json={**COURSE, "status": "CLOSED"}, headers=auth)
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert app_client.get(COURSES, headers=auth).json()["pagination"]["total"] == 1


def test_course_roles_and_pagination(app_client, course):
    url = f"{COURSES}/{course}"
    prof = headers("professor")
    student = headers("student")
    assert app_client.get(url, headers=headers("professor", user=str(uuid4()))).status_code == 403
    assert app_client.get(url, headers=student).status_code == 200
    assert app_client.get(url + "/students", headers=student).status_code == 403
    assert app_client.get(url + "/students", headers=prof).json()["students_ids"] == [STUDENT]
    assert app_client.patch(url, headers=prof, json={"status": "DRAFT"}).status_code == 200
    assert app_client.get(url, headers=student).status_code == 403
    assert app_client.get(COURSES, headers=student).json()["pagination"]["total"] == 0
    created(app_client.post(COURSES, json=COURSE, headers=headers()))
    result = app_client.get(COURSES + "?limit=1&sort=created_at:asc", headers=prof).json()
    assert result["pagination"] == {"limit": 1, "offset": 0, "total": 2}
    assert [row["id"] for row in result["data"]] == [course]
    assert app_client.get(COURSES + "?limit=101", headers=prof).status_code == 422
    assert (
        app_client.get(COURSES + "?status=ACTIVE", headers=prof).json()["pagination"]["total"] == 1
    )
    assert app_client.delete(url + "/students/" + STUDENT, headers=headers()).status_code == 204
    assert app_client.delete(url, headers=prof).status_code == 403
    assert app_client.delete(url, headers=headers()).status_code == 204
    assert app_client.get(url, headers=headers()).status_code == 404


def test_tasks_and_period(app_client, course, task):
    prof = headers("professor")
    url = f"{TASKS}/{task}"
    listing = app_client.get(f"{TASKS}?course_id={course}", headers=headers("student")).json()
    assert listing["data"][0]["id"] == task
    assert app_client.get(url, headers=prof).json()["attempts_limit"] == 3
    for changes in [{}, {"title": None}, {"date_end": day(-5)}, {"attempts_limit": 11}]:
        assert app_client.patch(url, headers=prof, json=changes).status_code == 422
    assert app_client.patch(url, headers=prof, json={"date_end": day(-1)}).status_code == 200
    assert send(app_client, task).json()["error"]["code"] == "DEADLINE"
    assert app_client.delete(url, headers=prof).status_code == 204
    assert app_client.get(url, headers=prof).status_code == 404


def test_limits_and_concurrent_retries(app_client, task):
    auth = headers("student")
    with ThreadPoolExecutor(max_workers=4) as pool:
        repeated = list(pool.map(lambda _: send(app_client, task, auth), range(4)))
        others = list(pool.map(lambda _: send(app_client, task), range(4)))
    assert len({created(r) for r in repeated}) == 1
    assert sorted(r.status_code for r in others) == [201, 201, 409, 409]
    assert sorted(r.json()["attempt"] for r in others if r.status_code == 201) == [2, 3]


def test_results_and_review(app_client, task):
    prof = headers("professor")
    student = headers("student")
    first = created(send(app_client, task))
    second = created(send(app_client, task))
    first_url = f"{WORKS}/{first}"
    review_url = f"{WORKS}/{second}/review"
    stranger = headers("student", user=str(uuid4()))
    assert app_client.get(first_url, headers=stranger).status_code == 403
    assert event(app_client, first, 99, secret="fake").status_code == 401
    eid = str(uuid4())
    result = event(app_client, first, 65, eid)
    assert result.status_code == 200
    assert result.json() == {"received": True}
    assert event(app_client, first, 65, eid).status_code == 200
    assert event(app_client, first, 88, eid).status_code == 409
    assert event(app_client, second, 90).status_code == 200
    assert app_client.get(first_url, headers=student).json()["auto_mark"] == 65
    assert app_client.post(review_url, json=REVIEW, headers=prof).status_code == 409
    app_client.patch(f"{TASKS}/{task}", headers=prof, json={"date_end": day(-1)})
    bad = app_client.post(first_url + "/review", json=REVIEW, headers=prof)
    assert bad.json()["error"]["code"] == "NOT_BEST_ATTEMPT"
    assert app_client.post(review_url, json=REVIEW, headers=student).status_code == 403
    created(app_client.post(review_url, json=REVIEW, headers=prof))
    assert app_client.patch(review_url, json={"mark": 87}, headers=prof).status_code == 200
    assert app_client.get(review_url, headers=student).json()["mark"] == 87
    reopen = app_client.patch(f"{TASKS}/{task}", headers=prof, json={"date_end": day(1)})
    assert reopen.status_code == 409
    assert reopen.json()["error"]["code"] == "ALREADY_GRADED"


def test_artifacts(app_client, app, task, monkeypatch):
    sid = created(send(app_client, task))
    url = f"{WORKS}/{sid}/artifacts"
    read = AsyncMock(return_value=["https://example.org/report"])
    monkeypatch.setattr(app.state.client, "get_artifacts", read)
    assert app_client.get(url, headers=headers("student")).json()["artifacts"] == read.return_value
    for error, code in [(ExternalTimeoutError(), 504), (ExternalError(), 503)]:
        read.side_effect = error
        assert app_client.get(url, headers=headers("student")).status_code == code


def body_schema(document, body):
    ref = body["content"]["application/json"]["schema"]["$ref"]
    return document["components"]["schemas"][ref.split("/")[-1]]


def check_fields(expected, actual):
    assert set(actual["properties"]) == set(expected["properties"])
    assert set(actual.get("required", [])) == set(expected.get("required", []))
    assert actual.get("minProperties") == expected.get("minProperties")
    for name, field in expected["properties"].items():
        # OpenAPI 3.0 обозначает допустимый null через nullable, 3.1 через anyOf.
        variants = actual["properties"][name].get("anyOf", [])
        assert ({"type": "null"} in variants) == field.get("nullable", False)


def test_contract(app_client):
    contract = yaml.safe_load(Path("openapi.yaml").read_text(encoding="utf-8"))
    published = app_client.get("/openapi.json").json()
    actual = published["paths"]
    assert set(actual) == set(contract["paths"]) | {"/service/"}
    for path, methods in contract["paths"].items():
        assert set(methods) == set(actual[path])
        for method, operation in methods.items():
            route = actual[path][method]
            assert set(operation["responses"]) == set(route["responses"])
            if "requestBody" in operation:
                check_fields(
                    body_schema(contract, operation["requestBody"]),
                    body_schema(published, route["requestBody"]),
                )
            for code, response in operation["responses"].items():
                if code.startswith("2") and "content" in response:
                    check_fields(
                        body_schema(contract, response),
                        body_schema(published, route["responses"][code]),
                    )

    signature = contract["components"]["parameters"]["Signature"]
    assert signature["required"] is True
    assert actual[CHECKS]["post"]["parameters"] == [signature]


def test_webhook_requires_signature(app_client):
    body = {"event_id": str(uuid4()), "submission_id": str(uuid4()), "status": "FAILED"}
    for headers in ({}, {"X-Signature": ""}, {"X-Signature": "invalid"}):
        response = app_client.post(CHECKS, json=body, headers=headers)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "SIGNATURE_INVALID"


def test_cannot_discard_used_attempts(app_client, task):
    url = f"{TASKS}/{task}"
    prof = headers("professor")
    assert app_client.patch(url, headers=prof, json={"attempts_limit": 4}).status_code == 200
    for _ in range(4):
        created(send(app_client, task))
    response = app_client.patch(url, headers=prof, json={"attempts_limit": 3})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ATTEMPTS_USED"


def test_api_routing_errors(app_client):
    for response, code in [
        (app_client.get("/api/v1/unknown"), 404),
        (app_client.put(COURSES), 405),
    ]:
        assert response.status_code == code
        assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
        if code == 405:
            assert response.headers["Allow"]


def test_failed_check_and_denied_access(app_client, course, task):
    work = created(send(app_client, task))
    assert event(app_client, work, None).status_code == 200
    result = app_client.get(f"{WORKS}/{work}", headers=headers("student")).json()
    assert result["status"] == "FAILED"
    assert result["auto_mark"] is None
    assert event(app_client, work, 70).status_code == 409
    app_client.delete(f"{COURSES}/{course}/students/{STUDENT}", headers=headers())
    assert app_client.get(f"{WORKS}/{work}", headers=headers("student")).status_code == 403

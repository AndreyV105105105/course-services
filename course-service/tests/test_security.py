"""Проверка доверия к токену и прав на конкретный объект."""

from datetime import timedelta
from uuid import uuid4

import jwt
import pytest

from src.core.models import now
from tests.test_api import COURSE, COURSES, created, headers

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("defect", ["wrong_key", "missing_exp", "unknown_role"])
def test_untrusted_admin_token(app_client, settings, defect):
    claims = {"sub": str(uuid4()), "role": "admin", "exp": now() + timedelta(minutes=1)}
    key = settings.jwt_secret.get_secret_value()
    if defect == "wrong_key":
        key = uuid4().hex
    elif defect == "missing_exp":
        del claims["exp"]
    else:
        claims["role"] = "unknown"
    token = jwt.encode(claims, key, algorithm="HS256")
    response = app_client.get(COURSES, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_INVALID"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_another_teacher_cannot_close_course(app_client):
    cid = created(app_client.post(COURSES, headers=headers(), json=COURSE))
    url = f"{COURSES}/{cid}"
    other = headers("professor", user=str(uuid4()))
    response = app_client.patch(url, headers=other, json={"status": "CLOSED"})
    assert response.status_code == 403
    assert app_client.get(url, headers=headers("professor")).json()["status"] == "ACTIVE"

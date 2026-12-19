"""Пользователь, данные текущей операции и ключи повторов."""

import hashlib
import hmac
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID, uuid5

import jwt
from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError

from src.core.access import Session
from src.core.config import Settings
from src.core.errors import AuthError
from src.core.idempotency import PostKey
from src.core.models import User
from src.core.ports import UnitOfWork
from src.core.transactions import transaction
from src.integrations.cache import Cache

bearer = HTTPBearer(auto_error=False)


async def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    """Доверяем только подписанному токену с обязательным сроком действия."""
    settings: Settings = request.app.state.settings
    if not credentials:
        raise AuthError("TOKEN_MISSING", "Токен отсутствует")
    if not settings.jwt_secret:
        raise AuthError("TOKEN_INVALID", "Не настроен ключ JWT")
    try:
        data = jwt.decode(
            credentials.credentials,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp", "role"]},
        )
        user = User.model_validate({"id": data["sub"], "role": data["role"]})
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("TOKEN_EXPIRED", "Срок действия токена истёк") from exc
    except (jwt.InvalidTokenError, ValidationError, TypeError) as exc:
        raise AuthError("TOKEN_INVALID", "Недействительный токен") from exc
    cache: Cache = request.app.state.cache
    retry = await cache.retry_after(user.id)
    if retry:
        raise HTTPException(429, "Лимит запросов исчерпан", headers={"Retry-After": str(retry)})
    return user


Actor = Annotated[User, Depends(current_user)]


async def get_store(request: Request) -> AsyncIterator[UnitOfWork]:
    """Два одновременных POST не должны списать одну попытку дважды."""
    state = request.app.state
    if request.method == "GET":
        operation = state.database.uow()
    else:
        operation = transaction(state.database.uow, state.write_lock)
    # FastAPI завершает зависимость до отправки ответа (scope="function").
    async with operation as db:
        yield db
    # Код после выхода из контекста выполняется только при успешном commit.
    if key := getattr(request.state, "invalidate", None):
        await state.cache.invalidate(key)


Store = Annotated[UnitOfWork, Depends(get_store, scope="function")]


async def get_session(user: Actor, store: Store) -> Session:
    """Передать сценарию проверенную личность и доступ к данным."""
    return Session(user, store)


Context = Annotated[Session, Depends(get_session, scope="function")]


async def post_key(
    request: Request,
    user: Actor,
    key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> PostKey:
    """Один и тот же ключ другого пользователя относится к другой операции."""
    record_id = uuid5(user.id, f"{user.role}/{request.url.path}/{key}")
    digest = hashlib.sha256(await request.body()).hexdigest()
    return PostKey(record_id, digest)


Key = Annotated[PostKey, Depends(post_key)]


async def verify_signature(
    request: Request, signature: Annotated[str, Header(alias="X-Signature")] = ""
) -> str:
    """Проверить подпись исходного тела до применения результата."""
    settings: Settings = request.app.state.settings
    body = await request.body()
    if settings.webhook_secret and signature.isascii():
        secret = settings.webhook_secret.get_secret_value().encode()
        expected = hmac.new(secret, body, "sha256").hexdigest()
        if hmac.compare_digest(signature, expected):
            return hashlib.sha256(body).hexdigest()
    raise AuthError("SIGNATURE_INVALID", "Неверная подпись уведомления")

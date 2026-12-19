"""Создать локальные ключи и окружение Postman с учебными пользователями."""

import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import jwt

from src.core.config import Settings


def main() -> None:
    """Добавить только отсутствующие ключи, не выводя их в терминал."""
    config = Settings()
    path = Path(".env")
    for name in ("jwt_secret", "webhook_secret"):
        if not getattr(config, name):
            with path.open("a", encoding="utf-8") as file:
                file.write(f"\n{name.upper()}={secrets.token_hex(32)}\n")
    # Отдельный пароль для базы в Compose, в Postman его не экспортируем.
    if "POSTGRES_PASSWORD=" not in path.read_text(encoding="utf-8"):
        with path.open("a", encoding="utf-8") as file:
            file.write(f"\nPOSTGRES_PASSWORD={secrets.token_hex(24)}\n")
    config = Settings()
    if not config.jwt_secret or not config.webhook_secret:
        raise ValueError("Проверьте ключи в .env")

    values = {
        "base_url": "http://127.0.0.1:8888",
        "teacher_id": str(UUID(int=2)),
        "student_id": str(UUID(int=3)),
        "webhook_secret": config.webhook_secret.get_secret_value(),
    }
    for number, role in enumerate(("admin", "professor", "student"), start=1):
        claims = {
            "sub": str(UUID(int=number)),
            "role": role,
            "exp": datetime.now(UTC) + timedelta(days=2),
        }
        values[role + "_token"] = jwt.encode(
            claims, config.jwt_secret.get_secret_value(), algorithm="HS256"
        )
    environment = {
        "name": "Course Service — локальное демо",
        "_postman_variable_scope": "environment",
        "values": [
            {
                "key": name,
                "value": value,
                "enabled": True,
                "type": "secret" if name.endswith(("_token", "_secret")) else "default",
            }
            for name, value in values.items()
        ],
    }
    output = Path("demo.postman_environment.json")
    output.write_text(json.dumps(environment, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Окружение Postman записано в {output}. Срок действия токенов — 48 часов.")


if __name__ == "__main__":
    main()

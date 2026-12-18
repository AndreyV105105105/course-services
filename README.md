# course-services

Учебный проект для управления курсами, заданиями и сдачами. В `course-service` работает HTTP API на FastAPI. Остальные каталоги зарезервированы под входной шлюз (`bff`), запуск проверок (`code-coordinator`) и поиск заимствований (`plagiarism-service`).

## Запуск в PowerShell

Нужны Python 3.12 и uv. Из корня репозитория выполняйте команды в каталоге сервиса. Существующий локальный файл `.env` сохраняйте.

```powershell
cd course-service
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uv run uvicorn src.main:app --host 127.0.0.1 --port 8888 --workers 1 --log-config log-config.yaml --no-access-log
```

В Postman отправьте GET на `http://127.0.0.1:8888/service/`. Ожидается HTTP 200 и `{"healthy":true}`. Путь без последнего слеша возвращает 307, если отключить автоматический переход. В браузере доступны [документация](http://127.0.0.1:8888/docs) и [спецификация](http://127.0.0.1:8888/openapi.json).

## Проверки

```powershell
uv run pytest
uv run isort src tests --check-only
uv run black --check src tests
uv run ruff check src tests
uv run pylint src --rcfile pyproject.toml
uv run mypy src --config-file pyproject.toml
uv run radon hal src
uv run radon cc src -s
uv run radon mi src -s
```

## Контракт и генерация

[Сценарии, ограничения, маршруты и ответы](course-service/docs/api.md) соответствуют [openapi.yaml](course-service/openapi.yaml). Генератору нужен isort ниже 9. Команда из каталога сервиса запускает его в отдельном окружении внутри `.venv`, сохраняя версии основных инструментов.

```powershell
$env:UV_PROJECT_ENVIRONMENT = ".venv/codegen"
try {
    uv run --locked --no-default-groups --group codegen fastapi-codegen --input openapi.yaml --output generated --output-model-type pydantic_v2.BaseModel
} finally {
    Remove-Item Env:UV_PROJECT_ENVIRONMENT
}
```

Первоначальный результат генерации сохранён в коммите `94ebfaf`. Схемы и обработчики после доработки находятся в `src/web`. Например, `auto_mark` допускает отсутствие оценки, а PATCH различает пропуск и явный null.

Для запросов с JWT перед стартом выполните `uv run python -m scripts.demo`. Скрипт дополнит `.env` случайными ключами и создаст локальное окружение Postman с тремя токенами на 48 часов. Не публикуйте его и `.env`. Учебные UUID пользователей перечислены в `scripts/demo.py`.

[Опыт с параллельными запросами к хранилищу отчётов](course-service/docs/integrations.md) показывает, как работает ограничение конкурентности. На этапе №3 записи находятся в памяти процесса.

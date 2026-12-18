"""Сохраняем результат POST вместе с новой записью."""

from dataclasses import dataclass
from uuid import UUID

from src.core.errors import ConflictError
from src.core.models import Idempotency, Record
from src.core.ports import UnitOfWork


@dataclass
class PostKey:
    """Ключ ограничен пользователем, ролью и адресом операции."""

    id: UUID
    digest: str

    async def previous[T: Record](self, db: UnitOfWork, model: type[T]) -> T | None:
        """Повтор с изменённым содержимым считаем конфликтом."""
        saved = await db.keys.get(self.id)
        if saved is None:
            return None
        if saved.digest != self.digest:
            raise ConflictError("IDEMPOTENCY_CONFLICT", "Этот ключ использован с другими данными")
        return model.model_validate_json(saved.response)

    async def remember(self, db: UnitOfWork, item: Record) -> None:
        """Сохраняем именно первоначальный ответ, даже если позже статус изменится."""
        await db.keys.save(
            Idempotency(id=self.id, digest=self.digest, response=item.model_dump_json())
        )

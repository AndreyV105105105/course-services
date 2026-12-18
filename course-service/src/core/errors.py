"""Ошибки сценариев. HTTP-код выбирает веб-слой."""


class ServiceError(Exception):
    """Клиенту можно показать код и причину отказа."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class NotFoundError(ServiceError):
    """Запись не найдена."""


class AuthError(ServiceError):
    """Ошибка проверки подписи или токена."""


class ForbiddenError(ServiceError):
    """Пользователь не может выполнить это действие."""

    def __init__(self) -> None:
        super().__init__("FORBIDDEN", "Нет доступа к этой операции")


class ConflictError(ServiceError):
    """Операция невозможна в текущем состоянии."""


class InputError(ServiceError):
    """Данные противоречат правилам заполнения."""

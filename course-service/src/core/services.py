"""Служебная информация о приложении."""


def get_service_info() -> dict[str, bool]:
    """Сервис может принимать HTTP-запросы."""
    return {"healthy": True}

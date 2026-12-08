class AdministrationError(Exception):
    """Базовая ошибка администрирования."""


class AdministrationPermissionError(AdministrationError):
    """Недостаточно прав доступа."""


class AdministrationNotFoundError(AdministrationError):
    """Запрашиваемый объект не найден."""


class AdministrationValidationError(AdministrationError):
    """Некорректные входные данные."""


class AdministrationConflictError(AdministrationError):
    """Конфликт или запрещённая операция."""


class AdministrationDatabaseError(AdministrationError):
    """Ошибка сохранения данных."""
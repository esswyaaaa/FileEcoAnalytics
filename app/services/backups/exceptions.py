class BackupError(Exception):
    """Базовая ошибка резервного копирования."""


class BackupPermissionError(BackupError):
    """Недостаточно полномочий."""


class BackupNotFoundError(BackupError):
    """Резервная копия или источник не найдены."""


class BackupValidationError(BackupError):
    """Некорректные параметры операции."""


class BackupIntegrityError(BackupError):
    """Нарушена целостность резервной копии."""


class BackupFilesystemError(BackupError):
    """Ошибка работы с файловой системой."""


class BackupConflictError(BackupError):
    """Конфликт состояния данных."""
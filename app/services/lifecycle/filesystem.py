import hashlib
import os
import stat

from pathlib import Path, PureWindowsPath
from dataclasses import dataclass

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecycleConflictError,
)


BUFFER_SIZE = 1024 * 1024

PROJECT_ROOT = Path(
    __file__
).resolve().parents[3]

DATA_SOURCES_ROOT = (
    PROJECT_ROOT / "data_sources"
)


class LifecycleFilesystemError(
    LifecycleRequestError
):
    """Ошибка безопасной работы с файлами."""


@dataclass(frozen=True)
class FileFingerprint:
    """Контрольные характеристики файла."""

    size_bytes: int
    checksum: str
    modified_ns: int
    device: int
    inode: int


def is_reparse_point(file_stat):
    """Проверка точки перенаправления Windows."""

    attributes = getattr(
        file_stat,
        "st_file_attributes",
        0
    )

    flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        0x400
    )

    return bool(attributes & flag)


def validate_relative_path(value):
    """Проверка относительного пути."""

    if not isinstance(value, str):
        raise LifecycleFilesystemError(
            "Некорректный путь."
        )

    if not value.strip() or "\x00" in value:
        raise LifecycleFilesystemError(
            "Путь отсутствует или повреждён."
        )

    normalized = value.replace("\\", "/")

    windows_path = PureWindowsPath(normalized)

    if (
        normalized.startswith("/")
        or windows_path.drive
        or windows_path.root
        or windows_path.is_absolute()
    ):
        raise LifecycleFilesystemError(
            "Абсолютные пути запрещены."
        )

    parts = normalized.split("/")

    for part in parts:

        if part in ("", ".", ".."):
            raise LifecycleFilesystemError(
                "Обнаружен небезопасный "
                "компонент пути."
            )

        if any(
            character in part
            for character in '<>:"|?*'
        ):
            raise LifecycleFilesystemError(
                "Путь содержит запрещённые "
                "символы."
            )

        if any(
            ord(character) < 32
            for character in part
        ):
            raise LifecycleFilesystemError(
                "Путь содержит управляющие "
                "символы."
            )

        if part.endswith((" ", ".")):
            raise LifecycleFilesystemError(
                "Некорректное окончание "
                "компонента пути."
            )

        if PureWindowsPath(part).is_reserved():
            raise LifecycleFilesystemError(
                "Зарезервированное имя Windows."
            )

    return Path(*parts)


def ensure_no_reparse_points(path):
    """Проверка всех компонентов пути."""

    path = Path(
        os.path.abspath(path)
    )

    components = [
        *reversed(path.parents),
        path
    ]

    for component in components:

        try:
            file_stat = component.lstat()

        except OSError as error:

            raise LifecycleFilesystemError(
                "Компонент пути недоступен."
            ) from error

        if (
            stat.S_ISLNK(file_stat.st_mode)
            or is_reparse_point(file_stat)
        ):
            raise LifecycleFilesystemError(
                "Символические ссылки и точки "
                "перенаправления запрещены."
            )

    return path


def ensure_inside_directory(path, root):
    """Проверка принадлежности пути каталогу."""

    path = Path(os.path.abspath(path))
    root = Path(os.path.abspath(root))

    try:

        relative_path = path.relative_to(root)

    except ValueError as error:

        raise LifecycleFilesystemError(
            "Выход за пределы разрешённого "
            "каталога запрещён."
        ) from error

    if relative_path == Path("."):
        raise LifecycleFilesystemError(
            "Операция над корневым каталогом "
            "запрещена."
        )

    return path


def validate_directory(path):
    """Проверка существующего каталога."""

    path = ensure_no_reparse_points(path)

    if not path.is_dir():
        raise LifecycleFilesystemError(
            "Указанный путь не является "
            "каталогом."
        )

    return path


def validate_regular_file(path):
    """Проверка обычного физического файла."""

    path = ensure_no_reparse_points(path)

    try:

        file_stat = path.lstat()

    except OSError as error:

        raise LifecycleFilesystemError(
            "Не удалось получить "
            "характеристики файла."
        ) from error

    if not stat.S_ISREG(file_stat.st_mode):
        raise LifecycleFilesystemError(
            "Допускается обработка "
            "только обычных файлов."
        )

    if file_stat.st_nlink != 1:
        raise LifecycleFilesystemError(
            "Обработка файлов с жёсткими "
            "ссылками запрещена."
        )

    return file_stat


def get_source_directory(source_relative_path):
    """Получение безопасного каталога источника."""

    root = validate_directory(
        DATA_SOURCES_ROOT
    )

    relative_path = validate_relative_path(
        source_relative_path
    )

    source_directory = ensure_inside_directory(
        root / relative_path,
        root
    )

    return validate_directory(
        source_directory
    )


def resolve_request_file(lifecycle_request):
    """Получение физического файла запроса."""

    source_directory = get_source_directory(
        lifecycle_request.source_relative_path
    )

    relative_path = validate_relative_path(
        lifecycle_request.relative_path
    )

    file_path = ensure_inside_directory(
        source_directory / relative_path,
        source_directory
    )

    validate_regular_file(file_path)

    if file_path.name != lifecycle_request.file_name:
        raise LifecycleConflictError(
            "Имя физического файла "
            "не соответствует запросу."
        )

    return file_path


def get_stat_signature(file_stat):
    """Return platform-specific file identity and metadata."""

    signature = (
        file_stat.st_dev,
        file_stat.st_ino,
        file_stat.st_size,
        file_stat.st_mtime_ns,
        file_stat.st_nlink,
    )

    if os.name == "nt":
        return signature

    return signature + (
        file_stat.st_ctime_ns,
    )


def calculate_file_fingerprint(path):
    """Потоковый расчёт контрольной суммы SHA-256."""

    path = Path(path)

    before = validate_regular_file(path)

    checksum = hashlib.sha256()

    total_bytes = 0

    try:

        with path.open("rb") as file:

            opened = os.fstat(
                file.fileno()
            )

            if get_stat_signature(opened) != get_stat_signature(before):
                raise LifecycleConflictError(
                    "Файл изменился перед чтением."
                )

            while True:

                chunk = file.read(
                    BUFFER_SIZE
                )

                if not chunk:
                    break

                checksum.update(chunk)

                total_bytes += len(chunk)

            after_read = os.fstat(
                file.fileno()
            )

        after = validate_regular_file(path)

    except OSError as error:

        raise LifecycleFilesystemError(
            "Не удалось прочитать файл."
        ) from error

    expected_signature = get_stat_signature(
        before
    )

    if (
        get_stat_signature(after_read)
        != expected_signature

        or get_stat_signature(after)
        != expected_signature

        or total_bytes != before.st_size
    ):
        raise LifecycleConflictError(
            "Файл изменился во время "
            "вычисления контрольной суммы."
        )

    return FileFingerprint(
        size_bytes=total_bytes,
        checksum=checksum.hexdigest(),
        modified_ns=before.st_mtime_ns,
        device=before.st_dev,
        inode=before.st_ino
    )


def validate_physical_file(lifecycle_request):
    """Сравнение физического файла со снимком."""

    path = resolve_request_file(
        lifecycle_request
    )

    fingerprint = calculate_file_fingerprint(
        path
    )

    if fingerprint.size_bytes != (
        lifecycle_request.size_bytes
    ):
        raise LifecycleConflictError(
            "Размер физического файла изменился."
        )

    if fingerprint.checksum != (
        lifecycle_request.checksum.lower()
    ):
        raise LifecycleConflictError(
            "Контрольная сумма файла изменилась."
        )

    return path, fingerprint


def ensure_file_unchanged(
    path,
    expected_fingerprint
):
    """Повторная проверка перед операцией."""

    current_fingerprint = (
        calculate_file_fingerprint(path)
    )

    if current_fingerprint != (
        expected_fingerprint
    ):
        raise LifecycleConflictError(
            "Файл изменился после "
            "предыдущей проверки."
        )

    return current_fingerprint


def create_safe_directory(root, relative_path):
    """Создание вложенного безопасного каталога."""

    root = validate_directory(root)

    relative_path = validate_relative_path(
        str(relative_path)
    )

    target = ensure_inside_directory(
        root / relative_path,
        root
    )

    current = root

    for part in relative_path.parts:

        current = current / part

        try:

            current.mkdir(
                exist_ok=True
            )

        except OSError as error:

            raise LifecycleFilesystemError(
                "Не удалось создать каталог."
            ) from error

        validate_directory(current)

    return target
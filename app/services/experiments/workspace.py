"""Безопасная рабочая среда файловых экспериментов."""

import errno
import os
import re
import shutil
import stat

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from flask import current_app

from app.services.experiments.constants import (
    BENCHMARK_RUN_PREFIX,
    BENCHMARK_DATASET_PREFIX,
    BENCHMARK_LOCK_FILENAME,
    BENCHMARK_MARKER_FILENAME,
    BENCHMARK_MARKER_CONTENT
)


# ==================================================
# Исключения исследовательского модуля
# ==================================================

class BenchmarkError(Exception):
    """Базовая ошибка файлового эксперимента."""


class WorkspaceError(BenchmarkError):
    """Ошибка экспериментальной среды."""


class BenchmarkBusyError(BenchmarkError):
    """Другой эксперимент уже выполняется."""


class InsufficientSpaceError(BenchmarkError):
    """Недостаточно свободного места на диске."""


# ==================================================
# Проверка файловых путей
# ==================================================

def is_reparse_point(path):
    """
    Проверка символических ссылок и точек
    повторной обработки файловой системы Windows.
    """

    path = Path(path)

    try:
        file_stat = path.lstat()

    except FileNotFoundError:
        return False

    if stat.S_ISLNK(file_stat.st_mode):
        return True

    attributes = getattr(
        file_stat,
        "st_file_attributes",
        0
    )

    reparse_flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        0x400
    )

    return bool(attributes & reparse_flag)


def ensure_no_reparse_points(path):
    """
    Проверка пути и всех его родительских каталогов.
    """

    path = Path(os.path.abspath(path))

    for item in (path, *path.parents):

        if is_reparse_point(item):

            raise WorkspaceError(
                "Использование символических ссылок "
                "и точек повторной обработки запрещено."
            )

    return path


def ensure_inside_directory(path, root):
    """
    Проверка принадлежности пути рабочему каталогу.

    Сам корневой каталог не считается допустимым
    объектом для операций удаления.
    """

    root = ensure_no_reparse_points(root)
    path = ensure_no_reparse_points(path)

    root = root.resolve()
    path = path.resolve()

    if path == root:

        raise WorkspaceError(
            "Операция над корневым каталогом "
            "экспериментальной среды запрещена."
        )

    if not path.is_relative_to(root):

        raise WorkspaceError(
            "Попытка выхода за пределы "
            "экспериментальной среды."
        )

    return path


# ==================================================
# Подготовка корневого каталога
# ==================================================

def prepare_benchmark_root():
    """
    Создание и проверка корневого каталога
    экспериментальной среды.
    """

    configured_root = Path(
        current_app.config["BENCHMARK_DIR"]
    )

    try:

        root = ensure_no_reparse_points(
            configured_root
        )

        # Запрещаем использование корня диска.

        if root == Path(root.anchor):

            raise WorkspaceError(
                "Корень диска нельзя использовать "
                "для файловых экспериментов."
            )

        # Защищаем остальные рабочие каталоги проекта.

        protected_paths = (
            Path(current_app.root_path),
            Path(current_app.instance_path),
            Path(current_app.root_path).parent
            / "data_sources",
            Path(current_app.config["BACKUP_DIR"]),
            Path(current_app.config["ARCHIVE_DIR"])
        )

        for protected in protected_paths:

            protected = protected.resolve()

            if (
                root == protected
                or root.is_relative_to(protected)
                or protected.is_relative_to(root)
            ):

                raise WorkspaceError(
                    "Экспериментальная директория "
                    "пересекается с защищённым "
                    "каталогом приложения."
                )

        root.mkdir(
            parents=True,
            exist_ok=True
        )

        root = ensure_no_reparse_points(root)

        if not root.is_dir():

            raise WorkspaceError(
                "Экспериментальный путь "
                "не является каталогом."
            )

        marker = root / BENCHMARK_MARKER_FILENAME

        ensure_no_reparse_points(marker)

        if marker.exists():

            if not marker.is_file():

                raise WorkspaceError(
                    "Некорректный файл-маркер "
                    "экспериментальной среды."
                )

            if marker.read_text(
                encoding="utf-8"
            ) != BENCHMARK_MARKER_CONTENT:

                raise WorkspaceError(
                    "Не удалось подтвердить "
                    "назначение рабочего каталога."
                )

        else:

            # Не используем существующий непустой
            # каталог неизвестного назначения.

            if any(root.iterdir()):

                raise WorkspaceError(
                    "Выбранный рабочий каталог "
                    "не пуст и не содержит "
                    "файл-маркер FileEco Analytics."
                )

            try:

                with marker.open(
                    "x",
                    encoding="utf-8"
                ) as file:

                    file.write(
                        BENCHMARK_MARKER_CONTENT
                    )

            except FileExistsError:

                # Другой процесс мог создать
                # маркер одновременно.

                ensure_no_reparse_points(marker)

                if marker.read_text(
                    encoding="utf-8"
                ) != BENCHMARK_MARKER_CONTENT:

                    raise WorkspaceError(
                        "Некорректный файл-маркер."
                    )

        return root

    except OSError as error:

        raise WorkspaceError(
            "Не удалось подготовить "
            "экспериментальную директорию."
        ) from error


# ==================================================
# Межпроцессная блокировка
# ==================================================

class BenchmarkLock:
    """
    Системная блокировка экспериментальной среды.

    Не допускает одновременного выполнения
    нескольких экспериментов в одном каталоге.
    """

    def __init__(self, root):

        self.root = Path(root)

        self.lock_path = (
            self.root / BENCHMARK_LOCK_FILENAME
        )

        self._file = None
        self._locked = False

    def acquire(self):
        """Получение эксклюзивной блокировки."""

        if self._locked:

            raise WorkspaceError(
                "Блокировка уже получена."
            )

        ensure_inside_directory(
            self.lock_path,
            self.root
        )

        try:

            self._file = self.lock_path.open("a+b")

            self._file.seek(
                0,
                os.SEEK_END
            )

            if self._file.tell() == 0:

                self._file.write(b"\0")
                self._file.flush()

            self._file.seek(0)

            if os.name == "nt":

                import msvcrt

                msvcrt.locking(
                    self._file.fileno(),
                    msvcrt.LK_NBLCK,
                    1
                )

            else:

                import fcntl

                fcntl.flock(
                    self._file.fileno(),
                    fcntl.LOCK_EX
                    | fcntl.LOCK_NB
                )

            self._locked = True

        except OSError as error:

            if self._file is not None:

                self._file.close()
                self._file = None

            busy_errors = {
                errno.EACCES,
                errno.EAGAIN,
                errno.EDEADLK
            }

            if (
                error.errno in busy_errors
                or getattr(
                    error,
                    "winerror",
                    None
                ) in (32, 33)
            ):

                raise BenchmarkBusyError(
                    "Другой эксперимент уже "
                    "выполняется. Дождитесь "
                    "его завершения."
                ) from error

            raise WorkspaceError(
                "Не удалось получить блокировку "
                "экспериментальной среды."
            ) from error

    def release(self):
        """Освобождение системной блокировки."""

        if self._file is None:
            return

        try:

            if self._locked:

                self._file.seek(0)

                if os.name == "nt":

                    import msvcrt

                    msvcrt.locking(
                        self._file.fileno(),
                        msvcrt.LK_UNLCK,
                        1
                    )

                else:

                    import fcntl

                    fcntl.flock(
                        self._file.fileno(),
                        fcntl.LOCK_UN
                    )

        finally:

            self._file.close()

            self._file = None
            self._locked = False

    def __enter__(self):

        self.acquire()

        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback
    ):

        self.release()

        return False


# ==================================================
# Проверка свободного места
# ==================================================

def check_available_space(
    root,
    file_count,
    file_size_bytes
):
    """
    Проверка достаточности свободного места
    для создания экспериментального набора.
    """

    if (
        type(file_count) is not int
        or type(file_size_bytes) is not int
        or file_count <= 0
        or file_size_bytes <= 0
    ):

        raise WorkspaceError(
            "Некорректные параметры "
            "экспериментального набора."
        )

    config = current_app.config

    if not (
        config["BENCHMARK_MIN_FILE_COUNT"]
        <= file_count
        <= config["BENCHMARK_MAX_FILE_COUNT"]
    ):

        raise WorkspaceError(
            "Недопустимое количество файлов."
        )

    if not (
        config["BENCHMARK_MIN_FILE_SIZE"]
        <= file_size_bytes
        <= config["BENCHMARK_MAX_FILE_SIZE"]
    ):

        raise WorkspaceError(
            "Недопустимый размер файла."
        )

    logical_size = (
        file_count * file_size_bytes
    )

    if logical_size > config[
        "BENCHMARK_MAX_DATASET_BYTES"
    ]:

        raise WorkspaceError(
            "Объём экспериментального набора "
            "превышает допустимое ограничение."
        )

    # Приблизительно учитываем размер блоков
    # размещения и служебные данные файловой системы.

    allocation_unit = 64 * 1024

    allocated_file_size = (
        (
            file_size_bytes
            + allocation_unit
            - 1
        )
        // allocation_unit
    ) * allocation_unit

    estimated_size = file_count * (
        allocated_file_size + 4096
    )

    reserve = config[
        "BENCHMARK_MIN_FREE_SPACE_BYTES"
    ]

    required_space = estimated_size + reserve

    try:

        disk_usage = shutil.disk_usage(root)

    except OSError as error:

        raise WorkspaceError(
            "Не удалось определить объём "
            "свободного места на диске."
        ) from error

    if disk_usage.free < required_space:

        raise InsufficientSpaceError(
            "Недостаточно свободного места "
            "для проведения эксперимента."
        )

    return {
        "logical_size_bytes": logical_size,
        "estimated_size_bytes": estimated_size,
        "required_space_bytes": required_space,
        "free_space_bytes": disk_usage.free,
        "reserved_space_bytes": reserve
    }


# ==================================================
# Безопасная очистка
# ==================================================

def ensure_safe_directory_tree(directory):
    """
    Проверка содержимого каталога перед удалением.

    При обнаружении ссылок очистка запрещается.
    """

    directory = ensure_no_reparse_points(
        directory
    )

    with os.scandir(directory) as entries:

        for entry in entries:

            entry_path = Path(entry.path)

            if is_reparse_point(entry_path):

                raise WorkspaceError(
                    "В экспериментальном каталоге "
                    "обнаружена запрещённая ссылка. "
                    "Автоматическая очистка остановлена."
                )

            if entry.is_dir(
                follow_symlinks=False
            ):

                ensure_safe_directory_tree(
                    entry_path
                )

            elif not entry.is_file(
                follow_symlinks=False
            ):

                raise WorkspaceError(
                    "Обнаружен неподдерживаемый "
                    "объект файловой системы."
                )


# ==================================================
# Рабочая среда отдельного эксперимента
# ==================================================

class ExperimentWorkspace:
    """
    Изолированный рабочий каталог
    отдельного файлового эксперимента.
    """

    def __init__(self, root, experiment_id):

        self.root = Path(root)

        self.experiment_id = str(
            experiment_id
        )

        if not re.fullmatch(
            r"[0-9a-f]{32}",
            self.experiment_id
        ):

            raise WorkspaceError(
                "Некорректный идентификатор "
                "эксперимента."
            )

        self.path = self.root / (
            BENCHMARK_RUN_PREFIX
            + self.experiment_id
        )

        self._created = False

    def create(self):
        """Создание уникального рабочего каталога."""

        self.path = ensure_inside_directory(
            self.path,
            self.root
        )

        try:

            self.path.mkdir(
                parents=False,
                exist_ok=False
            )

            self._created = True

        except OSError as error:

            raise WorkspaceError(
                "Не удалось создать рабочий "
                "каталог эксперимента."
            ) from error

        return self.path

    def create_dataset(
        self,
        file_count,
        file_size_bytes
    ):
        """Создание каталога тестового набора."""

        if not self._created:

            raise WorkspaceError(
                "Рабочая среда не создана."
            )

        check_available_space(
            self.root,
            file_count,
            file_size_bytes
        )

        dataset_path = self.path / (
            BENCHMARK_DATASET_PREFIX
            + str(file_count)
        )

        dataset_path = ensure_inside_directory(
            dataset_path,
            self.path
        )

        try:

            dataset_path.mkdir(
                parents=False,
                exist_ok=False
            )

        except OSError as error:

            raise WorkspaceError(
                "Не удалось создать каталог "
                "экспериментального набора."
            ) from error

        return dataset_path

    def remove_dataset(self, file_count):
        """Безопасное удаление тестового набора."""

        if not self._created:

            raise WorkspaceError(
                "Рабочая среда не создана."
            )

        if (
            type(file_count) is not int
            or file_count <= 0
        ):

            raise WorkspaceError(
                "Некорректное количество файлов."
            )

        dataset_path = self.path / (
            BENCHMARK_DATASET_PREFIX
            + str(file_count)
        )

        dataset_path = ensure_inside_directory(
            dataset_path,
            self.path
        )

        if not dataset_path.exists():
            return

        try:

            ensure_safe_directory_tree(
                dataset_path
            )

            shutil.rmtree(dataset_path)

        except OSError as error:

            raise WorkspaceError(
                "Не удалось удалить "
                "экспериментальный набор."
            ) from error

    def cleanup(self):
        """Очистка рабочего каталога эксперимента."""

        if not self._created:
            return

        path = ensure_inside_directory(
            self.path,
            self.root
        )

        expected_name = (
            BENCHMARK_RUN_PREFIX
            + self.experiment_id
        )

        if (
            path.parent != self.root.resolve()
            or path.name != expected_name
        ):

            raise WorkspaceError(
                "Не удалось подтвердить "
                "безопасность удаления каталога."
            )

        if not path.exists():

            self._created = False

            return

        try:

            ensure_safe_directory_tree(path)

            shutil.rmtree(path)

            self._created = False

        except OSError as error:

            raise WorkspaceError(
                "Не удалось очистить "
                "рабочую среду эксперимента."
            ) from error


# ==================================================
# Управление жизненным циклом рабочей среды
# ==================================================

@contextmanager
def benchmark_workspace(experiment_id=None):
    """
    Создание изолированной рабочей среды.

    Блокировка сохраняется на протяжении всего
    эксперимента, включая очистку временных данных.
    """

    root = prepare_benchmark_root()

    if experiment_id is None:

        experiment_id = uuid4().hex

    with BenchmarkLock(root):

        workspace = ExperimentWorkspace(
            root=root,
            experiment_id=experiment_id
        )

        workspace.create()

        try:

            yield workspace

        except BaseException:

            try:

                workspace.cleanup()

            except Exception:

                current_app.logger.exception(
                    "Не удалось очистить рабочую "
                    "среду после ошибки эксперимента."
                )

            raise

        else:

            workspace.cleanup()
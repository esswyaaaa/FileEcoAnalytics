"""Измерение производительности файловых операций."""

import os
import re
import stat

from dataclasses import dataclass
from pathlib import Path
from time import perf_counter_ns

from flask import current_app

from app.services.experiments.constants import (
    OperationType,
    OPERATION_LABELS,
    NANOSECONDS_PER_MILLISECOND,
    NANOSECONDS_PER_SECOND,
    MIB,
    BENCHMARK_RUN_PREFIX,
    BENCHMARK_DATASET_PREFIX,
    BENCHMARK_MARKER_FILENAME,
    BENCHMARK_MARKER_CONTENT
)

from app.services.experiments.workspace import (
    BenchmarkError,
    ensure_inside_directory,
    ensure_no_reparse_points
)

from app.services.experiments.generator import (
    build_filename
)


# ==================================================
# Исключения
# ==================================================

class OperationError(BenchmarkError):
    """Ошибка выполнения файловой операции."""


# ==================================================
# Результат отдельного измерения
# ==================================================

@dataclass(frozen=True)
class OperationMeasurement:
    """Результат измерения файловой операции."""

    operation: OperationType

    file_count: int

    duration_ns: int

    operations_count: int = 1

    processed_bytes: int = 0

    examined_objects: int = 0

    @property
    def duration_ms(self):
        """Продолжительность в миллисекундах."""

        return (
            self.duration_ns
            / NANOSECONDS_PER_MILLISECOND
        )

    @property
    def duration_seconds(self):
        """Продолжительность в секундах."""

        return (
            self.duration_ns
            / NANOSECONDS_PER_SECOND
        )

    @property
    def operations_per_second(self):
        """Количество операций в секунду."""

        if self.duration_ns <= 0:
            return None

        return (
            self.operations_count
            / self.duration_seconds
        )

    @property
    def throughput_mib_per_second(self):
        """Скорость обработки содержимого файлов."""

        if (
            self.duration_ns <= 0
            or self.processed_bytes <= 0
        ):
            return None

        return (
            self.processed_bytes
            / MIB
            / self.duration_seconds
        )

    def to_dict(self):
        """Сериализация результата измерения."""

        return {
            "operation": self.operation.value,

            "operation_title": OPERATION_LABELS[
                self.operation
            ],

            "file_count": self.file_count,

            "duration_ns": self.duration_ns,

            "duration_ms": self.duration_ms,

            "operations_count": (
                self.operations_count
            ),

            "processed_bytes": (
                self.processed_bytes
            ),

            "examined_objects": (
                self.examined_objects
            ),

            "operations_per_second": (
                self.operations_per_second
            ),

            "throughput_mib_per_second": (
                self.throughput_mib_per_second
            )
        }


# ==================================================
# Проверка экспериментального каталога
# ==================================================

def validate_operation_directory(
    directory,
    file_count
):
    """Проверка каталога перед измерением."""

    if type(file_count) is not int:

        raise OperationError(
            "Количество файлов должно быть "
            "целым числом."
        )

    config = current_app.config

    if not (
        config["BENCHMARK_MIN_FILE_COUNT"]
        <= file_count
        <= config["BENCHMARK_MAX_FILE_COUNT"]
    ):

        raise OperationError(
            "Недопустимое количество файлов."
        )

    try:

        root = ensure_no_reparse_points(
            config["BENCHMARK_DIR"]
        ).resolve()

        directory = ensure_inside_directory(
            directory,
            root
        )

        marker = root / BENCHMARK_MARKER_FILENAME

        ensure_no_reparse_points(marker)

        if not marker.is_file():

            raise OperationError(
                "Экспериментальная среда "
                "не инициализирована."
            )

        if marker.read_text(
            encoding="utf-8"
        ) != BENCHMARK_MARKER_CONTENT:

            raise OperationError(
                "Некорректный маркер "
                "экспериментальной среды."
            )

        experiment_directory = directory.parent

        experiment_pattern = (
            re.escape(BENCHMARK_RUN_PREFIX)
            + r"[0-9a-f]{32}"
        )

        if not re.fullmatch(
            experiment_pattern,
            experiment_directory.name
        ):

            raise OperationError(
                "Некорректный каталог эксперимента."
            )

        if experiment_directory.parent != root:

            raise OperationError(
                "Недопустимая структура "
                "экспериментального каталога."
            )

        expected_name = (
            BENCHMARK_DATASET_PREFIX
            + str(file_count)
        )

        if directory.name != expected_name:

            raise OperationError(
                "Каталог не соответствует "
                "параметрам измерения."
            )

        if not directory.is_dir():

            raise OperationError(
                "Экспериментальный каталог "
                "не существует."
            )

        return directory

    except OSError as error:

        raise OperationError(
            "Не удалось проверить "
            "экспериментальный каталог."
        ) from error


# ==================================================
# Проверка экспериментального файла
# ==================================================

def get_operation_file(
    directory,
    file_count,
    file_number,
    must_exist=True
):
    """Получение безопасного пути к тестовому файлу."""

    directory = validate_operation_directory(
        directory,
        file_count
    )

    if (
        type(file_number) is not int
        or file_number <= 0
        or file_number > file_count + 1
    ):

        raise OperationError(
            "Некорректный номер "
            "экспериментального файла."
        )

    file_path = ensure_inside_directory(
        directory / build_filename(file_number),
        directory
    )

    try:

        file_stat = file_path.lstat()

    except FileNotFoundError:

        if must_exist:

            raise OperationError(
                "Экспериментальный файл "
                "не существует."
            )

        return file_path

    except OSError as error:

        raise OperationError(
            "Не удалось проверить "
            "экспериментальный файл."
        ) from error

    if not must_exist:

        raise OperationError(
            "Создаваемый файл уже существует."
        )

    if not stat.S_ISREG(file_stat.st_mode):

        raise OperationError(
            "Объект не является обычным файлом."
        )

    # Запрещаем работу с жёсткими ссылками.

    if file_stat.st_nlink != 1:

        raise OperationError(
            "Использование жёстких ссылок "
            "в экспериментальной среде запрещено."
        )

    return file_path


# ==================================================
# Проверка содержимого
# ==================================================

def validate_content(content):
    """Проверка подготовленного содержимого файла."""

    if not isinstance(content, bytes):

        raise OperationError(
            "Содержимое должно быть "
            "последовательностью байтов."
        )

    config = current_app.config

    if not (
        config["BENCHMARK_MIN_FILE_SIZE"]
        <= len(content)
        <= config["BENCHMARK_MAX_FILE_SIZE"]
    ):

        raise OperationError(
            "Недопустимый размер содержимого."
        )

    return content


# ==================================================
# Формирование результата
# ==================================================

def build_measurement(
    operation,
    file_count,
    started_ns,
    finished_ns,
    processed_bytes=0,
    examined_objects=0
):
    """Формирование результата измерения."""

    duration_ns = finished_ns - started_ns

    if duration_ns < 0:

        raise OperationError(
            "Получена некорректная "
            "продолжительность операции."
        )

    return OperationMeasurement(
        operation=operation,
        file_count=file_count,
        duration_ns=duration_ns,
        operations_count=1,
        processed_bytes=processed_bytes,
        examined_objects=examined_objects
    )


# ==================================================
# 1. Создание файла
# ==================================================

def measure_create(
    directory,
    file_count,
    content
):
    """
    Измерение создания дополнительного файла.

    Исходный каталог содержит file_count файлов.
    Создаётся файл с номером file_count + 1.
    """

    content = validate_content(content)

    file_path = get_operation_file(
        directory=directory,
        file_count=file_count,
        file_number=file_count + 1,
        must_exist=False
    )

    try:

        started_ns = perf_counter_ns()

        with file_path.open("xb") as file:

            written_bytes = file.write(content)

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение создания файла."
        ) from error

    if written_bytes != len(content):

        raise OperationError(
            "Содержимое файла записано "
            "не полностью."
        )

    return build_measurement(
        operation=OperationType.CREATE,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns,
        processed_bytes=written_bytes
    )


# ==================================================
# 2. Чтение файла
# ==================================================

def measure_read(
    directory,
    file_count,
    file_number
):
    """Измерение полного чтения файла."""

    file_path = get_operation_file(
        directory=directory,
        file_count=file_count,
        file_number=file_number
    )

    try:

        expected_size = file_path.stat().st_size

        started_ns = perf_counter_ns()

        with file_path.open("rb") as file:

            content = file.read()

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение чтения файла."
        ) from error

    if len(content) != expected_size:

        raise OperationError(
            "Содержимое файла прочитано "
            "не полностью."
        )

    return build_measurement(
        operation=OperationType.READ,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns,
        processed_bytes=len(content)
    )


# ==================================================
# 3. Запись в файл
# ==================================================

def measure_write(
    directory,
    file_count,
    file_number,
    content
):
    """Измерение перезаписи существующего файла."""

    content = validate_content(content)

    file_path = get_operation_file(
        directory=directory,
        file_count=file_count,
        file_number=file_number
    )

    try:

        if file_path.stat().st_size != len(content):

            raise OperationError(
                "Размер нового содержимого "
                "не соответствует размеру файла."
            )

        started_ns = perf_counter_ns()

        with file_path.open("r+b") as file:

            written_bytes = file.write(content)

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение записи в файл."
        ) from error

    if written_bytes != len(content):

        raise OperationError(
            "Содержимое файла записано "
            "не полностью."
        )

    return build_measurement(
        operation=OperationType.WRITE,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns,
        processed_bytes=written_bytes
    )


# ==================================================
# 4. Поиск файла
# ==================================================

def measure_search(
    directory,
    file_count,
    file_number
):
    """
    Измерение поиска файла по имени.

    Используется последовательный перебор
    объектов каталога.
    """

    directory = validate_operation_directory(
        directory,
        file_count
    )

    if (
        type(file_number) is not int
        or not 1 <= file_number <= file_count
    ):

        raise OperationError(
            "Некорректный номер искомого файла."
        )

    target_name = build_filename(file_number)

    found = False

    examined_objects = 0

    try:

        started_ns = perf_counter_ns()

        with os.scandir(directory) as entries:

            for entry in entries:

                examined_objects += 1

                if entry.name == target_name:

                    found = True

                    break

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение поиска файла."
        ) from error

    if not found:

        raise OperationError(
            "Искомый экспериментальный "
            "файл не найден."
        )

    return build_measurement(
        operation=OperationType.SEARCH,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns,
        examined_objects=examined_objects
    )


# ==================================================
# 5. Получение метаданных
# ==================================================

def measure_metadata(
    directory,
    file_count,
    file_number
):
    """Измерение получения метаданных файла."""

    file_path = get_operation_file(
        directory=directory,
        file_count=file_count,
        file_number=file_number
    )

    try:

        started_ns = perf_counter_ns()

        metadata = os.stat(
            file_path,
            follow_symlinks=False
        )

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение получения метаданных."
        ) from error

    if not stat.S_ISREG(metadata.st_mode):

        raise OperationError(
            "Обнаружен неподдерживаемый "
            "объект файловой системы."
        )

    return build_measurement(
        operation=OperationType.METADATA,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns
    )


# ==================================================
# 6. Перечисление объектов
# ==================================================

def measure_list(
    directory,
    file_count
):
    """Измерение перечисления объектов каталога."""

    directory = validate_operation_directory(
        directory,
        file_count
    )

    try:

        started_ns = perf_counter_ns()

        objects = os.listdir(directory)

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение перечисления объектов."
        ) from error

    if len(objects) != file_count:

        raise OperationError(
            "Количество объектов каталога "
            "не соответствует параметрам "
            "экспериментального набора."
        )

    return build_measurement(
        operation=OperationType.LIST,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns,
        examined_objects=len(objects)
    )


# ==================================================
# 7. Удаление файла
# ==================================================

def measure_delete(
    directory,
    file_count,
    file_number
):
    """Измерение удаления экспериментального файла."""

    file_path = get_operation_file(
        directory=directory,
        file_count=file_count,
        file_number=file_number
    )

    try:

        started_ns = perf_counter_ns()

        file_path.unlink()

        finished_ns = perf_counter_ns()

    except OSError as error:

        raise OperationError(
            "Не удалось выполнить "
            "измерение удаления файла."
        ) from error

    return build_measurement(
        operation=OperationType.DELETE,
        file_count=file_count,
        started_ns=started_ns,
        finished_ns=finished_ns
    )


# ==================================================
# Единый интерфейс измерения
# ==================================================

def measure_operation(
    operation,
    directory,
    file_count,
    file_number=None,
    content=None
):
    """
    Выполнение выбранной файловой операции.

    Используется экспериментальным движком
    для унифицированного запуска измерений.
    """

    try:

        operation = OperationType(operation)

    except (ValueError, TypeError) as error:

        raise OperationError(
            "Неизвестный тип файловой операции."
        ) from error

    if operation == OperationType.CREATE:

        return measure_create(
            directory=directory,
            file_count=file_count,
            content=content
        )

    if operation == OperationType.READ:

        return measure_read(
            directory=directory,
            file_count=file_count,
            file_number=file_number
        )

    if operation == OperationType.WRITE:

        return measure_write(
            directory=directory,
            file_count=file_count,
            file_number=file_number,
            content=content
        )

    if operation == OperationType.SEARCH:

        return measure_search(
            directory=directory,
            file_count=file_count,
            file_number=file_number
        )

    if operation == OperationType.METADATA:

        return measure_metadata(
            directory=directory,
            file_count=file_count,
            file_number=file_number
        )

    if operation == OperationType.LIST:

        return measure_list(
            directory=directory,
            file_count=file_count
        )

    if operation == OperationType.DELETE:

        return measure_delete(
            directory=directory,
            file_count=file_count,
            file_number=file_number
        )

    raise OperationError(
        "Файловая операция не поддерживается."
    )
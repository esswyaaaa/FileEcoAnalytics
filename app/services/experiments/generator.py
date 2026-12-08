"""Генерация воспроизводимых наборов тестовых файлов."""

import hashlib
import random
import re

from dataclasses import dataclass
from pathlib import Path

from flask import current_app

from app.services.experiments.constants import (
    BENCHMARK_FILE_PREFIX,
    BENCHMARK_FILE_EXTENSION,
    BENCHMARK_RUN_PREFIX,
    BENCHMARK_DATASET_PREFIX,
    BENCHMARK_MARKER_FILENAME,
    BENCHMARK_MARKER_CONTENT
)

from app.services.experiments.workspace import (
    BenchmarkError,
    ensure_inside_directory,
    ensure_no_reparse_points,
    check_available_space
)


# ==================================================
# Настройки генерации
# ==================================================

DEFAULT_RANDOM_SEED = 2026

MIN_RANDOM_SEED = 0

MAX_RANDOM_SEED = 2 ** 32 - 1

FILE_NUMBER_WIDTH = 6


# ==================================================
# Исключения
# ==================================================

class GeneratorError(BenchmarkError):
    """Ошибка генерации экспериментальных файлов."""


# ==================================================
# Информация о созданном наборе
# ==================================================

@dataclass(frozen=True)
class GeneratedDataset:
    """Описание созданного экспериментального набора."""

    directory: Path

    file_count: int

    file_size_bytes: int

    total_size_bytes: int

    seed: int

    files: tuple[Path, ...]

    def to_dict(self):
        """Получение сериализуемого описания набора."""

        return {
            "file_count": self.file_count,
            "file_size_bytes": self.file_size_bytes,
            "total_size_bytes": self.total_size_bytes,
            "seed": self.seed
        }


# ==================================================
# Проверка параметров генерации
# ==================================================

def validate_generation_parameters(
    file_count,
    file_size_bytes,
    seed=DEFAULT_RANDOM_SEED
):
    """Проверка допустимости параметров набора."""

    config = current_app.config

    if type(file_count) is not int:

        raise GeneratorError(
            "Количество файлов должно быть "
            "целым числом."
        )

    if not (
        config["BENCHMARK_MIN_FILE_COUNT"]
        <= file_count
        <= config["BENCHMARK_MAX_FILE_COUNT"]
    ):

        raise GeneratorError(
            "Количество файлов выходит "
            "за допустимые пределы."
        )

    if type(file_size_bytes) is not int:

        raise GeneratorError(
            "Размер файла должен быть "
            "целым числом."
        )

    if not (
        config["BENCHMARK_MIN_FILE_SIZE"]
        <= file_size_bytes
        <= config["BENCHMARK_MAX_FILE_SIZE"]
    ):

        raise GeneratorError(
            "Размер файла выходит "
            "за допустимые пределы."
        )

    if type(seed) is not int:

        raise GeneratorError(
            "Начальное значение генератора "
            "должно быть целым числом."
        )

    if not (
        MIN_RANDOM_SEED
        <= seed
        <= MAX_RANDOM_SEED
    ):

        raise GeneratorError(
            "Недопустимое начальное значение "
            "генератора."
        )

    total_size_bytes = (
        file_count * file_size_bytes
    )

    if total_size_bytes > config[
        "BENCHMARK_MAX_DATASET_BYTES"
    ]:

        raise GeneratorError(
            "Общий размер экспериментального "
            "набора превышает допустимый предел."
        )

    return total_size_bytes


# ==================================================
# Формирование имён файлов
# ==================================================

def build_filename(file_number):
    """Формирование имени экспериментального файла."""

    if (
        type(file_number) is not int
        or file_number <= 0
    ):

        raise GeneratorError(
            "Некорректный порядковый номер файла."
        )

    return (
        f"{BENCHMARK_FILE_PREFIX}"
        f"{file_number:0{FILE_NUMBER_WIDTH}d}"
        f"{BENCHMARK_FILE_EXTENSION}"
    )


# ==================================================
# Генерация содержимого файлов
# ==================================================

def generate_file_content(
    file_size_bytes,
    seed=DEFAULT_RANDOM_SEED,
    file_number=1
):
    """
    Создание воспроизводимого псевдослучайного
    содержимого заданного размера.

    Содержимое зависит от начального значения
    генератора и порядкового номера файла.
    """

    if (
        type(file_size_bytes) is not int
        or file_size_bytes <= 0
        or file_size_bytes > current_app.config[
            "BENCHMARK_MAX_FILE_SIZE"
        ]
    ):

        raise GeneratorError(
            "Недопустимый размер содержимого."
        )

    if (
        type(seed) is not int
        or not MIN_RANDOM_SEED
        <= seed
        <= MAX_RANDOM_SEED
    ):

        raise GeneratorError(
            "Некорректное начальное значение "
            "генератора."
        )

    if (
        type(file_number) is not int
        or file_number <= 0
    ):

        raise GeneratorError(
            "Некорректный номер файла."
        )

    # Формирование индивидуального начального
    # значения для каждого файла.

    seed_material = (
        f"{seed}:{file_number}"
    ).encode("utf-8")

    seed_digest = hashlib.sha256(
        seed_material
    ).digest()

    individual_seed = int.from_bytes(
        seed_digest,
        byteorder="big"
    )

    # Используем отдельный экземпляр генератора,
    # не изменяя глобальное состояние random.

    generator = random.Random(
        individual_seed
    )

    return generator.randbytes(
        file_size_bytes
    )


# ==================================================
# Проверка каталога экспериментального набора
# ==================================================

def validate_dataset_directory(
    directory,
    file_count
):
    """
    Проверка каталога перед созданием файлов.

    Допустимая структура:

    benchmark_data/
        experiment_<uuid>/
            dataset_<file_count>/
    """

    try:

        root = ensure_no_reparse_points(
            current_app.config["BENCHMARK_DIR"]
        ).resolve()

        directory = ensure_inside_directory(
            directory,
            root
        )

        marker = root / BENCHMARK_MARKER_FILENAME

        ensure_no_reparse_points(marker)

        if not marker.is_file():

            raise GeneratorError(
                "Экспериментальная среда "
                "не инициализирована."
            )

        if marker.read_text(
            encoding="utf-8"
        ) != BENCHMARK_MARKER_CONTENT:

            raise GeneratorError(
                "Некорректный маркер "
                "экспериментальной среды."
            )

        experiment_directory = directory.parent

        expected_pattern = (
            re.escape(BENCHMARK_RUN_PREFIX)
            + r"[0-9a-f]{32}"
        )

        if not re.fullmatch(
            expected_pattern,
            experiment_directory.name
        ):

            raise GeneratorError(
                "Некорректный рабочий каталог "
                "эксперимента."
            )

        if experiment_directory.parent != root:

            raise GeneratorError(
                "Недопустимая структура "
                "экспериментальной среды."
            )

        expected_dataset_name = (
            BENCHMARK_DATASET_PREFIX
            + str(file_count)
        )

        if directory.name != expected_dataset_name:

            raise GeneratorError(
                "Название каталога не соответствует "
                "параметрам экспериментального набора."
            )

        if not directory.is_dir():

            raise GeneratorError(
                "Каталог экспериментального "
                "набора не существует."
            )

        if any(directory.iterdir()):

            raise GeneratorError(
                "Каталог экспериментального "
                "набора должен быть пустым."
            )

        return directory

    except OSError as error:

        raise GeneratorError(
            "Не удалось проверить каталог "
            "экспериментального набора."
        ) from error


# ==================================================
# Создание отдельного файла
# ==================================================

def create_test_file(
    directory,
    file_number,
    content
):
    """
    Создание отдельного экспериментального файла.

    Существующие файлы не перезаписываются.
    """

    if not isinstance(content, bytes):

        raise GeneratorError(
            "Содержимое файла должно быть "
            "представлено последовательностью байтов."
        )

    if not (
        0 < len(content)
        <= current_app.config[
            "BENCHMARK_MAX_FILE_SIZE"
        ]
    ):

        raise GeneratorError(
            "Недопустимый размер содержимого файла."
        )

    directory = ensure_no_reparse_points(
        directory
    ).resolve()

    root = ensure_no_reparse_points(
        current_app.config["BENCHMARK_DIR"]
    ).resolve()

    directory = ensure_inside_directory(
        directory,
        root
    )

    filename = build_filename(
        file_number
    )

    file_path = ensure_inside_directory(
        directory / filename,
        directory
    )

    try:

        # Режим xb:
        # x — эксклюзивное создание нового файла;
        # b — двоичный режим.

        with file_path.open("xb") as file:

            written_bytes = file.write(
                content
            )

            if written_bytes != len(content):

                raise GeneratorError(
                    "Не удалось записать "
                    "полное содержимое файла."
                )

        return file_path

    except FileExistsError as error:

        raise GeneratorError(
            "Экспериментальный файл "
            "с таким именем уже существует."
        ) from error

    except OSError as error:

        raise GeneratorError(
            "Не удалось создать "
            "экспериментальный файл."
        ) from error


# ==================================================
# Генерация полного набора
# ==================================================

def generate_dataset(
    directory,
    file_count,
    file_size_bytes,
    seed=DEFAULT_RANDOM_SEED,
    progress_callback=None
):
    """
    Создание полного набора экспериментальных файлов.

    progress_callback — необязательная функция,
    принимающая количество созданных файлов
    и общее количество файлов.
    """

    total_size_bytes = (
        validate_generation_parameters(
            file_count=file_count,
            file_size_bytes=file_size_bytes,
            seed=seed
        )
    )

    directory = validate_dataset_directory(
        directory=directory,
        file_count=file_count
    )

    if (
        progress_callback is not None
        and not callable(progress_callback)
    ):

        raise GeneratorError(
            "Обработчик прогресса должен "
            "быть вызываемой функцией."
        )

    check_available_space(
        root=directory,
        file_count=file_count,
        file_size_bytes=file_size_bytes
    )

    created_files = []

    # Ограничиваем частоту уведомлений
    # о прогрессе примерно одним процентом.

    progress_interval = max(
        1,
        (file_count + 99) // 100
    )

    if progress_callback is not None:

        progress_callback(
            0,
            file_count
        )

    for file_number in range(
        1,
        file_count + 1
    ):

        content = generate_file_content(
            file_size_bytes=file_size_bytes,
            seed=seed,
            file_number=file_number
        )

        file_path = create_test_file(
            directory=directory,
            file_number=file_number,
            content=content
        )

        created_files.append(
            file_path
        )

        if progress_callback is not None:

            if (
                file_number % progress_interval == 0
                or file_number == file_count
            ):

                progress_callback(
                    file_number,
                    file_count
                )

    return GeneratedDataset(
        directory=directory,
        file_count=file_count,
        file_size_bytes=file_size_bytes,
        total_size_bytes=total_size_bytes,
        seed=seed,
        files=tuple(created_files)
    )
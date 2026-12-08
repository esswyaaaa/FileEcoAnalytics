"""Движок проведения файловых экспериментов."""

import platform
import random
import stat

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

from flask import current_app

from app.services.experiments.constants import (
    OperationType,
    ExperimentStatus,
    ExperimentStage,
    EXPERIMENT_STAGE_LABELS,
    DEFAULT_OPERATIONS,
    NANOSECONDS_PER_SECOND
)

from app.services.experiments.workspace import (
    BenchmarkError,
    benchmark_workspace
)

from app.services.experiments.generator import (
    DEFAULT_RANDOM_SEED,
    MAX_RANDOM_SEED,
    validate_generation_parameters,
    generate_file_content,
    generate_dataset,
    create_test_file,
    build_filename
)

from app.services.experiments.operations import (
    OperationMeasurement,
    get_operation_file,
    measure_operation
)


# ==================================================
# Исключения экспериментального движка
# ==================================================

class ExperimentError(BenchmarkError):
    """Ошибка проведения эксперимента."""


class ExperimentCancelledError(ExperimentError):
    """Эксперимент отменён пользователем."""


# ==================================================
# Настройки эксперимента
# ==================================================

@dataclass(frozen=True)
class ExperimentParameters:
    """Параметры файлового исследования."""

    file_counts: tuple[int, ...] = (
        100,
        500,
        1000,
        5000,
        10000
    )

    file_size_bytes: int = 4096

    repetitions: int = 5

    operations: tuple[OperationType, ...] = (
        DEFAULT_OPERATIONS
    )

    seed: int = DEFAULT_RANDOM_SEED

    @property
    def total_measurements(self):
        """Общее количество измерений."""

        return (
            len(self.file_counts)
            * len(self.operations)
            * self.repetitions
        )

    @property
    def total_dataset_bytes(self):
        """Суммарный логический объём наборов."""

        return (
            sum(self.file_counts)
            * self.file_size_bytes
        )

    def to_dict(self):
        """Сериализация параметров эксперимента."""

        return {
            "file_counts": list(
                self.file_counts
            ),

            "file_size_bytes": (
                self.file_size_bytes
            ),

            "repetitions": self.repetitions,

            "operations": [
                operation.value
                for operation in self.operations
            ],

            "seed": self.seed,

            "total_measurements": (
                self.total_measurements
            ),

            "total_dataset_bytes": (
                self.total_dataset_bytes
            )
        }


# ==================================================
# Информация о прогрессе
# ==================================================

@dataclass(frozen=True)
class ExperimentProgress:
    """Текущее состояние выполнения эксперимента."""

    stage: ExperimentStage

    completed_measurements: int

    total_measurements: int

    file_count: int | None = None

    operation: OperationType | None = None

    repetition: int | None = None

    generated_files: int | None = None

    @property
    def percent(self):
        """Доля завершённых измерений."""

        if self.total_measurements <= 0:
            return 0.0

        return round(
            min(
                100.0,
                self.completed_measurements
                / self.total_measurements
                * 100
            ),
            2
        )

    def to_dict(self):
        """Сериализация состояния эксперимента."""

        return {
            "stage": self.stage.value,

            "stage_title": (
                EXPERIMENT_STAGE_LABELS[
                    self.stage
                ]
            ),

            "completed_measurements": (
                self.completed_measurements
            ),

            "total_measurements": (
                self.total_measurements
            ),

            "percent": self.percent,

            "file_count": self.file_count,

            "operation": (
                self.operation.value
                if self.operation is not None
                else None
            ),

            "repetition": self.repetition,

            "generated_files": (
                self.generated_files
            )
        }


# ==================================================
# Отдельное экспериментальное измерение
# ==================================================

@dataclass(frozen=True)
class ExperimentSample:
    """Результат одного повторения операции."""

    measurement: OperationMeasurement

    repetition: int

    sequence_number: int

    target_file_number: int | None = None

    def to_dict(self):
        """Сериализация экспериментального измерения."""

        result = self.measurement.to_dict()

        result.update({
            "repetition": self.repetition,

            "sequence_number": (
                self.sequence_number
            ),

            "target_file_number": (
                self.target_file_number
            )
        })

        return result


# ==================================================
# Результат завершённого эксперимента
# ==================================================

@dataclass(frozen=True)
class ExperimentResult:
    """Полный результат проведения исследования."""

    experiment_id: str

    parameters: ExperimentParameters

    started_at: datetime

    finished_at: datetime

    duration_ns: int

    environment: dict

    measurements: tuple[ExperimentSample, ...]

    status: ExperimentStatus = (
        ExperimentStatus.COMPLETED
    )

    @property
    def duration_seconds(self):
        """Продолжительность всего эксперимента."""

        return (
            self.duration_ns
            / NANOSECONDS_PER_SECOND
        )

    @property
    def measurements_count(self):
        """Количество выполненных измерений."""

        return len(
            self.measurements
        )

    def to_dict(self):
        """Сериализация результатов исследования."""

        return {
            "experiment_id": (
                self.experiment_id
            ),

            "status": self.status.value,

            "parameters": (
                self.parameters.to_dict()
            ),

            "started_at": self.started_at,

            "finished_at": self.finished_at,

            "duration_ns": self.duration_ns,

            "duration_seconds": (
                self.duration_seconds
            ),

            "environment": dict(
                self.environment
            ),

            "measurements_count": (
                self.measurements_count
            ),

            "measurements": [
                sample.to_dict()
                for sample in self.measurements
            ]
        }


# ==================================================
# Проверка параметров эксперимента
# ==================================================

def validate_experiment_parameters(parameters):
    """Проверка всех параметров исследования."""

    if not isinstance(
        parameters,
        ExperimentParameters
    ):

        raise ExperimentError(
            "Некорректные параметры эксперимента."
        )

    if not isinstance(
        parameters.file_counts,
        (tuple, list)
    ):

        raise ExperimentError(
            "Количество файлов должно быть "
            "представлено последовательностью."
        )

    if not parameters.file_counts:

        raise ExperimentError(
            "Выберите хотя бы один "
            "размер экспериментального набора."
        )

    if any(
        type(count) is not int
        for count in parameters.file_counts
    ):

        raise ExperimentError(
            "Количество файлов должно быть "
            "целым числом."
        )

    if len(set(parameters.file_counts)) != len(
        parameters.file_counts
    ):

        raise ExperimentError(
            "Размеры экспериментальных "
            "наборов не должны повторяться."
        )

    config = current_app.config

    min_repetitions = config.get(
        "BENCHMARK_MIN_REPETITIONS",
        5
    )

    max_repetitions = config.get(
        "BENCHMARK_MAX_REPETITIONS",
        30
    )

    if (
        type(parameters.repetitions) is not int
        or not min_repetitions
        <= parameters.repetitions
        <= max_repetitions
    ):

        raise ExperimentError(
            f"Количество повторений должно быть "
            f"от {min_repetitions} "
            f"до {max_repetitions}."
        )

    if not isinstance(
        parameters.operations,
        (tuple, list)
    ):

        raise ExperimentError(
            "Некорректный список операций."
        )

    if not parameters.operations:

        raise ExperimentError(
            "Выберите хотя бы одну "
            "файловую операцию."
        )

    try:

        operations = tuple(
            OperationType(operation)
            for operation in parameters.operations
        )

    except (ValueError, TypeError) as error:

        raise ExperimentError(
            "Обнаружена неизвестная "
            "файловая операция."
        ) from error

    if len(set(operations)) != len(operations):

        raise ExperimentError(
            "Исследуемые операции "
            "не должны повторяться."
        )

    for file_count in parameters.file_counts:

        validate_generation_parameters(
            file_count=file_count,
            file_size_bytes=(
                parameters.file_size_bytes
            ),
            seed=parameters.seed
        )

    normalized_parameters = ExperimentParameters(
        file_counts=tuple(
            sorted(parameters.file_counts)
        ),

        file_size_bytes=(
            parameters.file_size_bytes
        ),

        repetitions=parameters.repetitions,

        operations=operations,

        seed=parameters.seed
    )

    max_measurements = config.get(
        "BENCHMARK_MAX_MEASUREMENTS",
        10000
    )

    if (
        normalized_parameters.total_measurements
        > max_measurements
    ):

        raise ExperimentError(
            "Количество измерений превышает "
            "допустимое ограничение."
        )

    return normalized_parameters


# ==================================================
# Информация об экспериментальной среде
# ==================================================

def collect_environment_information():
    """Получение сведений об условиях исследования."""

    benchmark_directory = Path(
        current_app.config["BENCHMARK_DIR"]
    )

    return {
        "operating_system": platform.system(),

        "operating_system_release": (
            platform.release()
        ),

        "operating_system_version": (
            platform.version()
        ),

        "architecture": platform.machine(),

        "processor": (
            platform.processor()
            or "Не определён"
        ),

        "python_version": (
            platform.python_version()
        ),

        "storage_drive": (
            benchmark_directory.resolve().drive
        ),

        "timer": "perf_counter_ns",

        "measurement_unit": "nanoseconds",

        "dataset_structure": "flat_directory",

        "search_algorithm": (
            "sequential_directory_scan"
        ),

        "cache_policy": (
            "uncontrolled_os_cache"
        ),

        "write_policy": (
            "buffered_io_without_fsync"
        ),

        "operation_order": (
            "seeded_random_order"
        ),

        "dataset_order": (
            "seeded_random_order"
        ),

        "target_selection": (
            "seeded_random_selection"
        ),

        "restoration_included_in_measurement": (
            False
        )
    }


# ==================================================
# Управление прогрессом и отменой
# ==================================================

def notify_progress(
    callback,
    stage,
    completed_measurements,
    total_measurements,
    file_count=None,
    operation=None,
    repetition=None,
    generated_files=None
):
    """Передача информации о ходе эксперимента."""

    if callback is None:
        return

    progress = ExperimentProgress(
        stage=stage,

        completed_measurements=(
            completed_measurements
        ),

        total_measurements=(
            total_measurements
        ),

        file_count=file_count,

        operation=operation,

        repetition=repetition,

        generated_files=generated_files
    )

    callback(progress)


def check_cancellation(cancel_callback):
    """Проверка запроса на отмену эксперимента."""

    if cancel_callback is None:
        return

    if cancel_callback():

        raise ExperimentCancelledError(
            "Эксперимент отменён пользователем."
        )


# ==================================================
# Проверка состояния экспериментального набора
# ==================================================

def validate_dataset_state(
    directory,
    file_count,
    file_size_bytes
):
    """Проверка состава и размеров тестовых файлов."""

    expected_names = {
        build_filename(file_number)
        for file_number in range(
            1,
            file_count + 1
        )
    }

    actual_names = set()

    try:

        for path in directory.iterdir():

            file_stat = path.lstat()

            if not stat.S_ISREG(
                file_stat.st_mode
            ):

                raise ExperimentError(
                    "В экспериментальном наборе "
                    "обнаружен посторонний объект."
                )

            if file_stat.st_nlink != 1:

                raise ExperimentError(
                    "В экспериментальном наборе "
                    "обнаружена жёсткая ссылка."
                )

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

            if attributes & reparse_flag:

                raise ExperimentError(
                    "Обнаружена запрещённая "
                    "точка повторной обработки."
                )

            if file_stat.st_size != file_size_bytes:

                raise ExperimentError(
                    "Размер экспериментального "
                    "файла был изменён."
                )

            actual_names.add(
                path.name
            )

    except OSError as error:

        raise ExperimentError(
            "Не удалось проверить состояние "
            "экспериментального набора."
        ) from error

    if actual_names != expected_names:

        raise ExperimentError(
            "Состав экспериментального набора "
            "не соответствует заданным параметрам."
        )


# ==================================================
# Подготовка измерения
# ==================================================

def prepare_operation_content(
    operation,
    parameters,
    file_count,
    file_number
):
    """Подготовка содержимого вне измеряемого времени."""

    if operation == OperationType.CREATE:

        return generate_file_content(
            file_size_bytes=(
                parameters.file_size_bytes
            ),

            seed=parameters.seed,

            file_number=file_count + 1
        )

    if operation == OperationType.WRITE:

        alternative_seed = (
            parameters.seed + 1
        ) % (
            MAX_RANDOM_SEED + 1
        )

        return generate_file_content(
            file_size_bytes=(
                parameters.file_size_bytes
            ),

            seed=alternative_seed,

            file_number=file_number
        )

    return None


# ==================================================
# Восстановление исходного набора
# ==================================================

def restore_dataset_after_operation(
    operation,
    directory,
    file_count,
    file_number,
    parameters
):
    """
    Восстановление экспериментального набора.

    Время восстановления не включается
    в продолжительность измеряемой операции.
    """

    try:

        if operation == OperationType.CREATE:

            created_file = get_operation_file(
                directory=directory,

                file_count=file_count,

                file_number=file_count + 1
            )

            created_file.unlink()

        elif operation == OperationType.WRITE:

            original_content = (
                generate_file_content(
                    file_size_bytes=(
                        parameters.file_size_bytes
                    ),

                    seed=parameters.seed,

                    file_number=file_number
                )
            )

            file_path = get_operation_file(
                directory=directory,

                file_count=file_count,

                file_number=file_number
            )

            with file_path.open("r+b") as file:

                written_bytes = file.write(
                    original_content
                )

            if written_bytes != len(
                original_content
            ):

                raise ExperimentError(
                    "Не удалось полностью "
                    "восстановить содержимое файла."
                )

        elif operation == OperationType.DELETE:

            original_content = (
                generate_file_content(
                    file_size_bytes=(
                        parameters.file_size_bytes
                    ),

                    seed=parameters.seed,

                    file_number=file_number
                )
            )

            create_test_file(
                directory=directory,

                file_number=file_number,

                content=original_content
            )

    except OSError as error:

        raise ExperimentError(
            "Не удалось восстановить "
            "экспериментальный набор."
        ) from error


# ==================================================
# Выполнение отдельного измерения
# ==================================================

def execute_measurement(
    operation,
    directory,
    file_count,
    parameters,
    repetition,
    sequence_number,
    random_generator
):
    """Проведение одного экспериментального измерения."""

    if operation == OperationType.CREATE:

        file_number = file_count + 1

    elif operation == OperationType.LIST:

        file_number = None

    else:

        file_number = random_generator.randint(
            1,
            file_count
        )

    content = prepare_operation_content(
        operation=operation,

        parameters=parameters,

        file_count=file_count,

        file_number=file_number
    )

    measurement = measure_operation(
        operation=operation,

        directory=directory,

        file_count=file_count,

        file_number=file_number,

        content=content
    )

    restore_dataset_after_operation(
        operation=operation,

        directory=directory,

        file_count=file_count,

        file_number=file_number,

        parameters=parameters
    )

    return ExperimentSample(
        measurement=measurement,

        repetition=repetition,

        sequence_number=sequence_number,

        target_file_number=file_number
    )


# ==================================================
# Исследование одного размера набора
# ==================================================

def measure_dataset(
    directory,
    file_count,
    parameters,
    measurements,
    random_generator,
    progress_callback=None,
    cancel_callback=None
):
    """Проведение измерений для одного размера набора."""

    validate_dataset_state(
        directory=directory,

        file_count=file_count,

        file_size_bytes=(
            parameters.file_size_bytes
        )
    )

    for repetition in range(
        1,
        parameters.repetitions + 1
    ):

        operations = list(
            parameters.operations
        )

        # Перемешивание порядка операций уменьшает
        # систематическое влияние их последовательности.

        random_generator.shuffle(
            operations
        )

        for operation in operations:

            check_cancellation(
                cancel_callback
            )

            notify_progress(
                callback=progress_callback,

                stage=ExperimentStage.MEASURING,

                completed_measurements=len(
                    measurements
                ),

                total_measurements=(
                    parameters.total_measurements
                ),

                file_count=file_count,

                operation=operation,

                repetition=repetition
            )

            sample = execute_measurement(
                operation=operation,

                directory=directory,

                file_count=file_count,

                parameters=parameters,

                repetition=repetition,

                sequence_number=(
                    len(measurements) + 1
                ),

                random_generator=(
                    random_generator
                )
            )

            measurements.append(
                sample
            )

            notify_progress(
                callback=progress_callback,

                stage=ExperimentStage.MEASURING,

                completed_measurements=len(
                    measurements
                ),

                total_measurements=(
                    parameters.total_measurements
                ),

                file_count=file_count,

                operation=operation,

                repetition=repetition
            )

        # Проверяем исходное количество файлов
        # и их размеры после каждого повторения.

        validate_dataset_state(
            directory=directory,

            file_count=file_count,

            file_size_bytes=(
                parameters.file_size_bytes
            )
        )


# ==================================================
# Основной движок проведения эксперимента
# ==================================================

def run_experiment(
    parameters,
    experiment_id=None,
    progress_callback=None,
    cancel_callback=None
):
    """
    Проведение полного файлового эксперимента.

    Функция выполняет подготовку среды,
    генерацию тестовых данных, измерения,
    восстановление и очистку наборов.

    Для работы необходим контекст Flask.
    """

    parameters = validate_experiment_parameters(
        parameters
    )

    if (
        progress_callback is not None
        and not callable(progress_callback)
    ):

        raise ExperimentError(
            "Некорректный обработчик прогресса."
        )

    if (
        cancel_callback is not None
        and not callable(cancel_callback)
    ):

        raise ExperimentError(
            "Некорректный обработчик отмены."
        )

    if experiment_id is None:

        experiment_id = uuid4().hex

    experiment_id = str(
        experiment_id
    )

    measurements = []

    environment = (
        collect_environment_information()
    )

    random_generator = random.Random(
        parameters.seed
    )

    dataset_order = list(
        parameters.file_counts
    )

    random_generator.shuffle(
        dataset_order
    )

    environment["actual_dataset_order"] = (
        dataset_order.copy()
    )

    started_at = datetime.now(
        timezone.utc
    )

    started_ns = perf_counter_ns()

    check_cancellation(
        cancel_callback
    )

    notify_progress(
        callback=progress_callback,

        stage=ExperimentStage.PREPARING,

        completed_measurements=0,

        total_measurements=(
            parameters.total_measurements
        )
    )

    with benchmark_workspace(
        experiment_id=experiment_id
    ) as workspace:

        for file_count in dataset_order:

            check_cancellation(
                cancel_callback
            )

            dataset_directory = (
                workspace.create_dataset(
                    file_count=file_count,

                    file_size_bytes=(
                        parameters.file_size_bytes
                    )
                )
            )

            def generation_progress(
                generated_files,
                total_files
            ):

                check_cancellation(
                    cancel_callback
                )

                notify_progress(
                    callback=progress_callback,

                    stage=(
                        ExperimentStage.GENERATING
                    ),

                    completed_measurements=len(
                        measurements
                    ),

                    total_measurements=(
                        parameters.total_measurements
                    ),

                    file_count=total_files,

                    generated_files=generated_files
                )

            generate_dataset(
                directory=dataset_directory,

                file_count=file_count,

                file_size_bytes=(
                    parameters.file_size_bytes
                ),

                seed=parameters.seed,

                progress_callback=(
                    generation_progress
                )
            )

            measure_dataset(
                directory=dataset_directory,

                file_count=file_count,

                parameters=parameters,

                measurements=measurements,

                random_generator=(
                    random_generator
                ),

                progress_callback=(
                    progress_callback
                ),

                cancel_callback=(
                    cancel_callback
                )
            )

            notify_progress(
                callback=progress_callback,

                stage=ExperimentStage.CLEANING,

                completed_measurements=len(
                    measurements
                ),

                total_measurements=(
                    parameters.total_measurements
                ),

                file_count=file_count
            )

            workspace.remove_dataset(
                file_count
            )

        check_cancellation(
            cancel_callback
        )

        if len(measurements) != (
            parameters.total_measurements
        ):

            raise ExperimentError(
                "Получено неполное количество "
                "экспериментальных измерений."
            )

    finished_ns = perf_counter_ns()

    finished_at = datetime.now(
        timezone.utc
    )

    return ExperimentResult(
        experiment_id=experiment_id,

        parameters=parameters,

        started_at=started_at,

        finished_at=finished_at,

        duration_ns=(
            finished_ns - started_ns
        ),

        environment=environment,

        measurements=tuple(
            measurements
        )
    )
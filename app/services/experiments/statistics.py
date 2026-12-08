
"""Статистическая обработка файловых экспериментов."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import (
    mean,
    median,
    stdev
)

from app.services.experiments.constants import (
    OperationType,
    OPERATION_LABELS,
    NANOSECONDS_PER_MILLISECOND,
    NANOSECONDS_PER_SECOND,
    MIB
)

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.runner import (
    ExperimentResult,
    ExperimentSample
)


# ==================================================
# Исключения статистического модуля
# ==================================================

class StatisticsError(BenchmarkError):
    """Ошибка статистической обработки."""


# ==================================================
# Статистика отдельной группы измерений
# ==================================================

@dataclass(frozen=True)
class OperationStatistics:
    """Статистика операции для одного размера набора."""

    operation: OperationType

    file_count: int

    sample_count: int

    operations_count: int

    total_time_ms: float

    mean_time_ms: float

    median_time_ms: float

    min_time_ms: float

    max_time_ms: float

    std_dev_ms: float | None

    coefficient_of_variation_percent: float | None

    operations_per_second: float | None

    throughput_mib_per_second: float | None

    processed_bytes: int

    mean_examined_objects: float | None

    def to_dict(self):
        """Сериализация статистических показателей."""

        return {
            "operation": self.operation.value,

            "operation_title": OPERATION_LABELS[
                self.operation
            ],

            "file_count": self.file_count,

            "sample_count": self.sample_count,

            "operations_count": (
                self.operations_count
            ),

            "total_time_ms": self.total_time_ms,

            "mean_time_ms": self.mean_time_ms,

            "median_time_ms": self.median_time_ms,

            "min_time_ms": self.min_time_ms,

            "max_time_ms": self.max_time_ms,

            "std_dev_ms": self.std_dev_ms,

            "coefficient_of_variation_percent": (
                self.coefficient_of_variation_percent
            ),

            "operations_per_second": (
                self.operations_per_second
            ),

            "throughput_mib_per_second": (
                self.throughput_mib_per_second
            ),

            "processed_bytes": (
                self.processed_bytes
            ),

            "mean_examined_objects": (
                self.mean_examined_objects
            )
        }


# ==================================================
# Результат сравнительного анализа
# ==================================================

@dataclass(frozen=True)
class OperationComparison:
    """Сравнение операции с базовым набором."""

    operation: OperationType

    baseline_file_count: int

    file_count: int

    baseline_mean_time_ms: float

    mean_time_ms: float

    time_difference_ms: float

    time_change_percent: float | None

    slowdown_factor: float | None

    file_count_factor: float

    def to_dict(self):
        """Сериализация сравнительных показателей."""

        return {
            "operation": self.operation.value,

            "operation_title": OPERATION_LABELS[
                self.operation
            ],

            "baseline_file_count": (
                self.baseline_file_count
            ),

            "file_count": self.file_count,

            "baseline_mean_time_ms": (
                self.baseline_mean_time_ms
            ),

            "mean_time_ms": self.mean_time_ms,

            "time_difference_ms": (
                self.time_difference_ms
            ),

            "time_change_percent": (
                self.time_change_percent
            ),

            "slowdown_factor": (
                self.slowdown_factor
            ),

            "file_count_factor": (
                self.file_count_factor
            )
        }


# ==================================================
# Итоговый статистический отчёт
# ==================================================

@dataclass(frozen=True)
class ExperimentStatistics:
    """Результаты обработки всего эксперимента."""

    experiment_id: str

    measurements_count: int

    baseline_file_count: int

    operation_statistics: tuple[
        OperationStatistics, ...
    ]

    comparisons: tuple[
        OperationComparison, ...
    ]

    summary: dict

    def to_dict(self):
        """Сериализация статистического отчёта."""

        return {
            "experiment_id": self.experiment_id,

            "measurements_count": (
                self.measurements_count
            ),

            "baseline_file_count": (
                self.baseline_file_count
            ),

            "operation_statistics": [
                item.to_dict()
                for item in self.operation_statistics
            ],

            "comparisons": [
                item.to_dict()
                for item in self.comparisons
            ],

            "summary": dict(self.summary)
        }


# ==================================================
# Вспомогательные математические функции
# ==================================================

def safe_divide(numerator, denominator):
    """Деление с обработкой нулевого знаменателя."""

    if denominator == 0:
        return None

    return numerator / denominator


def calculate_percent_change(
    baseline,
    current
):
    """Расчёт процентного изменения значения."""

    if baseline == 0:
        return None

    return (
        (current - baseline)
        / baseline
        * 100
    )


def calculate_slowdown_factor(
    baseline,
    current
):
    """Расчёт коэффициента замедления."""

    return safe_divide(
        current,
        baseline
    )


# ==================================================
# Проверка результатов измерений
# ==================================================

def validate_sample(sample):
    """Проверка отдельного измерения."""

    if not isinstance(
        sample,
        ExperimentSample
    ):

        raise StatisticsError(
            "Некорректный результат измерения."
        )

    measurement = sample.measurement

    if not isinstance(
        measurement.operation,
        OperationType
    ):

        raise StatisticsError(
            "Неизвестный тип файловой операции."
        )

    integer_fields = (
        measurement.file_count,
        measurement.duration_ns,
        measurement.operations_count,
        measurement.processed_bytes,
        measurement.examined_objects,
        sample.repetition,
        sample.sequence_number
    )

    if any(
        type(value) is not int
        for value in integer_fields
    ):

        raise StatisticsError(
            "Обнаружены некорректные "
            "числовые показатели измерения."
        )

    if (
        measurement.file_count <= 0
        or measurement.duration_ns < 0
        or measurement.operations_count != 1
        or measurement.processed_bytes < 0
        or measurement.examined_objects < 0
        or sample.repetition <= 0
        or sample.sequence_number <= 0
    ):

        raise StatisticsError(
            "Обнаружены недопустимые "
            "значения измерения."
        )

    return sample


# ==================================================
# Проверка полноты эксперимента
# ==================================================

def validate_experiment_result(result):
    """Проверка полноты экспериментальных данных."""

    if not isinstance(
        result,
        ExperimentResult
    ):

        raise StatisticsError(
            "Некорректный результат эксперимента."
        )

    if not result.measurements:

        raise StatisticsError(
            "Эксперимент не содержит измерений."
        )

    parameters = result.parameters

    if len(result.measurements) != (
        parameters.total_measurements
    ):

        raise StatisticsError(
            "Количество измерений не соответствует "
            "параметрам эксперимента."
        )

    expected_keys = {
        (
            file_count,
            operation,
            repetition
        )

        for file_count in parameters.file_counts

        for operation in parameters.operations

        for repetition in range(
            1,
            parameters.repetitions + 1
        )
    }

    actual_keys = set()

    sequence_numbers = set()

    for sample in result.measurements:

        validate_sample(sample)

        measurement = sample.measurement

        key = (
            measurement.file_count,
            measurement.operation,
            sample.repetition
        )

        if key in actual_keys:

            raise StatisticsError(
                "Обнаружено повторяющееся "
                "экспериментальное измерение."
            )

        if sample.sequence_number in sequence_numbers:

            raise StatisticsError(
                "Обнаружен повторяющийся "
                "порядковый номер измерения."
            )

        actual_keys.add(key)

        sequence_numbers.add(
            sample.sequence_number
        )

    if actual_keys != expected_keys:

        raise StatisticsError(
            "Экспериментальные данные "
            "не соответствуют заданным параметрам."
        )

    expected_sequence_numbers = set(
        range(
            1,
            parameters.total_measurements + 1
        )
    )

    if sequence_numbers != expected_sequence_numbers:

        raise StatisticsError(
            "Нарушена последовательность "
            "экспериментальных измерений."
        )

    return result


# ==================================================
# Группировка экспериментальных измерений
# ==================================================

def group_measurements(measurements):
    """
    Группировка по типу операции
    и количеству файлов.
    """

    groups = defaultdict(list)

    for sample in measurements:

        validate_sample(sample)

        measurement = sample.measurement

        key = (
            measurement.operation,
            measurement.file_count
        )

        groups[key].append(sample)

    return dict(groups)


# ==================================================
# Расчёт статистики одной группы
# ==================================================

def calculate_operation_statistics(
    operation,
    file_count,
    samples
):
    """Расчёт статистических показателей группы."""

    if not samples:

        raise StatisticsError(
            "Невозможно обработать "
            "пустую группу измерений."
        )

    try:

        operation = OperationType(operation)

    except (ValueError, TypeError) as error:

        raise StatisticsError(
            "Неизвестный тип файловой операции."
        ) from error

    for sample in samples:

        validate_sample(sample)

        measurement = sample.measurement

        if (
            measurement.operation != operation
            or measurement.file_count != file_count
        ):

            raise StatisticsError(
                "Группа содержит несопоставимые "
                "экспериментальные измерения."
            )

    measurements = [
        sample.measurement
        for sample in samples
    ]

    durations_ns = [
        item.duration_ns
        for item in measurements
    ]

    sample_count = len(durations_ns)

    total_duration_ns = sum(durations_ns)

    mean_duration_ns = mean(durations_ns)

    median_duration_ns = median(durations_ns)

    min_duration_ns = min(durations_ns)

    max_duration_ns = max(durations_ns)

    # Выборочное стандартное отклонение.
    # Для одного измерения показатель не определён.

    std_dev_ns = (
        stdev(durations_ns)
        if sample_count > 1
        else None
    )

    coefficient_of_variation = None

    if (
        mean_duration_ns > 0
        and std_dev_ns is not None
    ):

        coefficient_of_variation = (
            std_dev_ns
            / mean_duration_ns
            * 100
        )

    operations_count = sum(
        item.operations_count
        for item in measurements
    )

    processed_bytes = sum(
        item.processed_bytes
        for item in measurements
    )

    total_duration_seconds = (
        total_duration_ns
        / NANOSECONDS_PER_SECOND
    )

    operations_per_second = safe_divide(
        operations_count,
        total_duration_seconds
    )

    throughput = None

    if processed_bytes > 0:

        throughput = safe_divide(
            processed_bytes / MIB,
            total_duration_seconds
        )

    mean_examined_objects = None

    if operation in (
        OperationType.SEARCH,
        OperationType.LIST
    ):

        mean_examined_objects = mean(
            item.examined_objects
            for item in measurements
        )

    return OperationStatistics(
        operation=operation,

        file_count=file_count,

        sample_count=sample_count,

        operations_count=operations_count,

        total_time_ms=(
            total_duration_ns
            / NANOSECONDS_PER_MILLISECOND
        ),

        mean_time_ms=(
            mean_duration_ns
            / NANOSECONDS_PER_MILLISECOND
        ),

        median_time_ms=(
            median_duration_ns
            / NANOSECONDS_PER_MILLISECOND
        ),

        min_time_ms=(
            min_duration_ns
            / NANOSECONDS_PER_MILLISECOND
        ),

        max_time_ms=(
            max_duration_ns
            / NANOSECONDS_PER_MILLISECOND
        ),

        std_dev_ms=(
            std_dev_ns
            / NANOSECONDS_PER_MILLISECOND

            if std_dev_ns is not None
            else None
        ),

        coefficient_of_variation_percent=(
            coefficient_of_variation
        ),

        operations_per_second=(
            operations_per_second
        ),

        throughput_mib_per_second=(
            throughput
        ),

        processed_bytes=processed_bytes,

        mean_examined_objects=(
            mean_examined_objects
        )
    )


# ==================================================
# Расчёт статистики всех групп
# ==================================================

def calculate_all_statistics(measurements):
    """Обработка всех групп измерений."""

    groups = group_measurements(
        measurements
    )

    operation_order = {
        operation: index

        for index, operation
        in enumerate(OperationType)
    }

    results = []

    for (
        operation,
        file_count
    ), samples in groups.items():

        statistics = (
            calculate_operation_statistics(
                operation=operation,

                file_count=file_count,

                samples=samples
            )
        )

        results.append(statistics)

    results.sort(
        key=lambda item: (
            operation_order[item.operation],
            item.file_count
        )
    )

    return tuple(results)


# ==================================================
# Сравнение двух групп
# ==================================================

def compare_operation_statistics(
    baseline,
    current
):
    """Сравнение с базовым размером набора."""

    if baseline.operation != current.operation:

        raise StatisticsError(
            "Нельзя сравнивать "
            "разные файловые операции."
        )

    if (
        baseline.file_count <= 0
        or current.file_count < baseline.file_count
    ):

        raise StatisticsError(
            "Некорректный базовый размер набора."
        )

    baseline_time = baseline.mean_time_ms

    current_time = current.mean_time_ms

    return OperationComparison(
        operation=current.operation,

        baseline_file_count=(
            baseline.file_count
        ),

        file_count=current.file_count,

        baseline_mean_time_ms=baseline_time,

        mean_time_ms=current_time,

        time_difference_ms=(
            current_time - baseline_time
        ),

        time_change_percent=(
            calculate_percent_change(
                baseline_time,
                current_time
            )
        ),

        slowdown_factor=(
            calculate_slowdown_factor(
                baseline_time,
                current_time
            )
        ),

        file_count_factor=(
            current.file_count
            / baseline.file_count
        )
    )


# ==================================================
# Сравнительный анализ всех операций
# ==================================================

def build_comparisons(operation_statistics):
    """Сравнение наборов по каждой операции."""

    groups = defaultdict(list)

    for item in operation_statistics:

        groups[item.operation].append(item)

    comparisons = []

    for operation in OperationType:

        items = groups.get(operation)

        if not items:
            continue

        items.sort(
            key=lambda item: item.file_count
        )

        # Минимальное количество файлов
        # используется как базовый набор.

        baseline = items[0]

        for current in items:

            comparison = (
                compare_operation_statistics(
                    baseline=baseline,

                    current=current
                )
            )

            comparisons.append(comparison)

    return tuple(comparisons)


# ==================================================
# Формирование итоговых показателей
# ==================================================

def build_statistics_summary(
    operation_statistics,
    comparisons
):
    """Формирование сводки исследования."""

    if not operation_statistics:

        raise StatisticsError(
            "Отсутствуют статистические данные."
        )

    file_counts = sorted({
        item.file_count
        for item in operation_statistics
    })

    operations = {
        item.operation
        for item in operation_statistics
    }

    min_file_count = file_counts[0]

    max_file_count = file_counts[-1]

    # Сравниваем крайние размеры наборов.
    # Базовый набор исключается из анализа изменений.

    final_comparisons = [
        item

        for item in comparisons

        if (
            item.file_count == max_file_count

            and item.file_count
            > item.baseline_file_count

            and item.slowdown_factor is not None
        )
    ]

    slowed_operations = [
        item

        for item in final_comparisons

        if item.slowdown_factor > 1
    ]

    accelerated_operations = [
        item

        for item in final_comparisons

        if item.slowdown_factor < 1
    ]

    unchanged_operations = [
        item

        for item in final_comparisons

        if item.slowdown_factor == 1
    ]

    most_affected = (
        max(
            slowed_operations,

            key=lambda item: (
                item.slowdown_factor
            )
        )

        if slowed_operations
        else None
    )

    least_affected = (
        min(
            final_comparisons,

            key=lambda item: abs(
                item.slowdown_factor - 1
            )
        )

        if final_comparisons
        else None
    )

    variation_values = [
        item.coefficient_of_variation_percent

        for item in operation_statistics

        if (
            item.coefficient_of_variation_percent
            is not None
        )
    ]

    return {
        "dataset_count": len(file_counts),

        "file_counts": file_counts,

        "operation_types_count": len(operations),

        "statistics_groups_count": len(
            operation_statistics
        ),

        "measurements_count": sum(
            item.sample_count
            for item in operation_statistics
        ),

        "min_file_count": min_file_count,

        "max_file_count": max_file_count,

        "file_count_factor": (
            max_file_count
            / min_file_count
        ),

        "total_measured_time_ms": sum(
            item.total_time_ms
            for item in operation_statistics
        ),

        "comparable_operations_count": len(
            final_comparisons
        ),

        "slowed_operations_count": len(
            slowed_operations
        ),

        "accelerated_operations_count": len(
            accelerated_operations
        ),

        "unchanged_operations_count": len(
            unchanged_operations
        ),

        "most_affected_operation": (
            most_affected.to_dict()

            if most_affected is not None
            else None
        ),

        "least_affected_operation": (
            least_affected.to_dict()

            if least_affected is not None
            else None
        ),

        "mean_coefficient_of_variation_percent": (
            mean(variation_values)

            if variation_values
            else None
        ),

        "max_coefficient_of_variation_percent": (
            max(variation_values)

            if variation_values
            else None
        ),

        "comparison_available": bool(
            final_comparisons
        )
    }


# ==================================================
# Основная функция статистической обработки
# ==================================================

def process_experiment_statistics(result):
    """
    Полная статистическая обработка
    результатов файлового эксперимента.
    """

    validate_experiment_result(result)

    operation_statistics = (
        calculate_all_statistics(
            result.measurements
        )
    )

    comparisons = build_comparisons(
        operation_statistics
    )

    summary = build_statistics_summary(
        operation_statistics=operation_statistics,

        comparisons=comparisons
    )

    return ExperimentStatistics(
        experiment_id=result.experiment_id,

        measurements_count=len(
            result.measurements
        ),

        baseline_file_count=min(
            result.parameters.file_counts
        ),

        operation_statistics=(
            operation_statistics
        ),

        comparisons=comparisons,

        summary=summary
    )

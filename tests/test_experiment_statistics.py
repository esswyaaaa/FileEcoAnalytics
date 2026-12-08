
"""Тесты статистических расчётов FileEco Analytics."""

import math

from dataclasses import replace
from datetime import datetime, timezone, timedelta
from uuid import uuid4

import pytest

from app.services.experiments.constants import (
    OperationType,
    ExperimentStatus,
    DEFAULT_OPERATIONS,
    MIB
)

from app.services.experiments.operations import (
    OperationMeasurement
)

from app.services.experiments.runner import (
    ExperimentParameters,
    ExperimentSample,
    ExperimentResult
)

from app.services.experiments.statistics import (
    StatisticsError,
    OperationStatistics,
    OperationComparison,
    ExperimentStatistics,
    safe_divide,
    calculate_percent_change,
    calculate_slowdown_factor,
    process_experiment_statistics
)


# ==================================================
# Вспомогательные функции
# ==================================================

def build_test_result(
    small_durations=(2, 4, 6),
    large_durations=(4, 8, 12),
    operation=OperationType.READ
):
    """Формирует результат с известными измерениями."""

    parameters = ExperimentParameters(
        file_counts=(10, 20),
        file_size_bytes=1024,
        repetitions=3,
        operations=(operation,),
        seed=2026
    )

    measurements = []

    sequence_number = 1

    for file_count, durations in (
        (10, small_durations),
        (20, large_durations)
    ):

        for repetition, duration in enumerate(
            durations,
            start=1
        ):

            processed_bytes = 0

            examined_objects = 0

            if operation in (
                OperationType.CREATE,
                OperationType.READ,
                OperationType.WRITE
            ):

                processed_bytes = 1024

            if operation == OperationType.LIST:

                examined_objects = file_count

            elif operation == OperationType.SEARCH:

                examined_objects = repetition

            if operation == OperationType.CREATE:

                target_file_number = file_count + 1

            elif operation == OperationType.LIST:

                target_file_number = None

            else:

                target_file_number = 1

            measurement = OperationMeasurement(

                operation=operation,

                file_count=file_count,

                duration_ns=int(
                    duration * 1_000_000
                ),

                operations_count=1,

                processed_bytes=processed_bytes,

                examined_objects=examined_objects

            )

            sample = ExperimentSample(

                measurement=measurement,

                repetition=repetition,

                sequence_number=sequence_number,

                target_file_number=target_file_number

            )

            measurements.append(sample)

            sequence_number += 1

    started_at = datetime.now(timezone.utc)

    finished_at = (
        started_at + timedelta(seconds=1)
    )

    return ExperimentResult(

        experiment_id=uuid4().hex,

        parameters=parameters,

        started_at=started_at,

        finished_at=finished_at,

        duration_ns=1_000_000_000,

        environment={},

        measurements=tuple(measurements),

        status=ExperimentStatus.COMPLETED

    )


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def synthetic_result():
    """Контрольный результат с известными значениями."""

    return build_test_result()


@pytest.fixture
def synthetic_statistics(synthetic_result):
    """Статистика контрольного эксперимента."""

    return process_experiment_statistics(
        synthetic_result
    )


@pytest.fixture
def baseline_statistics(synthetic_statistics):
    """Статистика для десяти файлов."""

    return next(

        item

        for item in
        synthetic_statistics.operation_statistics

        if item.file_count == 10

    )


@pytest.fixture
def larger_statistics(synthetic_statistics):
    """Статистика для двадцати файлов."""

    return next(

        item

        for item in
        synthetic_statistics.operation_statistics

        if item.file_count == 20

    )


@pytest.fixture
def synthetic_comparison(synthetic_statistics):
    """Сравнение двух экспериментальных наборов."""

    return next(

        item

        for item in synthetic_statistics.comparisons

        if item.file_count == 20

    )


# ==================================================
# Безопасное деление
# ==================================================

@pytest.mark.parametrize(
    "numerator,denominator,expected",
    [
        (10, 2, 5),
        (100, 4, 25),
        (1, 2, 0.5),
        (0, 10, 0),
        (-10, 2, -5)
    ]
)
def test_safe_divide(
    numerator,
    denominator,
    expected
):

    assert safe_divide(
        numerator,
        denominator
    ) == pytest.approx(expected)


def test_division_by_zero():

    assert safe_divide(10, 0) is None


def test_zero_divided_by_zero():

    assert safe_divide(0, 0) is None


# ==================================================
# Проверка основных статистических показателей
# ==================================================

def test_statistics_result_type(
    synthetic_statistics
):

    assert isinstance(

        synthetic_statistics,

        ExperimentStatistics

    )


def test_operation_statistics_type(
    baseline_statistics
):

    assert isinstance(

        baseline_statistics,

        OperationStatistics

    )


def test_experiment_identifier_preserved(
    synthetic_result,
    synthetic_statistics
):

    assert (

        synthetic_statistics.experiment_id

        == synthetic_result.experiment_id

    )


def test_total_measurements_count(
    synthetic_statistics
):

    assert (
        synthetic_statistics.measurements_count
        == 6
    )


def test_baseline_file_count(
    synthetic_statistics
):

    assert (
        synthetic_statistics.baseline_file_count
        == 10
    )


def test_statistics_groups_count(
    synthetic_statistics
):

    assert len(
        synthetic_statistics.operation_statistics
    ) == 2


def test_operation_type(
    baseline_statistics
):

    assert baseline_statistics.operation == (
        OperationType.READ
    )


def test_sample_count(
    baseline_statistics
):

    assert baseline_statistics.sample_count == 3


def test_operations_count(
    baseline_statistics
):

    assert baseline_statistics.operations_count == 3


def test_total_time(
    baseline_statistics,
    larger_statistics
):

    assert baseline_statistics.total_time_ms == (
        pytest.approx(12)
    )

    assert larger_statistics.total_time_ms == (
        pytest.approx(24)
    )


def test_mean_time(
    baseline_statistics,
    larger_statistics
):

    assert baseline_statistics.mean_time_ms == (
        pytest.approx(4)
    )

    assert larger_statistics.mean_time_ms == (
        pytest.approx(8)
    )


def test_median_time(
    baseline_statistics,
    larger_statistics
):

    assert baseline_statistics.median_time_ms == (
        pytest.approx(4)
    )

    assert larger_statistics.median_time_ms == (
        pytest.approx(8)
    )


def test_minimum_time(
    baseline_statistics,
    larger_statistics
):

    assert baseline_statistics.min_time_ms == 2

    assert larger_statistics.min_time_ms == 4


def test_maximum_time(
    baseline_statistics,
    larger_statistics
):

    assert baseline_statistics.max_time_ms == 6

    assert larger_statistics.max_time_ms == 12


def test_sample_standard_deviation(
    baseline_statistics,
    larger_statistics
):

    assert baseline_statistics.std_dev_ms == (
        pytest.approx(2)
    )

    assert larger_statistics.std_dev_ms == (
        pytest.approx(4)
    )


def test_coefficient_of_variation(
    baseline_statistics,
    larger_statistics
):

    assert (
        baseline_statistics
        .coefficient_of_variation_percent
    ) == pytest.approx(50)

    assert (
        larger_statistics
        .coefficient_of_variation_percent
    ) == pytest.approx(50)


def test_operations_per_second(
    baseline_statistics,
    larger_statistics
):

    assert (
        baseline_statistics.operations_per_second
        == pytest.approx(250)
    )

    assert (
        larger_statistics.operations_per_second
        == pytest.approx(125)
    )


def test_processed_bytes(
    baseline_statistics
):

    assert baseline_statistics.processed_bytes == (
        3 * 1024
    )


def test_throughput(
    baseline_statistics,
    larger_statistics
):

    expected_baseline = (
        3072 / MIB / 0.012
    )

    expected_larger = (
        3072 / MIB / 0.024
    )

    assert (
        baseline_statistics.throughput_mib_per_second
        == pytest.approx(expected_baseline)
    )

    assert (
        larger_statistics.throughput_mib_per_second
        == pytest.approx(expected_larger)
    )


def test_aggregate_rate_not_mean_of_individual_rates(
    baseline_statistics
):

    individual_rates = [
        1000 / 2,
        1000 / 4,
        1000 / 6
    ]

    incorrect_rate = (
        sum(individual_rates)
        / len(individual_rates)
    )

    assert (
        baseline_statistics.operations_per_second
        == pytest.approx(250)
    )

    assert (
        baseline_statistics.operations_per_second
        != pytest.approx(incorrect_rate)
    )


# ==================================================
# Медиана и разброс измерений
# ==================================================

def test_median_with_outlier():

    result = build_test_result(

        small_durations=(1, 2, 100),

        large_durations=(2, 4, 200)

    )

    statistics = process_experiment_statistics(
        result
    )

    baseline = next(

        item

        for item in statistics.operation_statistics

        if item.file_count == 10

    )

    assert baseline.mean_time_ms == (
        pytest.approx(103 / 3)
    )

    assert baseline.median_time_ms == 2

    assert baseline.max_time_ms == 100


def test_identical_measurements():

    result = build_test_result(

        small_durations=(5, 5, 5),

        large_durations=(10, 10, 10)

    )

    statistics = process_experiment_statistics(
        result
    )

    for item in statistics.operation_statistics:

        assert item.std_dev_ms == 0

        assert (
            item.coefficient_of_variation_percent
            == 0
        )

        assert (
            item.min_time_ms
            == item.max_time_ms
        )


def test_fractional_millisecond_measurements():

    result = build_test_result(

        small_durations=(0.125, 0.250, 0.375),

        large_durations=(0.250, 0.500, 0.750)

    )

    statistics = process_experiment_statistics(
        result
    )

    baseline = next(

        item

        for item in statistics.operation_statistics

        if item.file_count == 10

    )

    assert baseline.mean_time_ms == (
        pytest.approx(0.250)
    )

    assert baseline.std_dev_ms == (
        pytest.approx(0.125)
    )


# ==================================================
# Сравнительный анализ
# ==================================================

def test_comparison_type(
    synthetic_comparison
):

    assert isinstance(

        synthetic_comparison,

        OperationComparison

    )


def test_comparison_operation(
    synthetic_comparison
):

    assert synthetic_comparison.operation == (
        OperationType.READ
    )


def test_comparison_file_counts(
    synthetic_comparison
):

    assert (
        synthetic_comparison.baseline_file_count
        == 10
    )

    assert synthetic_comparison.file_count == 20


def test_comparison_baseline_time(
    synthetic_comparison
):

    assert (
        synthetic_comparison.baseline_mean_time_ms
        == pytest.approx(4)
    )


def test_comparison_current_time(
    synthetic_comparison
):

    assert (
        synthetic_comparison.mean_time_ms
        == pytest.approx(8)
    )


def test_comparison_time_difference(
    synthetic_comparison
):

    assert (
        synthetic_comparison.time_difference_ms
        == pytest.approx(4)
    )


def test_comparison_percent_change(
    synthetic_comparison
):

    assert (
        synthetic_comparison.time_change_percent
        == pytest.approx(100)
    )


def test_comparison_slowdown_factor(
    synthetic_comparison
):

    assert (
        synthetic_comparison.slowdown_factor
        == pytest.approx(2)
    )


def test_comparison_file_count_factor(
    synthetic_comparison
):

    assert (
        synthetic_comparison.file_count_factor
        == pytest.approx(2)
    )


def test_acceleration_detected():

    result = build_test_result(

        small_durations=(4, 8, 12),

        large_durations=(2, 4, 6)

    )

    statistics = process_experiment_statistics(
        result
    )

    comparison = next(

        item

        for item in statistics.comparisons

        if item.file_count == 20

    )

    assert comparison.time_difference_ms == -4

    assert comparison.time_change_percent == -50

    assert comparison.slowdown_factor == 0.5

    assert (
        statistics.summary[
            "accelerated_operations_count"
        ]
        == 1
    )


def test_unchanged_performance():

    result = build_test_result(

        small_durations=(2, 4, 6),

        large_durations=(2, 4, 6)

    )

    statistics = process_experiment_statistics(
        result
    )

    comparison = next(

        item

        for item in statistics.comparisons

        if item.file_count == 20

    )

    assert comparison.time_difference_ms == 0

    assert comparison.time_change_percent == 0

    assert comparison.slowdown_factor == 1

    assert (
        statistics.summary[
            "unchanged_operations_count"
        ]
        == 1
    )


# ==================================================
# Нулевые значения и деление на ноль
# ==================================================

def test_zero_duration_statistics():

    result = build_test_result(

        small_durations=(0, 0, 0),

        large_durations=(0, 0, 0)

    )

    statistics = process_experiment_statistics(
        result
    )

    for item in statistics.operation_statistics:

        assert item.mean_time_ms == 0

        assert item.median_time_ms == 0

        assert item.std_dev_ms == 0

        assert item.operations_per_second is None

        assert (
            item.throughput_mib_per_second
            is None
        )

        assert (
            item.coefficient_of_variation_percent
            is None
        )


def test_zero_baseline_comparison():

    result = build_test_result(

        small_durations=(0, 0, 0),

        large_durations=(2, 4, 6)

    )

    statistics = process_experiment_statistics(
        result
    )

    comparison = next(

        item

        for item in statistics.comparisons

        if item.file_count == 20

    )

    assert comparison.baseline_mean_time_ms == 0

    assert comparison.mean_time_ms == 4

    assert comparison.time_difference_ms == 4

    assert comparison.time_change_percent is None

    assert comparison.slowdown_factor is None


def test_zero_current_duration():

    result = build_test_result(

        small_durations=(2, 4, 6),

        large_durations=(0, 0, 0)

    )

    statistics = process_experiment_statistics(
        result
    )

    comparison = next(

        item

        for item in statistics.comparisons

        if item.file_count == 20

    )

    assert comparison.time_change_percent == -100

    assert comparison.slowdown_factor == 0


def test_zero_and_nonzero_samples():

    result = build_test_result(

        small_durations=(0, 2, 4),

        large_durations=(0, 4, 8)

    )

    statistics = process_experiment_statistics(
        result
    )

    baseline = next(

        item

        for item in statistics.operation_statistics

        if item.file_count == 10

    )

    assert baseline.mean_time_ms == 2

    assert baseline.min_time_ms == 0

    assert baseline.operations_per_second == (
        pytest.approx(500)
    )


# ==================================================
# Показатели отдельных файловых операций
# ==================================================

@pytest.mark.parametrize(
    "operation",
    [
        OperationType.CREATE,
        OperationType.READ,
        OperationType.WRITE
    ]
)
def test_data_operations_have_throughput(
    operation
):

    result = build_test_result(
        operation=operation
    )

    statistics = process_experiment_statistics(
        result
    )

    for item in statistics.operation_statistics:

        assert item.processed_bytes == 3072

        assert item.throughput_mib_per_second > 0


@pytest.mark.parametrize(
    "operation",
    [
        OperationType.SEARCH,
        OperationType.METADATA,
        OperationType.LIST,
        OperationType.DELETE
    ]
)
def test_non_data_operations_have_no_throughput(
    operation
):

    result = build_test_result(
        operation=operation
    )

    statistics = process_experiment_statistics(
        result
    )

    for item in statistics.operation_statistics:

        assert item.processed_bytes == 0

        assert item.throughput_mib_per_second is None


def test_search_mean_examined_objects():

    result = build_test_result(
        operation=OperationType.SEARCH
    )

    statistics = process_experiment_statistics(
        result
    )

    for item in statistics.operation_statistics:

        assert item.mean_examined_objects == (
            pytest.approx(2)
        )


def test_list_mean_examined_objects():

    result = build_test_result(
        operation=OperationType.LIST
    )

    statistics = process_experiment_statistics(
        result
    )

    for item in statistics.operation_statistics:

        assert item.mean_examined_objects == (
            item.file_count
        )


# ==================================================
# Сводные показатели эксперимента
# ==================================================

def test_summary_dataset_count(
    synthetic_statistics
):

    assert (
        synthetic_statistics.summary["dataset_count"]
        == 2
    )


def test_summary_file_counts(
    synthetic_statistics
):

    assert list(

        synthetic_statistics.summary["file_counts"]

    ) == [10, 20]


def test_summary_operation_types_count(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "operation_types_count"
        ]

        == 1

    )


def test_summary_statistics_groups_count(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "statistics_groups_count"
        ]

        == 2

    )


def test_summary_measurements_count(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "measurements_count"
        ]

        == 6

    )


def test_summary_file_count_boundaries(
    synthetic_statistics
):

    summary = synthetic_statistics.summary

    assert summary["min_file_count"] == 10

    assert summary["max_file_count"] == 20


def test_summary_file_count_factor(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "file_count_factor"
        ]

        == pytest.approx(2)

    )


def test_summary_total_measured_time(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "total_measured_time_ms"
        ]

        == pytest.approx(36)

    )


def test_summary_comparable_operations(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "comparable_operations_count"
        ]

        == 1

    )


def test_summary_slowed_operations(
    synthetic_statistics
):

    summary = synthetic_statistics.summary

    assert summary["slowed_operations_count"] == 1

    assert summary["accelerated_operations_count"] == 0

    assert summary["unchanged_operations_count"] == 0


def test_summary_most_affected_operation(
    synthetic_statistics
):

    affected = synthetic_statistics.summary[
        "most_affected_operation"
    ]

    assert affected is not None


def test_summary_comparison_available(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "comparison_available"
        ]

        is True

    )


def test_summary_mean_variation(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "mean_coefficient_of_variation_percent"
        ]

        == pytest.approx(50)

    )


def test_summary_maximum_variation(
    synthetic_statistics
):

    assert (

        synthetic_statistics.summary[
            "max_coefficient_of_variation_percent"
        ]

        == pytest.approx(50)

    )


# ==================================================
# Сериализация статистики
# ==================================================

def test_operation_statistics_serialization(
    baseline_statistics
):

    result = baseline_statistics.to_dict()

    assert result["operation"] == "read"

    assert result["operation_title"]

    assert result["file_count"] == 10

    assert result["sample_count"] == 3

    assert result["mean_time_ms"] == 4

    assert result["median_time_ms"] == 4

    assert result["std_dev_ms"] == 2

    assert result["operations_per_second"] == 250


def test_comparison_serialization(
    synthetic_comparison
):

    result = synthetic_comparison.to_dict()

    assert result["operation"] == "read"

    assert result["baseline_file_count"] == 10

    assert result["file_count"] == 20

    assert result["baseline_mean_time_ms"] == 4

    assert result["mean_time_ms"] == 8

    assert result["time_change_percent"] == 100

    assert result["slowdown_factor"] == 2


def test_full_statistics_serialization(
    synthetic_statistics
):

    result = synthetic_statistics.to_dict()

    assert result["experiment_id"]

    assert result["measurements_count"] == 6

    assert result["baseline_file_count"] == 10

    assert isinstance(
        result["operation_statistics"],
        list
    )

    assert isinstance(
        result["comparisons"],
        list
    )

    assert isinstance(
        result["summary"],
        dict
    )

    assert len(
        result["operation_statistics"]
    ) == 2


def test_statistics_serializable_to_json(
    synthetic_statistics
):

    import json

    content = json.dumps(

        synthetic_statistics.to_dict(),

        ensure_ascii=False,

        allow_nan=False

    )

    restored = json.loads(content)

    assert restored["measurements_count"] == 6


# ==================================================
# Проверка некорректных результатов
# ==================================================

@pytest.mark.parametrize(
    "result",
    [
        None,
        {},
        [],
        "invalid",
        123
    ]
)
def test_invalid_result_object(result):

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


def test_empty_measurements_rejected(
    synthetic_result
):

    result = replace(

        synthetic_result,

        measurements=()

    )

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


def test_incomplete_measurements_rejected(
    synthetic_result
):

    result = replace(

        synthetic_result,

        measurements=(
            synthetic_result.measurements[:-1]
        )

    )

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


def test_negative_duration_rejected(
    synthetic_result
):

    first_sample = (
        synthetic_result.measurements[0]
    )

    invalid_measurement = replace(

        first_sample.measurement,

        duration_ns=-1000

    )

    invalid_sample = replace(

        first_sample,

        measurement=invalid_measurement

    )

    result = replace(

        synthetic_result,

        measurements=(

            invalid_sample,

            *synthetic_result.measurements[1:]

        )

    )

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


def test_duplicate_measurement_rejected(
    synthetic_result
):

    measurements = list(
        synthetic_result.measurements
    )

    measurements[1] = measurements[0]

    result = replace(

        synthetic_result,

        measurements=tuple(measurements)

    )

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


def test_unexpected_file_count_rejected(
    synthetic_result
):

    first_sample = (
        synthetic_result.measurements[0]
    )

    invalid_measurement = replace(

        first_sample.measurement,

        file_count=999

    )

    invalid_sample = replace(

        first_sample,

        measurement=invalid_measurement

    )

    result = replace(

        synthetic_result,

        measurements=(

            invalid_sample,

            *synthetic_result.measurements[1:]

        )

    )

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


def test_unexpected_operation_rejected(
    synthetic_result
):

    first_sample = (
        synthetic_result.measurements[0]
    )

    invalid_measurement = replace(

        first_sample.measurement,

        operation=OperationType.DELETE

    )

    invalid_sample = replace(

        first_sample,

        measurement=invalid_measurement

    )

    result = replace(

        synthetic_result,

        measurements=(

            invalid_sample,

            *synthetic_result.measurements[1:]

        )

    )

    with pytest.raises(StatisticsError):

        process_experiment_statistics(
            result
        )


# ==================================================
# Статистика реального тестового эксперимента
# ==================================================

def test_real_experiment_statistics(
    completed_experiment_statistics
):

    assert isinstance(

        completed_experiment_statistics,

        ExperimentStatistics

    )

    assert (

        completed_experiment_statistics
        .measurements_count

        == 42

    )


def test_real_statistics_groups(
    completed_experiment_statistics
):

    assert len(

        completed_experiment_statistics
        .operation_statistics

    ) == 14


def test_real_statistics_sample_counts(
    completed_experiment_statistics
):

    for item in (

        completed_experiment_statistics
        .operation_statistics

    ):

        assert item.sample_count == 3

        assert item.operations_count == 3


def test_real_statistics_all_operations(
    completed_experiment_statistics
):

    operations = {

        item.operation

        for item in

        completed_experiment_statistics
        .operation_statistics

    }

    assert operations == set(
        DEFAULT_OPERATIONS
    )


def test_real_statistics_time_boundaries(
    completed_experiment_statistics
):

    for item in (

        completed_experiment_statistics
        .operation_statistics

    ):

        assert (

            0 <= item.min_time_ms

            <= item.mean_time_ms

            <= item.max_time_ms

        )

        assert (

            item.min_time_ms

            <= item.median_time_ms

            <= item.max_time_ms

        )

        assert item.std_dev_ms >= 0


def test_real_statistics_finite_values(
    completed_experiment_statistics
):

    for item in (

        completed_experiment_statistics
        .operation_statistics

    ):

        for value in item.to_dict().values():

            if isinstance(value, float):

                assert math.isfinite(value)


def test_real_statistics_total_measured_time(
    completed_experiment_result,
    completed_experiment_statistics
):

    expected_time = sum(

        sample.measurement.duration_ns

        for sample in

        completed_experiment_result.measurements

    ) / 1_000_000

    actual_time = (

        completed_experiment_statistics.summary[
            "total_measured_time_ms"
        ]

    )

    assert actual_time == (
        pytest.approx(expected_time)
    )


def test_real_statistics_comparisons(
    completed_experiment_statistics
):

    comparisons = [

        item

        for item in

        completed_experiment_statistics.comparisons

        if item.file_count == 20

    ]

    assert len(comparisons) == 7

    assert all(

        item.baseline_file_count == 10

        for item in comparisons

    )


def test_real_statistics_summary(
    completed_experiment_statistics
):

    summary = (
        completed_experiment_statistics.summary
    )

    assert summary["dataset_count"] == 2

    assert summary["operation_types_count"] == 7

    assert summary["measurements_count"] == 42

    assert summary["statistics_groups_count"] == 14


def test_real_statistics_comparison_categories(
    completed_experiment_statistics
):

    summary = (
        completed_experiment_statistics.summary
    )

    classified_count = (

        summary["slowed_operations_count"]

        + summary["accelerated_operations_count"]

        + summary["unchanged_operations_count"]

    )

    assert classified_count == (

        summary["comparable_operations_count"]

    )


def test_statistics_processing_is_reproducible(
    synthetic_result
):

    first = process_experiment_statistics(
        synthetic_result
    )

    second = process_experiment_statistics(
        synthetic_result
    )

    assert first.to_dict() == second.to_dict()


"""Тесты движка экспериментов FileEco Analytics."""

import random

from collections import Counter
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.experiments.constants import (
    OperationType,
    ExperimentStatus,
    ExperimentStage,
    DEFAULT_OPERATIONS,
    BENCHMARK_RUN_PREFIX,
    BENCHMARK_MARKER_FILENAME
)

from app.services.experiments.workspace import (
    BenchmarkError,
    benchmark_workspace
)

from app.services.experiments.generator import (
    generate_dataset,
    build_filename
)

from app.services.experiments.operations import (
    OperationMeasurement
)

from app.services.experiments.runner import (
    ExperimentError,
    ExperimentCancelledError,
    ExperimentParameters,
    ExperimentProgress,
    ExperimentSample,
    ExperimentResult,
    validate_experiment_parameters,
    collect_environment_information,
    validate_dataset_state,
    execute_measurement,
    run_experiment
)

from app.services.experiments import runner as runner_module


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def runner_dataset(
    app_context,
    experiment_parameters
):
    """Подготавливает набор для проверки движка."""

    with benchmark_workspace() as workspace:

        directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        generate_dataset(
            directory=directory,
            file_count=10,
            file_size_bytes=1024,
            seed=experiment_parameters.seed
        )

        yield directory


def assert_workspace_clean(app):
    """Проверяет отсутствие каталогов экспериментов."""

    root = Path(
        app.config["BENCHMARK_DIR"]
    )

    if root.exists():

        assert not list(
            root.glob(
                f"{BENCHMARK_RUN_PREFIX}*"
            )
        )


# ==================================================
# Модель параметров эксперимента
# ==================================================

def test_default_experiment_parameters():

    parameters = ExperimentParameters()

    assert parameters.file_counts == (
        100, 500, 1000, 5000, 10000
    )

    assert parameters.file_size_bytes == 4096

    assert parameters.repetitions == 5

    assert parameters.operations == DEFAULT_OPERATIONS

    assert parameters.seed == 2026


def test_default_measurements_count():

    parameters = ExperimentParameters()

    assert parameters.total_measurements == 175


def test_custom_measurements_count(
    experiment_parameters
):

    assert (
        experiment_parameters.total_measurements
        == 42
    )


def test_total_dataset_bytes(
    experiment_parameters
):

    assert (
        experiment_parameters.total_dataset_bytes
        == 30 * 1024
    )


def test_parameters_serialization(
    experiment_parameters
):

    result = experiment_parameters.to_dict()

    assert result["file_counts"] == [10, 20]

    assert result["file_size_bytes"] == 1024

    assert result["repetitions"] == 3

    assert result["seed"] == 2026

    assert result["total_measurements"] == 42

    assert result["total_dataset_bytes"] == 30720

    assert result["operations"] == [

        operation.value

        for operation in DEFAULT_OPERATIONS

    ]


def test_parameters_are_immutable(
    experiment_parameters
):

    with pytest.raises(FrozenInstanceError):

        experiment_parameters.seed = 123


# ==================================================
# Валидация параметров
# ==================================================

def test_valid_parameters(
    app_context,
    experiment_parameters
):

    result = validate_experiment_parameters(
        experiment_parameters
    )

    assert result == experiment_parameters


def test_file_counts_are_sorted(
    app_context,
    experiment_parameters
):

    parameters = replace(
        experiment_parameters,
        file_counts=(50, 10, 20)
    )

    result = validate_experiment_parameters(
        parameters
    )

    assert result.file_counts == (
        10, 20, 50
    )


def test_string_operations_normalized(
    app_context,
    experiment_parameters
):

    parameters = replace(
        experiment_parameters,
        operations=("read", "write")
    )

    result = validate_experiment_parameters(
        parameters
    )

    assert result.operations == (

        OperationType.READ,

        OperationType.WRITE

    )


@pytest.mark.parametrize(
    "file_counts",
    [
        (),
        (10, 10),
        (0, 10),
        (-1, 10),
        (9, 20),
        (10, 1001),
        (True, 20),
        (10.5, 20),
        ("10", 20),
        None,
        "10,20"
    ]
)
def test_invalid_file_counts(
    app_context,
    experiment_parameters,
    file_counts
):

    parameters = replace(
        experiment_parameters,
        file_counts=file_counts
    )

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


@pytest.mark.parametrize(
    "file_size",
    [
        -1,
        0,
        1023,
        1024 * 1024 + 1,
        True,
        1024.5,
        "1024",
        None
    ]
)
def test_invalid_file_size(
    app_context,
    experiment_parameters,
    file_size
):

    parameters = replace(
        experiment_parameters,
        file_size_bytes=file_size
    )

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


@pytest.mark.parametrize(
    "repetitions",
    [
        -1,
        0,
        1,
        2,
        21,
        True,
        False,
        3.5,
        "3",
        None
    ]
)
def test_invalid_repetitions(
    app_context,
    experiment_parameters,
    repetitions
):

    parameters = replace(
        experiment_parameters,
        repetitions=repetitions
    )

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


@pytest.mark.parametrize(
    "operations",
    [
        (),
        ("unknown",),
        ("read", "read"),
        ("read", "unknown"),
        (None,),
        (123,),
        None,
        "read"
    ]
)
def test_invalid_operations(
    app_context,
    experiment_parameters,
    operations
):

    parameters = replace(
        experiment_parameters,
        operations=operations
    )

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


@pytest.mark.parametrize(
    "seed",
    [
        -1,
        2 ** 32,
        True,
        2026.5,
        "2026",
        None
    ]
)
def test_invalid_seed(
    app_context,
    experiment_parameters,
    seed
):

    parameters = replace(
        experiment_parameters,
        seed=seed
    )

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


def test_dataset_size_limit(
    app_context,
    experiment_parameters
):

    parameters = replace(
        experiment_parameters,
        file_counts=(10, 20),
        file_size_bytes=1024 * 1024
    )

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


def test_measurements_limit(
    app_context,
    experiment_parameters
):

    app_context.config[
        "BENCHMARK_MAX_MEASUREMENTS"
    ] = 40

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            experiment_parameters
        )


def test_exact_measurements_limit(
    app_context,
    experiment_parameters
):

    app_context.config[
        "BENCHMARK_MAX_MEASUREMENTS"
    ] = 42

    result = validate_experiment_parameters(
        experiment_parameters
    )

    assert result.total_measurements == 42


@pytest.mark.parametrize(
    "parameters",
    [
        None,
        {},
        [],
        "invalid",
        123
    ]
)
def test_invalid_parameters_object(
    app_context,
    parameters
):

    with pytest.raises(BenchmarkError):

        validate_experiment_parameters(
            parameters
        )


# ==================================================
# Модель прогресса
# ==================================================

@pytest.mark.parametrize(
    "completed,total,expected",
    [
        (0, 100, 0),
        (25, 100, 25),
        (50, 100, 50),
        (75, 100, 75),
        (100, 100, 100),
        (1, 3, 33.33)
    ]
)
def test_progress_percentage(
    completed,
    total,
    expected
):

    progress = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=completed,

        total_measurements=total

    )

    assert progress.percent == (
        pytest.approx(expected)
    )


def test_progress_serialization():

    progress = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=21,

        total_measurements=42,

        file_count=20,

        operation=OperationType.READ,

        repetition=2

    )

    result = progress.to_dict()

    assert result["stage"] == "measuring"

    assert result["completed_measurements"] == 21

    assert result["total_measurements"] == 42

    assert result["percent"] == 50

    assert result["file_count"] == 20

    assert result["operation"] == "read"

    assert result["repetition"] == 2

    assert result["stage_title"]


def test_progress_without_operation():

    progress = ExperimentProgress(

        stage=ExperimentStage.PREPARING,

        completed_measurements=0,

        total_measurements=42

    )

    result = progress.to_dict()

    assert result["operation"] is None

    assert result["file_count"] is None

    assert result["repetition"] is None


# ==================================================
# Модель отдельного измерения
# ==================================================

def test_experiment_sample_serialization():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=2_000_000,

        processed_bytes=1024

    )

    sample = ExperimentSample(

        measurement=measurement,

        repetition=2,

        sequence_number=5,

        target_file_number=3

    )

    result = sample.to_dict()

    assert result["operation"] == "read"

    assert result["file_count"] == 10

    assert result["duration_ns"] == 2_000_000

    assert result["duration_ms"] == 2.0

    assert result["processed_bytes"] == 1024

    assert result["repetition"] == 2

    assert result["sequence_number"] == 5

    assert result["target_file_number"] == 3


# ==================================================
# Информация об экспериментальной среде
# ==================================================

def test_environment_information(
    app_context
):

    environment = collect_environment_information()

    required_fields = {

        "operating_system",

        "operating_system_release",

        "operating_system_version",

        "architecture",

        "processor",

        "python_version",

        "storage_drive",

        "timer",

        "measurement_unit",

        "dataset_structure",

        "search_algorithm",

        "cache_policy",

        "write_policy",

        "operation_order",

        "dataset_order",

        "target_selection",

        "restoration_included_in_measurement"

    }

    assert required_fields.issubset(
        environment.keys()
    )


def test_environment_methodology(
    app_context
):

    environment = collect_environment_information()

    assert environment["timer"] == (
        "perf_counter_ns"
    )

    assert environment["measurement_unit"] == (
        "nanoseconds"
    )

    assert environment["dataset_structure"] == (
        "flat_directory"
    )

    assert environment["search_algorithm"] == (
        "sequential_directory_scan"
    )

    assert environment["cache_policy"] == (
        "uncontrolled_os_cache"
    )

    assert environment["write_policy"] == (
        "buffered_io_without_fsync"
    )

    assert (
        environment[
            "restoration_included_in_measurement"
        ]
        is False
    )


# ==================================================
# Проверка состояния экспериментального набора
# ==================================================

def test_valid_dataset_state(
    runner_dataset
):

    validate_dataset_state(

        directory=runner_dataset,

        file_count=10,

        file_size_bytes=1024

    )


def test_missing_file_detected(
    runner_dataset
):

    target = (
        runner_dataset / build_filename(1)
    )

    target.unlink()

    with pytest.raises(BenchmarkError):

        validate_dataset_state(

            directory=runner_dataset,

            file_count=10,

            file_size_bytes=1024

        )


def test_extra_file_detected(
    runner_dataset
):

    extra = (
        runner_dataset / "unexpected.bin"
    )

    extra.write_bytes(
        b"A" * 1024
    )

    with pytest.raises(BenchmarkError):

        validate_dataset_state(

            directory=runner_dataset,

            file_count=10,

            file_size_bytes=1024

        )


def test_incorrect_file_size_detected(
    runner_dataset
):

    target = (
        runner_dataset / build_filename(1)
    )

    target.write_bytes(
        b"A" * 2048
    )

    with pytest.raises(BenchmarkError):

        validate_dataset_state(

            directory=runner_dataset,

            file_count=10,

            file_size_bytes=1024

        )


def test_incorrect_filename_detected(
    runner_dataset
):

    target = (
        runner_dataset / build_filename(1)
    )

    target.rename(
        runner_dataset / "wrong_name.bin"
    )

    with pytest.raises(BenchmarkError):

        validate_dataset_state(

            directory=runner_dataset,

            file_count=10,

            file_size_bytes=1024

        )


def test_directory_in_dataset_detected(
    runner_dataset
):

    target = (
        runner_dataset / build_filename(1)
    )

    target.unlink()

    target.mkdir()

    with pytest.raises(BenchmarkError):

        validate_dataset_state(

            directory=runner_dataset,

            file_count=10,

            file_size_bytes=1024

        )


# ==================================================
# Выполнение и восстановление операций
# ==================================================

@pytest.mark.parametrize(
    "operation",
    DEFAULT_OPERATIONS
)
def test_execute_measurement(
    runner_dataset,
    experiment_parameters,
    operation
):

    sample = execute_measurement(

        operation=operation,

        directory=runner_dataset,

        file_count=10,

        parameters=experiment_parameters,

        repetition=1,

        sequence_number=1,

        random_generator=random.Random(2026)

    )

    assert isinstance(
        sample,
        ExperimentSample
    )

    assert sample.measurement.operation == operation

    assert sample.measurement.file_count == 10

    assert sample.measurement.duration_ns >= 0

    assert sample.repetition == 1

    assert sample.sequence_number == 1


@pytest.mark.parametrize(
    "operation",
    DEFAULT_OPERATIONS
)
def test_dataset_restored_after_operation(
    runner_dataset,
    experiment_parameters,
    operation
):

    before = {

        path.name: path.read_bytes()

        for path in runner_dataset.iterdir()

    }

    execute_measurement(

        operation=operation,

        directory=runner_dataset,

        file_count=10,

        parameters=experiment_parameters,

        repetition=1,

        sequence_number=1,

        random_generator=random.Random(2026)

    )

    after = {

        path.name: path.read_bytes()

        for path in runner_dataset.iterdir()

    }

    assert before == after

    assert len(after) == 10

    validate_dataset_state(

        directory=runner_dataset,

        file_count=10,

        file_size_bytes=1024

    )


def test_created_file_removed_after_measurement(
    runner_dataset,
    experiment_parameters
):

    sample = execute_measurement(

        operation=OperationType.CREATE,

        directory=runner_dataset,

        file_count=10,

        parameters=experiment_parameters,

        repetition=1,

        sequence_number=1,

        random_generator=random.Random(2026)

    )

    extra_file = (
        runner_dataset / build_filename(11)
    )

    assert sample.target_file_number == 11

    assert not extra_file.exists()


def test_list_has_no_target_file(
    runner_dataset,
    experiment_parameters
):

    sample = execute_measurement(

        operation=OperationType.LIST,

        directory=runner_dataset,

        file_count=10,

        parameters=experiment_parameters,

        repetition=1,

        sequence_number=1,

        random_generator=random.Random(2026)

    )

    assert sample.target_file_number is None

    assert sample.measurement.examined_objects == 10


# ==================================================
# Полный цикл эксперимента
# ==================================================

def test_run_experiment_returns_result(
    completed_experiment_result
):

    assert isinstance(

        completed_experiment_result,

        ExperimentResult

    )


def test_experiment_completed(
    completed_experiment_result
):

    assert (
        completed_experiment_result.status
        == ExperimentStatus.COMPLETED
    )


def test_experiment_identifier(
    completed_experiment_result
):

    experiment_id = (
        completed_experiment_result.experiment_id
    )

    assert len(experiment_id) == 32

    assert all(

        character in "0123456789abcdef"

        for character in experiment_id

    )


def test_explicit_experiment_identifier(
    app_context,
    experiment_parameters
):

    experiment_id = uuid4().hex

    result = run_experiment(

        parameters=experiment_parameters,

        experiment_id=experiment_id

    )

    assert result.experiment_id == experiment_id


def test_experiment_measurements_count(
    completed_experiment_result
):

    assert (
        completed_experiment_result.measurements_count
        == 42
    )

    assert len(
        completed_experiment_result.measurements
    ) == 42


def test_experiment_parameters_preserved(
    completed_experiment_result,
    experiment_parameters
):

    assert (
        completed_experiment_result.parameters
        == experiment_parameters
    )


def test_all_dataset_sizes_measured(
    completed_experiment_result
):

    measured_counts = {

        sample.measurement.file_count

        for sample in
        completed_experiment_result.measurements

    }

    assert measured_counts == {10, 20}


def test_all_operations_measured(
    completed_experiment_result
):

    measured_operations = {

        sample.measurement.operation

        for sample in
        completed_experiment_result.measurements

    }

    assert measured_operations == set(
        DEFAULT_OPERATIONS
    )


def test_measurements_per_dataset(
    completed_experiment_result
):

    counts = Counter(

        sample.measurement.file_count

        for sample in
        completed_experiment_result.measurements

    )

    assert counts == {

        10: 21,

        20: 21

    }


def test_measurements_per_operation(
    completed_experiment_result
):

    counts = Counter(

        sample.measurement.operation

        for sample in
        completed_experiment_result.measurements

    )

    for operation in DEFAULT_OPERATIONS:

        assert counts[operation] == 6


def test_each_operation_repeated_three_times(
    completed_experiment_result
):

    counts = Counter(

        (
            sample.measurement.file_count,
            sample.measurement.operation
        )

        for sample in
        completed_experiment_result.measurements

    )

    assert len(counts) == 14

    assert all(

        count == 3

        for count in counts.values()

    )


def test_unique_measurement_combinations(
    completed_experiment_result
):

    combinations = {

        (
            sample.measurement.file_count,
            sample.measurement.operation,
            sample.repetition
        )

        for sample in
        completed_experiment_result.measurements

    }

    assert len(combinations) == 42


def test_measurement_sequence_numbers(
    completed_experiment_result
):

    numbers = [

        sample.sequence_number

        for sample in
        completed_experiment_result.measurements

    ]

    assert numbers == list(
        range(1, 43)
    )


def test_measurement_repetition_numbers(
    completed_experiment_result
):

    repetitions = {

        sample.repetition

        for sample in
        completed_experiment_result.measurements

    }

    assert repetitions == {1, 2, 3}


def test_measurement_target_numbers(
    completed_experiment_result
):

    for sample in (
        completed_experiment_result.measurements
    ):

        operation = sample.measurement.operation

        file_count = sample.measurement.file_count

        target = sample.target_file_number

        if operation == OperationType.LIST:

            assert target is None

        elif operation == OperationType.CREATE:

            assert target == file_count + 1

        else:

            assert 1 <= target <= file_count


def test_all_measurement_durations_valid(
    completed_experiment_result
):

    for sample in (
        completed_experiment_result.measurements
    ):

        assert isinstance(
            sample.measurement.duration_ns,
            int
        )

        assert sample.measurement.duration_ns >= 0


def test_experiment_duration(
    completed_experiment_result
):

    result = completed_experiment_result

    assert result.duration_ns > 0

    assert result.duration_seconds == (

        pytest.approx(
            result.duration_ns / 1_000_000_000
        )

    )


def test_experiment_duration_includes_measurements(
    completed_experiment_result
):

    measured_duration = sum(

        sample.measurement.duration_ns

        for sample in
        completed_experiment_result.measurements

    )

    assert (
        completed_experiment_result.duration_ns
        >= measured_duration
    )


def test_experiment_timestamps(
    completed_experiment_result
):

    result = completed_experiment_result

    assert result.started_at.tzinfo is not None

    assert result.finished_at.tzinfo is not None

    assert result.finished_at >= result.started_at


def test_result_serialization(
    completed_experiment_result
):

    result = (
        completed_experiment_result.to_dict()
    )

    assert result["status"] == "completed"

    assert result["measurements_count"] == 42

    assert len(result["measurements"]) == 42

    assert result["parameters"]["file_counts"] == [

        10, 20

    ]

    assert result["environment"]["timer"] == (
        "perf_counter_ns"
    )


# ==================================================
# Эксперименты с выбранными операциями
# ==================================================

def test_experiment_with_one_operation(
    app_context,
    experiment_parameters
):

    parameters = replace(

        experiment_parameters,

        operations=(OperationType.READ,)

    )

    result = run_experiment(
        parameters
    )

    assert result.measurements_count == 6

    assert all(

        sample.measurement.operation
        == OperationType.READ

        for sample in result.measurements

    )


def test_experiment_with_selected_operations(
    app_context,
    experiment_parameters
):

    parameters = replace(

        experiment_parameters,

        operations=(

            OperationType.SEARCH,

            OperationType.LIST

        )

    )

    result = run_experiment(
        parameters
    )

    assert result.measurements_count == 12

    assert {

        sample.measurement.operation

        for sample in result.measurements

    } == {

        OperationType.SEARCH,

        OperationType.LIST

    }


# ==================================================
# Воспроизводимость порядка измерений
# ==================================================

def measurement_sequence(result):
    """Возвращает последовательность без времени."""

    return [

        (
            sample.measurement.file_count,
            sample.measurement.operation,
            sample.repetition,
            sample.sequence_number,
            sample.target_file_number
        )

        for sample in result.measurements

    ]


def test_experiment_sequence_reproducibility(
    app_context,
    experiment_parameters
):

    first = run_experiment(
        experiment_parameters
    )

    second = run_experiment(
        experiment_parameters
    )

    assert measurement_sequence(first) == (
        measurement_sequence(second)
    )


def test_experiment_dataset_order_reproducibility(
    app_context,
    experiment_parameters
):

    first = run_experiment(
        experiment_parameters
    )

    second = run_experiment(
        experiment_parameters
    )

    assert (

        first.environment["actual_dataset_order"]

        == second.environment["actual_dataset_order"]

    )


def test_different_seed_changes_sequence(
    app_context,
    experiment_parameters
):

    first = run_experiment(
        experiment_parameters
    )

    second_parameters = replace(

        experiment_parameters,

        seed=2027

    )

    second = run_experiment(
        second_parameters
    )

    assert measurement_sequence(first) != (
        measurement_sequence(second)
    )


def test_experiment_does_not_change_global_random_state(
    app_context,
    experiment_parameters
):

    initial_state = random.getstate()

    run_experiment(
        experiment_parameters
    )

    assert random.getstate() == initial_state


# ==================================================
# Уведомления о прогрессе
# ==================================================

def test_experiment_progress_callback(
    app_context,
    experiment_parameters
):

    events = []

    result = run_experiment(

        parameters=experiment_parameters,

        progress_callback=events.append

    )

    assert events

    assert all(

        isinstance(event, ExperimentProgress)

        for event in events

    )

    assert result.measurements_count == 42


def test_initial_progress(
    app_context,
    experiment_parameters
):

    events = []

    run_experiment(

        parameters=experiment_parameters,

        progress_callback=events.append

    )

    assert events[0].stage == (
        ExperimentStage.PREPARING
    )

    assert events[0].completed_measurements == 0

    assert events[0].percent == 0


def test_final_progress(
    app_context,
    experiment_parameters
):

    events = []

    run_experiment(

        parameters=experiment_parameters,

        progress_callback=events.append

    )

    assert events[-1].completed_measurements == 42

    assert events[-1].percent == 100


def test_progress_is_monotonic(
    app_context,
    experiment_parameters
):

    events = []

    run_experiment(

        parameters=experiment_parameters,

        progress_callback=events.append

    )

    completed = [

        event.completed_measurements

        for event in events

    ]

    assert completed == sorted(completed)


def test_progress_never_exceeds_total(
    app_context,
    experiment_parameters
):

    events = []

    run_experiment(

        parameters=experiment_parameters,

        progress_callback=events.append

    )

    for event in events:

        assert (

            0 <= event.completed_measurements

            <= event.total_measurements

        )

        assert 0 <= event.percent <= 100

        assert event.total_measurements == 42


def test_required_progress_stages(
    app_context,
    experiment_parameters
):

    events = []

    run_experiment(

        parameters=experiment_parameters,

        progress_callback=events.append

    )

    stages = {

        event.stage

        for event in events

    }

    assert {

        ExperimentStage.PREPARING,

        ExperimentStage.GENERATING,

        ExperimentStage.MEASURING,

        ExperimentStage.CLEANING

    }.issubset(stages)


@pytest.mark.parametrize(
    "callback",
    [
        123,
        True,
        "callback",
        []
    ]
)
def test_invalid_progress_callback(
    app_context,
    experiment_parameters,
    callback
):

    with pytest.raises(BenchmarkError):

        run_experiment(

            parameters=experiment_parameters,

            progress_callback=callback

        )


# ==================================================
# Отмена эксперимента
# ==================================================

def test_cancel_before_measurements(
    app_context,
    experiment_parameters
):

    with pytest.raises(
        ExperimentCancelledError
    ):

        run_experiment(

            parameters=experiment_parameters,

            cancel_callback=lambda: True

        )

    assert_workspace_clean(
        app_context
    )


def test_cancel_during_generation(
    app_context,
    experiment_parameters
):

    state = {
        "cancel": False
    }

    def progress_callback(progress):

        if (

            progress.stage
            == ExperimentStage.GENERATING

            and (progress.generated_files or 0) >= 3

        ):

            state["cancel"] = True

    def cancel_callback():

        return state["cancel"]

    with pytest.raises(
        ExperimentCancelledError
    ):

        run_experiment(

            parameters=experiment_parameters,

            progress_callback=progress_callback,

            cancel_callback=cancel_callback

        )

    assert state["cancel"]

    assert_workspace_clean(
        app_context
    )


def test_cancel_during_measurements(
    app_context,
    experiment_parameters
):

    state = {
        "cancel": False
    }

    events = []

    def progress_callback(progress):

        events.append(progress)

        if progress.completed_measurements >= 5:

            state["cancel"] = True

    def cancel_callback():

        return state["cancel"]

    with pytest.raises(
        ExperimentCancelledError
    ):

        run_experiment(

            parameters=experiment_parameters,

            progress_callback=progress_callback,

            cancel_callback=cancel_callback

        )

    assert state["cancel"]

    assert max(

        event.completed_measurements

        for event in events

    ) < 42

    assert_workspace_clean(
        app_context
    )


def test_experiment_without_cancellation(
    app_context,
    experiment_parameters
):

    result = run_experiment(

        parameters=experiment_parameters,

        cancel_callback=lambda: False

    )

    assert result.status == (
        ExperimentStatus.COMPLETED
    )

    assert result.measurements_count == 42


@pytest.mark.parametrize(
    "callback",
    [
        123,
        True,
        "callback",
        []
    ]
)
def test_invalid_cancel_callback(
    app_context,
    experiment_parameters,
    callback
):

    with pytest.raises(BenchmarkError):

        run_experiment(

            parameters=experiment_parameters,

            cancel_callback=callback

        )


# ==================================================
# Ошибки и автоматическая очистка
# ==================================================

def test_cleanup_after_success(
    app_context,
    experiment_parameters
):

    result = run_experiment(
        experiment_parameters
    )

    root = Path(
        app_context.config["BENCHMARK_DIR"]
    )

    experiment_path = root / (

        BENCHMARK_RUN_PREFIX

        + result.experiment_id

    )

    assert not experiment_path.exists()

    assert root.exists()

    assert (

        root / BENCHMARK_MARKER_FILENAME

    ).exists()

    assert_workspace_clean(
        app_context
    )


def test_cleanup_after_operation_failure(
    app_context,
    experiment_parameters,
    monkeypatch
):

    def failing_operation(*args, **kwargs):

        raise ExperimentError(
            "Simulated operation failure"
        )

    monkeypatch.setattr(

        runner_module,

        "measure_operation",

        failing_operation

    )

    with pytest.raises(BenchmarkError):

        run_experiment(
            experiment_parameters
        )

    assert_workspace_clean(
        app_context
    )


def test_cleanup_after_generation_failure(
    app_context,
    experiment_parameters,
    monkeypatch
):

    def failing_generator(*args, **kwargs):

        raise ExperimentError(
            "Simulated generation failure"
        )

    monkeypatch.setattr(

        runner_module,

        "generate_dataset",

        failing_generator

    )

    with pytest.raises(BenchmarkError):

        run_experiment(
            experiment_parameters
        )

    assert_workspace_clean(
        app_context
    )


def test_cleanup_after_progress_callback_failure(
    app_context,
    experiment_parameters
):

    def failing_callback(progress):

        if progress.completed_measurements >= 3:

            raise RuntimeError(
                "Simulated callback failure"
            )

    with pytest.raises(RuntimeError):

        run_experiment(

            parameters=experiment_parameters,

            progress_callback=failing_callback

        )

    assert_workspace_clean(
        app_context
    )


def test_experiment_can_run_after_cancellation(
    app_context,
    experiment_parameters
):

    with pytest.raises(
        ExperimentCancelledError
    ):

        run_experiment(

            parameters=experiment_parameters,

            cancel_callback=lambda: True

        )

    result = run_experiment(
        experiment_parameters
    )

    assert result.status == (
        ExperimentStatus.COMPLETED
    )

    assert result.measurements_count == 42

    assert_workspace_clean(
        app_context
    )


def test_consecutive_experiments(
    app_context,
    experiment_parameters
):

    first = run_experiment(
        experiment_parameters
    )

    second = run_experiment(
        experiment_parameters
    )

    assert first.experiment_id != (
        second.experiment_id
    )

    assert first.measurements_count == 42

    assert second.measurements_count == 42

    assert_workspace_clean(
        app_context
    )


def test_experiment_preserves_external_files(
    app_context,
    experiment_parameters,
    tmp_path
):

    protected_file = (
        tmp_path / "protected_document.txt"
    )

    original_content = (
        "Important external data"
    )

    protected_file.write_text(

        original_content,

        encoding="utf-8"

    )

    run_experiment(
        experiment_parameters
    )

    assert protected_file.exists()

    assert protected_file.read_text(
        encoding="utf-8"
    ) == original_content


def test_invalid_parameters_do_not_create_workspace(
    app_context,
    experiment_parameters
):

    parameters = replace(

        experiment_parameters,

        file_counts=(0, 10)

    )

    with pytest.raises(BenchmarkError):

        run_experiment(
            parameters
        )

    assert_workspace_clean(
        app_context
    )

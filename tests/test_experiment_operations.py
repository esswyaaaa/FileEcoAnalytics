
"""Тесты измерения файловых операций FileEco Analytics."""

import os

from dataclasses import FrozenInstanceError

import pytest

from app.services.experiments.constants import (
    OperationType,
    OPERATION_LABELS,
    DEFAULT_OPERATIONS,
    MIB
)

from app.services.experiments.workspace import (
    BenchmarkError,
    benchmark_workspace
)

from app.services.experiments.generator import (
    build_filename,
    generate_dataset
)

from app.services.experiments.operations import (
    OperationError,
    OperationMeasurement,
    validate_operation_directory,
    get_operation_file,
    validate_content,
    build_measurement,
    measure_create,
    measure_read,
    measure_write,
    measure_search,
    measure_metadata,
    measure_list,
    measure_delete,
    measure_operation
)


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def operation_dataset(app_context):
    """Создаёт набор из десяти тестовых файлов."""

    with benchmark_workspace() as workspace:

        directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        dataset = generate_dataset(
            directory=directory,
            file_count=10,
            file_size_bytes=1024,
            seed=2026
        )

        yield dataset


@pytest.fixture
def operation_directory(operation_dataset):
    """Возвращает каталог экспериментального набора."""

    return operation_dataset.directory


@pytest.fixture
def operation_content():
    """Содержимое для создания и перезаписи файлов."""

    return b"A" * 1024


# ==================================================
# Проверка модели измерения
# ==================================================

def test_measurement_duration_milliseconds():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=2_500_000

    )

    assert measurement.duration_ms == 2.5


def test_measurement_duration_seconds():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=500_000_000

    )

    assert measurement.duration_seconds == 0.5


def test_measurement_operations_per_second():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=2_000_000,

        operations_count=1

    )

    assert measurement.operations_per_second == (
        pytest.approx(500.0)
    )


def test_measurement_multiple_operations():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=1_000_000_000,

        operations_count=100

    )

    assert measurement.operations_per_second == (
        pytest.approx(100.0)
    )


def test_measurement_throughput():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=500_000_000,

        processed_bytes=MIB

    )

    assert measurement.throughput_mib_per_second == (
        pytest.approx(2.0)
    )


def test_measurement_small_file_throughput():

    measurement = OperationMeasurement(

        operation=OperationType.WRITE,

        file_count=10,

        duration_ns=1_000_000,

        processed_bytes=1024

    )

    expected = (
        1024 / MIB / 0.001
    )

    assert measurement.throughput_mib_per_second == (
        pytest.approx(expected)
    )


def test_zero_duration_measurement():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=0,

        processed_bytes=1024

    )

    assert measurement.duration_ms == 0

    assert measurement.duration_seconds == 0

    assert measurement.operations_per_second is None

    assert measurement.throughput_mib_per_second is None


def test_throughput_without_processed_bytes():

    measurement = OperationMeasurement(

        operation=OperationType.METADATA,

        file_count=10,

        duration_ns=1_000_000,

        processed_bytes=0

    )

    assert measurement.throughput_mib_per_second is None


def test_measurement_default_values():

    measurement = OperationMeasurement(

        operation=OperationType.SEARCH,

        file_count=10,

        duration_ns=1000

    )

    assert measurement.operations_count == 1

    assert measurement.processed_bytes == 0

    assert measurement.examined_objects == 0


def test_measurement_is_immutable():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=1000

    )

    with pytest.raises(FrozenInstanceError):

        measurement.duration_ns = 2000


def test_measurement_serialization():

    measurement = OperationMeasurement(

        operation=OperationType.READ,

        file_count=10,

        duration_ns=2_000_000,

        operations_count=1,

        processed_bytes=1024,

        examined_objects=0

    )

    result = measurement.to_dict()

    assert result["operation"] == "read"

    assert result["operation_title"] == (
        OPERATION_LABELS[OperationType.READ]
    )

    assert result["file_count"] == 10

    assert result["duration_ns"] == 2_000_000

    assert result["duration_ms"] == 2.0

    assert result["operations_count"] == 1

    assert result["processed_bytes"] == 1024

    assert result["examined_objects"] == 0

    assert result["operations_per_second"] == (
        pytest.approx(500.0)
    )

    assert result["throughput_mib_per_second"] == (
        pytest.approx(1024 / MIB / 0.002)
    )


# ==================================================
# Формирование результата измерения
# ==================================================

def test_build_measurement():

    measurement = build_measurement(

        operation=OperationType.READ,

        file_count=10,

        started_ns=1_000_000,

        finished_ns=3_000_000,

        processed_bytes=1024

    )

    assert measurement.duration_ns == 2_000_000

    assert measurement.duration_ms == 2.0

    assert measurement.processed_bytes == 1024

    assert measurement.operations_count == 1


def test_build_measurement_zero_duration():

    measurement = build_measurement(

        operation=OperationType.SEARCH,

        file_count=10,

        started_ns=1000,

        finished_ns=1000

    )

    assert measurement.duration_ns == 0

    assert measurement.operations_per_second is None


def test_negative_measurement_duration_rejected():

    with pytest.raises(OperationError):

        build_measurement(

            operation=OperationType.READ,

            file_count=10,

            started_ns=2000,

            finished_ns=1000

        )


# ==================================================
# Проверка экспериментального каталога
# ==================================================

def test_valid_operation_directory(
    operation_directory
):

    result = validate_operation_directory(

        directory=operation_directory,

        file_count=10

    )

    assert result == operation_directory.resolve()


@pytest.mark.parametrize(
    "file_count",
    [
        -1,
        0,
        9,
        1001,
        True,
        False,
        10.5,
        "10",
        None
    ]
)
def test_invalid_operation_file_count(
    operation_directory,
    file_count
):

    with pytest.raises(OperationError):

        validate_operation_directory(

            directory=operation_directory,

            file_count=file_count

        )


def test_directory_count_mismatch(
    operation_directory
):

    with pytest.raises(OperationError):

        validate_operation_directory(

            directory=operation_directory,

            file_count=20

        )


def test_external_operation_directory_rejected(
    app_context,
    tmp_path
):

    outside_directory = tmp_path / "outside"

    outside_directory.mkdir()

    with pytest.raises(BenchmarkError):

        validate_operation_directory(

            directory=outside_directory,

            file_count=10

        )


def test_nested_operation_directory_rejected(
    operation_directory
):

    nested = (
        operation_directory / "dataset_10"
    )

    nested.mkdir()

    with pytest.raises(OperationError):

        validate_operation_directory(

            directory=nested,

            file_count=10

        )


# ==================================================
# Проверка целевых файлов
# ==================================================

def test_get_existing_operation_file(
    operation_directory
):

    file_path = get_operation_file(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert file_path.exists()

    assert file_path.name == build_filename(1)


def test_get_new_operation_file(
    operation_directory
):

    file_path = get_operation_file(

        directory=operation_directory,

        file_count=10,

        file_number=11,

        must_exist=False

    )

    assert file_path.name == build_filename(11)

    assert not file_path.exists()


@pytest.mark.parametrize(
    "file_number",
    [
        -1,
        0,
        12,
        True,
        False,
        1.5,
        "1",
        "../outside",
        None
    ]
)
def test_invalid_operation_file_number(
    operation_directory,
    file_number
):

    with pytest.raises(OperationError):

        get_operation_file(

            directory=operation_directory,

            file_count=10,

            file_number=file_number

        )


def test_missing_operation_file(
    operation_directory
):

    with pytest.raises(OperationError):

        get_operation_file(

            directory=operation_directory,

            file_count=10,

            file_number=11,

            must_exist=True

        )


def test_existing_target_for_creation_rejected(
    operation_directory
):

    with pytest.raises(OperationError):

        get_operation_file(

            directory=operation_directory,

            file_count=10,

            file_number=1,

            must_exist=False

        )


def test_directory_as_target_rejected(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    target.mkdir()

    with pytest.raises(OperationError):

        get_operation_file(

            directory=operation_directory,

            file_count=10,

            file_number=1

        )


# ==================================================
# Проверка содержимого файлов
# ==================================================

def test_valid_content(app_context):

    validate_content(
        b"A" * 1024
    )


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "text",
        123,
        [],
        bytearray(b"data"),
        b"",
        b"A" * 1023
    ]
)
def test_invalid_content(
    app_context,
    content
):

    with pytest.raises(OperationError):

        validate_content(content)


def test_maximum_content_size(
    app_context
):

    validate_content(
        b"A" * (1024 * 1024)
    )


def test_oversized_content_rejected(
    app_context
):

    with pytest.raises(OperationError):

        validate_content(
            b"A" * (1024 * 1024 + 1)
        )


# ==================================================
# Общая проверка результата операции
# ==================================================

def assert_valid_measurement(
    measurement,
    operation,
    file_count=10
):

    assert isinstance(
        measurement,
        OperationMeasurement
    )

    assert measurement.operation == operation

    assert measurement.file_count == file_count

    assert measurement.operations_count == 1

    assert isinstance(
        measurement.duration_ns,
        int
    )

    assert measurement.duration_ns >= 0

    assert measurement.duration_ms >= 0

    assert measurement.processed_bytes >= 0

    assert measurement.examined_objects >= 0

    if measurement.duration_ns > 0:

        assert measurement.operations_per_second > 0

    else:

        assert measurement.operations_per_second is None


# ==================================================
# Операция CREATE — создание
# ==================================================

def test_measure_create(
    operation_directory,
    operation_content
):

    measurement = measure_create(

        directory=operation_directory,

        file_count=10,

        content=operation_content

    )

    assert_valid_measurement(
        measurement,
        OperationType.CREATE
    )

    target = (
        operation_directory / build_filename(11)
    )

    assert target.exists()

    assert target.stat().st_size == 1024

    assert target.read_bytes() == operation_content

    assert measurement.processed_bytes == 1024

    assert len(
        list(operation_directory.iterdir())
    ) == 11


def test_create_preserves_existing_files(
    operation_directory,
    operation_content
):

    original_files = {

        path.name: path.read_bytes()

        for path in operation_directory.iterdir()

    }

    measure_create(

        directory=operation_directory,

        file_count=10,

        content=operation_content

    )

    for filename, content in original_files.items():

        assert (
            operation_directory / filename
        ).read_bytes() == content


def test_create_existing_file_rejected(
    operation_directory,
    operation_content
):

    measure_create(

        directory=operation_directory,

        file_count=10,

        content=operation_content

    )

    with pytest.raises(OperationError):

        measure_create(

            directory=operation_directory,

            file_count=10,

            content=b"B" * 1024

        )

    target = (
        operation_directory / build_filename(11)
    )

    assert target.read_bytes() == operation_content


def test_create_invalid_content(
    operation_directory
):

    with pytest.raises(OperationError):

        measure_create(

            directory=operation_directory,

            file_count=10,

            content=b""

        )

    assert len(
        list(operation_directory.iterdir())
    ) == 10


# ==================================================
# Операция READ — чтение
# ==================================================

def test_measure_read(
    operation_directory
):

    measurement = measure_read(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert_valid_measurement(
        measurement,
        OperationType.READ
    )

    assert measurement.processed_bytes == 1024


@pytest.mark.parametrize(
    "file_number",
    [1, 5, 10]
)
def test_read_different_files(
    operation_directory,
    file_number
):

    measurement = measure_read(

        directory=operation_directory,

        file_count=10,

        file_number=file_number

    )

    assert measurement.processed_bytes == 1024


def test_read_preserves_file_content(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    original_content = target.read_bytes()

    measure_read(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert target.read_bytes() == original_content


def test_read_missing_file(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    with pytest.raises(OperationError):

        measure_read(

            directory=operation_directory,

            file_count=10,

            file_number=1

        )


# ==================================================
# Операция WRITE — запись
# ==================================================

def test_measure_write(
    operation_directory,
    operation_content
):

    target = (
        operation_directory / build_filename(1)
    )

    original_content = target.read_bytes()

    measurement = measure_write(

        directory=operation_directory,

        file_count=10,

        file_number=1,

        content=operation_content

    )

    assert_valid_measurement(
        measurement,
        OperationType.WRITE
    )

    assert target.read_bytes() == operation_content

    assert target.read_bytes() != original_content

    assert target.stat().st_size == 1024

    assert measurement.processed_bytes == 1024


def test_write_preserves_file_count(
    operation_directory,
    operation_content
):

    measure_write(

        directory=operation_directory,

        file_count=10,

        file_number=5,

        content=operation_content

    )

    assert len(
        list(operation_directory.iterdir())
    ) == 10


def test_write_preserves_other_files(
    operation_directory,
    operation_content
):

    other_files = {

        path.name: path.read_bytes()

        for path in operation_directory.iterdir()

        if path.name != build_filename(1)

    }

    measure_write(

        directory=operation_directory,

        file_count=10,

        file_number=1,

        content=operation_content

    )

    for filename, content in other_files.items():

        assert (
            operation_directory / filename
        ).read_bytes() == content


def test_write_different_size_rejected(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    original_content = target.read_bytes()

    with pytest.raises(OperationError):

        measure_write(

            directory=operation_directory,

            file_count=10,

            file_number=1,

            content=b"A" * 2048

        )

    assert target.read_bytes() == original_content


def test_write_missing_file(
    operation_directory,
    operation_content
):

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    with pytest.raises(OperationError):

        measure_write(

            directory=operation_directory,

            file_count=10,

            file_number=1,

            content=operation_content

        )

    assert not target.exists()


# ==================================================
# Операция SEARCH — поиск
# ==================================================

def test_measure_search(
    operation_directory
):

    measurement = measure_search(

        directory=operation_directory,

        file_count=10,

        file_number=5

    )

    assert_valid_measurement(
        measurement,
        OperationType.SEARCH
    )

    assert measurement.processed_bytes == 0

    assert 1 <= measurement.examined_objects <= 10

    assert measurement.throughput_mib_per_second is None


@pytest.mark.parametrize(
    "file_number",
    [1, 5, 10]
)
def test_search_different_files(
    operation_directory,
    file_number
):

    measurement = measure_search(

        directory=operation_directory,

        file_count=10,

        file_number=file_number

    )

    assert 1 <= measurement.examined_objects <= 10


def test_search_examined_objects_matches_directory_order(
    operation_directory
):

    target_name = build_filename(5)

    with os.scandir(operation_directory) as entries:

        names = [
            entry.name
            for entry in entries
        ]

    expected_count = (
        names.index(target_name) + 1
    )

    measurement = measure_search(

        directory=operation_directory,

        file_count=10,

        file_number=5

    )

    assert measurement.examined_objects == (
        expected_count
    )


def test_search_missing_file(
    operation_directory
):

    target = (
        operation_directory / build_filename(5)
    )

    target.unlink()

    with pytest.raises(OperationError):

        measure_search(

            directory=operation_directory,

            file_count=10,

            file_number=5

        )


# ==================================================
# Операция METADATA — метаданные
# ==================================================

def test_measure_metadata(
    operation_directory
):

    measurement = measure_metadata(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert_valid_measurement(
        measurement,
        OperationType.METADATA
    )

    assert measurement.processed_bytes == 0

    assert measurement.throughput_mib_per_second is None


def test_metadata_preserves_file(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    original_content = target.read_bytes()

    measure_metadata(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert target.exists()

    assert target.read_bytes() == original_content


def test_metadata_missing_file(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    with pytest.raises(OperationError):

        measure_metadata(

            directory=operation_directory,

            file_count=10,

            file_number=1

        )


# ==================================================
# Операция LIST — перечисление
# ==================================================

def test_measure_list(
    operation_directory
):

    measurement = measure_list(

        directory=operation_directory,

        file_count=10

    )

    assert_valid_measurement(
        measurement,
        OperationType.LIST
    )

    assert measurement.examined_objects == 10

    assert measurement.processed_bytes == 0

    assert measurement.throughput_mib_per_second is None


def test_list_preserves_files(
    operation_directory
):

    before = sorted(
        path.name
        for path in operation_directory.iterdir()
    )

    measure_list(

        directory=operation_directory,

        file_count=10

    )

    after = sorted(
        path.name
        for path in operation_directory.iterdir()
    )

    assert before == after


def test_list_rejects_missing_objects(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    with pytest.raises(OperationError):

        measure_list(

            directory=operation_directory,

            file_count=10

        )


def test_list_rejects_extra_objects(
    operation_directory
):

    extra_file = (
        operation_directory / "extra.bin"
    )

    extra_file.write_bytes(
        b"extra data"
    )

    with pytest.raises(OperationError):

        measure_list(

            directory=operation_directory,

            file_count=10

        )


@pytest.mark.parametrize(
    "file_count",
    [10, 20, 50]
)
def test_list_different_dataset_sizes(
    app_context,
    file_count
):

    with benchmark_workspace() as workspace:

        directory = workspace.create_dataset(

            file_count=file_count,

            file_size_bytes=1024

        )

        generate_dataset(

            directory=directory,

            file_count=file_count,

            file_size_bytes=1024

        )

        measurement = measure_list(

            directory=directory,

            file_count=file_count

        )

        assert measurement.file_count == file_count

        assert measurement.examined_objects == file_count


# ==================================================
# Операция DELETE — удаление
# ==================================================

def test_measure_delete(
    operation_directory
):

    target = (
        operation_directory / build_filename(1)
    )

    assert target.exists()

    measurement = measure_delete(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert_valid_measurement(
        measurement,
        OperationType.DELETE
    )

    assert not target.exists()

    assert measurement.processed_bytes == 0

    assert len(
        list(operation_directory.iterdir())
    ) == 9


def test_delete_preserves_other_files(
    operation_directory
):

    other_files = {

        path.name: path.read_bytes()

        for path in operation_directory.iterdir()

        if path.name != build_filename(1)

    }

    measure_delete(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    for filename, content in other_files.items():

        assert (
            operation_directory / filename
        ).read_bytes() == content


def test_delete_missing_file(
    operation_directory
):

    measure_delete(

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    with pytest.raises(OperationError):

        measure_delete(

            directory=operation_directory,

            file_count=10,

            file_number=1

        )


# ==================================================
# Универсальный диспетчер операций
# ==================================================

@pytest.mark.parametrize(
    "operation",
    DEFAULT_OPERATIONS
)
def test_measure_operation_dispatcher(
    operation_directory,
    operation_content,
    operation
):

    parameters = {

        "operation": operation,

        "directory": operation_directory,

        "file_count": 10

    }

    if operation in (
        OperationType.CREATE,
        OperationType.WRITE
    ):

        parameters["content"] = operation_content

    if operation not in (
        OperationType.CREATE,
        OperationType.LIST
    ):

        parameters["file_number"] = 1

    measurement = measure_operation(
        **parameters
    )

    assert_valid_measurement(
        measurement,
        operation
    )


def test_dispatcher_accepts_string_operation(
    operation_directory
):

    measurement = measure_operation(

        operation="read",

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert measurement.operation == OperationType.READ


@pytest.mark.parametrize(
    "operation",
    [
        "unknown",
        "copy",
        "move",
        "",
        None,
        123
    ]
)
def test_invalid_operation_rejected(
    operation_directory,
    operation
):

    with pytest.raises(OperationError):

        measure_operation(

            operation=operation,

            directory=operation_directory,

            file_count=10

        )


@pytest.mark.parametrize(
    "operation",
    [
        OperationType.READ,
        OperationType.WRITE,
        OperationType.SEARCH,
        OperationType.METADATA,
        OperationType.DELETE
    ]
)
def test_dispatcher_requires_file_number(
    operation_directory,
    operation_content,
    operation
):

    with pytest.raises(OperationError):

        measure_operation(

            operation=operation,

            directory=operation_directory,

            file_count=10,

            content=operation_content

        )


@pytest.mark.parametrize(
    "operation",
    [
        OperationType.CREATE,
        OperationType.WRITE
    ]
)
def test_dispatcher_requires_content(
    operation_directory,
    operation
):

    with pytest.raises(OperationError):

        measure_operation(

            operation=operation,

            directory=operation_directory,

            file_count=10,

            file_number=1

        )


# ==================================================
# Безопасность файловых операций
# ==================================================

def test_external_file_cannot_be_deleted(
    app_context,
    tmp_path
):

    outside = tmp_path / "protected_directory"

    outside.mkdir()

    protected_file = outside / build_filename(1)

    protected_file.write_bytes(
        b"Important data"
    )

    with pytest.raises(BenchmarkError):

        measure_delete(

            directory=outside,

            file_count=10,

            file_number=1

        )

    assert protected_file.exists()

    assert protected_file.read_bytes() == (
        b"Important data"
    )


def test_external_file_cannot_be_overwritten(
    app_context,
    tmp_path
):

    outside = tmp_path / "protected_directory"

    outside.mkdir()

    protected_file = outside / build_filename(1)

    original_content = b"B" * 1024

    protected_file.write_bytes(
        original_content
    )

    with pytest.raises(BenchmarkError):

        measure_write(

            directory=outside,

            file_count=10,

            file_number=1,

            content=b"A" * 1024

        )

    assert protected_file.read_bytes() == (
        original_content
    )


@pytest.mark.parametrize(
    "operation",
    [
        OperationType.READ,
        OperationType.WRITE,
        OperationType.METADATA,
        OperationType.DELETE
    ]
)
def test_symbolic_link_target_rejected(
    operation_directory,
    tmp_path,
    operation
):

    protected_file = tmp_path / "protected.txt"

    original_content = b"B" * 1024

    protected_file.write_bytes(
        original_content
    )

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    try:

        target.symlink_to(
            protected_file
        )

    except (OSError, NotImplementedError):

        pytest.skip(
            "Создание символических ссылок "
            "недоступно."
        )

    try:

        with pytest.raises(BenchmarkError):

            measure_operation(

                operation=operation,

                directory=operation_directory,

                file_count=10,

                file_number=1,

                content=b"A" * 1024

            )

        assert protected_file.exists()

        assert protected_file.read_bytes() == (
            original_content
        )

    finally:

        if target.is_symlink():

            target.unlink()


@pytest.mark.parametrize(
    "operation",
    [
        OperationType.READ,
        OperationType.WRITE,
        OperationType.METADATA,
        OperationType.DELETE
    ]
)
def test_hard_link_target_rejected(
    operation_directory,
    tmp_path,
    operation
):

    protected_file = tmp_path / "protected.txt"

    original_content = b"B" * 1024

    protected_file.write_bytes(
        original_content
    )

    target = (
        operation_directory / build_filename(1)
    )

    target.unlink()

    try:

        os.link(
            protected_file,
            target
        )

    except (OSError, NotImplementedError):

        pytest.skip(
            "Создание жёстких ссылок "
            "недоступно."
        )

    try:

        with pytest.raises(BenchmarkError):

            measure_operation(

                operation=operation,

                directory=operation_directory,

                file_count=10,

                file_number=1,

                content=b"A" * 1024

            )

        assert protected_file.exists()

        assert protected_file.read_bytes() == (
            original_content
        )

    finally:

        if target.exists():

            target.unlink()


# ==================================================
# Проверка единиц измерения
# ==================================================

@pytest.mark.parametrize(
    "operation",
    [
        OperationType.CREATE,
        OperationType.READ,
        OperationType.WRITE
    ]
)
def test_data_operation_throughput(
    operation_directory,
    operation_content,
    operation
):

    measurement = measure_operation(

        operation=operation,

        directory=operation_directory,

        file_count=10,

        file_number=1,

        content=operation_content

    )

    assert measurement.processed_bytes == 1024

    if measurement.duration_ns > 0:

        expected_throughput = (

            measurement.processed_bytes

            / MIB

            / measurement.duration_seconds

        )

        assert measurement.throughput_mib_per_second == (
            pytest.approx(expected_throughput)
        )

    else:

        assert measurement.throughput_mib_per_second is None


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
    operation_directory,
    operation
):

    measurement = measure_operation(

        operation=operation,

        directory=operation_directory,

        file_count=10,

        file_number=1

    )

    assert measurement.processed_bytes == 0

    assert measurement.throughput_mib_per_second is None

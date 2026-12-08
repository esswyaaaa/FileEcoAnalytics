
"""Тесты генератора экспериментальных файлов FileEco Analytics."""

import hashlib
import random

from dataclasses import FrozenInstanceError

import pytest

from app.services.experiments.constants import (
    BENCHMARK_MARKER_FILENAME
)

from app.services.experiments.generator import (
    DEFAULT_RANDOM_SEED,
    MIN_RANDOM_SEED,
    MAX_RANDOM_SEED,
    GeneratorError,
    GeneratedDataset,
    validate_generation_parameters,
    build_filename,
    generate_file_content,
    validate_dataset_directory,
    create_test_file,
    generate_dataset
)

from app.services.experiments.workspace import (
    BenchmarkError,
    benchmark_workspace
)


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def dataset_directory(app_context):
    """Создаёт безопасный каталог тестового набора."""

    with benchmark_workspace() as workspace:

        directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        yield directory


@pytest.fixture
def generated_dataset(dataset_directory):
    """Создаёт небольшой набор тестовых файлов."""

    return generate_dataset(

        directory=dataset_directory,

        file_count=10,

        file_size_bytes=1024,

        seed=DEFAULT_RANDOM_SEED

    )


# ==================================================
# Проверка параметров генерации
# ==================================================

def test_valid_generation_parameters(app_context):

    result = validate_generation_parameters(
        file_count=10,
        file_size_bytes=1024,
        seed=2026
    )

    assert result == 10240


@pytest.mark.parametrize(
    "file_count",
    [
        -1,
        0,
        1,
        9,
        1001,
        True,
        False,
        10.5,
        "10",
        None
    ]
)
def test_invalid_file_count(
    app_context,
    file_count
):

    with pytest.raises(GeneratorError):

        validate_generation_parameters(
            file_count=file_count,
            file_size_bytes=1024
        )


@pytest.mark.parametrize(
    "file_size",
    [
        -1,
        0,
        1,
        1023,
        1024 * 1024 + 1,
        True,
        False,
        1024.5,
        "1024",
        None
    ]
)
def test_invalid_file_size(
    app_context,
    file_size
):

    with pytest.raises(GeneratorError):

        validate_generation_parameters(
            file_count=10,
            file_size_bytes=file_size
        )


@pytest.mark.parametrize(
    "seed",
    [
        -1,
        MAX_RANDOM_SEED + 1,
        True,
        False,
        2026.5,
        "2026",
        None
    ]
)
def test_invalid_seed(
    app_context,
    seed
):

    with pytest.raises(GeneratorError):

        validate_generation_parameters(
            file_count=10,
            file_size_bytes=1024,
            seed=seed
        )


@pytest.mark.parametrize(
    "seed",
    [
        MIN_RANDOM_SEED,
        DEFAULT_RANDOM_SEED,
        MAX_RANDOM_SEED
    ]
)
def test_valid_seed_boundaries(
    app_context,
    seed
):

    result = validate_generation_parameters(
        file_count=10,
        file_size_bytes=1024,
        seed=seed
    )

    assert result == 10240


def test_dataset_size_limit(app_context):

    with pytest.raises(GeneratorError):

        validate_generation_parameters(
            file_count=20,
            file_size_bytes=1024 * 1024
        )


def test_exact_dataset_size_limit(app_context):

    result = validate_generation_parameters(
        file_count=16,
        file_size_bytes=1024 * 1024
    )

    assert result == (
        app_context.config[
            "BENCHMARK_MAX_DATASET_BYTES"
        ]
    )


# ==================================================
# Формирование имён файлов
# ==================================================

@pytest.mark.parametrize(
    "file_number, expected_name",
    [
        (1, "test_file_000001.bin"),
        (9, "test_file_000009.bin"),
        (10, "test_file_000010.bin"),
        (100, "test_file_000100.bin"),
        (1000, "test_file_001000.bin"),
        (50000, "test_file_050000.bin")
    ]
)
def test_build_filename(
    file_number,
    expected_name
):

    assert build_filename(
        file_number
    ) == expected_name


@pytest.mark.parametrize(
    "file_number",
    [
        -1,
        0,
        True,
        False,
        1.5,
        "1",
        "../outside",
        "..\\outside",
        None
    ]
)
def test_invalid_filename_number(
    file_number
):

    with pytest.raises(GeneratorError):

        build_filename(
            file_number
        )


def test_generated_filenames_are_unique():

    filenames = [

        build_filename(number)

        for number in range(1, 101)

    ]

    assert len(set(filenames)) == 100


def test_generated_filenames_sort_correctly():

    filenames = [

        build_filename(number)

        for number in range(1, 101)

    ]

    assert sorted(filenames) == filenames


# ==================================================
# Генерация содержимого
# ==================================================

@pytest.mark.parametrize(
    "file_size",
    [
        1024,
        4096,
        8192,
        65536,
        1024 * 1024
    ]
)
def test_generated_content_size(
    app_context,
    file_size
):

    content = generate_file_content(
        file_size_bytes=file_size,
        seed=2026,
        file_number=1
    )

    assert isinstance(
        content,
        bytes
    )

    assert len(content) == file_size


def test_content_is_reproducible(app_context):

    first = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    second = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    assert first == second


def test_different_seeds_produce_different_content(
    app_context
):

    first = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    second = generate_file_content(
        file_size_bytes=1024,
        seed=2027,
        file_number=1
    )

    assert first != second


def test_different_file_numbers_produce_different_content(
    app_context
):

    first = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    second = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=2
    )

    assert first != second


def test_content_generation_order_does_not_matter(
    app_context
):

    first = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=5
    )

    generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=10
    )

    second = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=5
    )

    assert first == second


def test_global_random_state_not_changed(
    app_context
):

    initial_state = random.getstate()

    generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    final_state = random.getstate()

    assert initial_state == final_state


def test_default_seed_used(app_context):

    default_content = generate_file_content(
        file_size_bytes=1024
    )

    explicit_content = generate_file_content(
        file_size_bytes=1024,
        seed=DEFAULT_RANDOM_SEED,
        file_number=1
    )

    assert default_content == explicit_content


@pytest.mark.parametrize(
    "file_size",
    [
        -1,
        0,
        True,
        False,
        1024.5,
        "1024",
        None,
        1024 * 1024 + 1
    ]
)
def test_invalid_content_size(
    app_context,
    file_size
):

    with pytest.raises(GeneratorError):

        generate_file_content(
            file_size_bytes=file_size
        )


@pytest.mark.parametrize(
    "seed",
    [
        -1,
        MAX_RANDOM_SEED + 1,
        True,
        False,
        "2026",
        None
    ]
)
def test_invalid_content_seed(
    app_context,
    seed
):

    with pytest.raises(GeneratorError):

        generate_file_content(
            file_size_bytes=1024,
            seed=seed
        )


@pytest.mark.parametrize(
    "file_number",
    [
        -1,
        0,
        True,
        False,
        1.5,
        "1",
        None
    ]
)
def test_invalid_content_file_number(
    app_context,
    file_number
):

    with pytest.raises(GeneratorError):

        generate_file_content(
            file_size_bytes=1024,
            file_number=file_number
        )


# ==================================================
# Проверка каталога набора
# ==================================================

def test_valid_dataset_directory(
    dataset_directory
):

    result = validate_dataset_directory(
        directory=dataset_directory,
        file_count=10
    )

    assert result == dataset_directory.resolve()


def test_nonempty_dataset_directory_rejected(
    dataset_directory
):

    existing_file = (
        dataset_directory / "existing.txt"
    )

    existing_file.write_text(
        "Existing data",
        encoding="utf-8"
    )

    with pytest.raises(GeneratorError):

        validate_dataset_directory(
            directory=dataset_directory,
            file_count=10
        )

    assert existing_file.read_text(
        encoding="utf-8"
    ) == "Existing data"


def test_dataset_count_mismatch(
    dataset_directory
):

    with pytest.raises(GeneratorError):

        validate_dataset_directory(
            directory=dataset_directory,
            file_count=20
        )


def test_missing_dataset_directory(
    dataset_directory
):

    dataset_directory.rmdir()

    with pytest.raises(GeneratorError):

        validate_dataset_directory(
            directory=dataset_directory,
            file_count=10
        )


def test_external_dataset_directory_rejected(
    app_context,
    tmp_path
):

    outside_directory = (
        tmp_path / "outside_dataset"
    )

    outside_directory.mkdir()

    with pytest.raises(BenchmarkError):

        validate_dataset_directory(
            directory=outside_directory,
            file_count=10
        )


def test_invalid_dataset_name(
    dataset_directory
):

    wrong_directory = (
        dataset_directory.parent
        / "wrong_dataset"
    )

    wrong_directory.mkdir()

    with pytest.raises(GeneratorError):

        validate_dataset_directory(
            directory=wrong_directory,
            file_count=10
        )


def test_invalid_experiment_directory(
    dataset_directory
):

    root = dataset_directory.parent.parent

    invalid_directory = (
        root
        / "invalid_experiment"
        / "dataset_10"
    )

    invalid_directory.mkdir(
        parents=True
    )

    try:

        with pytest.raises(GeneratorError):

            validate_dataset_directory(
                directory=invalid_directory,
                file_count=10
            )

    finally:

        invalid_directory.rmdir()

        invalid_directory.parent.rmdir()


def test_invalid_nested_directory(
    dataset_directory
):

    nested_directory = (
        dataset_directory
        / "nested"
        / "dataset_10"
    )

    nested_directory.mkdir(
        parents=True
    )

    with pytest.raises(GeneratorError):

        validate_dataset_directory(
            directory=nested_directory,
            file_count=10
        )


def test_missing_workspace_marker(
    dataset_directory
):

    root = dataset_directory.parent.parent

    marker = root / BENCHMARK_MARKER_FILENAME

    original_content = marker.read_bytes()

    marker.unlink()

    try:

        with pytest.raises(GeneratorError):

            validate_dataset_directory(
                directory=dataset_directory,
                file_count=10
            )

    finally:

        marker.write_bytes(
            original_content
        )


def test_invalid_workspace_marker(
    dataset_directory
):

    root = dataset_directory.parent.parent

    marker = root / BENCHMARK_MARKER_FILENAME

    original_content = marker.read_bytes()

    marker.write_text(
        "Invalid marker",
        encoding="utf-8"
    )

    try:

        with pytest.raises(GeneratorError):

            validate_dataset_directory(
                directory=dataset_directory,
                file_count=10
            )

    finally:

        marker.write_bytes(
            original_content
        )


# ==================================================
# Создание отдельного файла
# ==================================================

def test_create_test_file(
    dataset_directory
):

    content = generate_file_content(
        file_size_bytes=1024,
        seed=2026,
        file_number=1
    )

    file_path = create_test_file(
        directory=dataset_directory,
        file_number=1,
        content=content
    )

    assert file_path.exists()

    assert file_path.is_file()

    assert file_path.name == (
        "test_file_000001.bin"
    )

    assert file_path.parent == dataset_directory

    assert file_path.stat().st_size == 1024

    assert file_path.read_bytes() == content


def test_existing_file_not_overwritten(
    dataset_directory
):

    original_content = b"A" * 1024

    replacement_content = b"B" * 1024

    file_path = create_test_file(
        directory=dataset_directory,
        file_number=1,
        content=original_content
    )

    with pytest.raises(GeneratorError):

        create_test_file(
            directory=dataset_directory,
            file_number=1,
            content=replacement_content
        )

    assert file_path.read_bytes() == (
        original_content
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
        b""
    ]
)
def test_invalid_file_content(
    dataset_directory,
    content
):

    with pytest.raises(GeneratorError):

        create_test_file(
            directory=dataset_directory,
            file_number=1,
            content=content
        )

    assert not list(
        dataset_directory.iterdir()
    )


def test_oversized_file_content(
    dataset_directory
):

    content = b"A" * (
        1024 * 1024 + 1
    )

    with pytest.raises(GeneratorError):

        create_test_file(
            directory=dataset_directory,
            file_number=1,
            content=content
        )


def test_file_creation_outside_workspace_rejected(
    dataset_directory,
    tmp_path
):

    outside_directory = (
        tmp_path / "protected_directory"
    )

    outside_directory.mkdir()

    with pytest.raises(BenchmarkError):

        create_test_file(
            directory=outside_directory,
            file_number=1,
            content=b"A" * 1024
        )

    assert not list(
        outside_directory.iterdir()
    )


def test_file_creation_in_missing_directory(
    dataset_directory
):

    missing_directory = (
        dataset_directory / "missing"
    )

    with pytest.raises(BenchmarkError):

        create_test_file(
            directory=missing_directory,
            file_number=1,
            content=b"A" * 1024
        )


# ==================================================
# Генерация полного набора
# ==================================================

def test_generate_dataset_returns_model(
    generated_dataset
):

    assert isinstance(
        generated_dataset,
        GeneratedDataset
    )


def test_generated_dataset_file_count(
    generated_dataset
):

    assert generated_dataset.file_count == 10

    assert len(
        generated_dataset.files
    ) == 10

    assert len(
        list(
            generated_dataset.directory.iterdir()
        )
    ) == 10


def test_generated_dataset_file_sizes(
    generated_dataset
):

    assert generated_dataset.file_size_bytes == 1024

    for file_path in generated_dataset.files:

        assert file_path.is_file()

        assert file_path.stat().st_size == 1024


def test_generated_dataset_total_size(
    generated_dataset
):

    actual_size = sum(

        file_path.stat().st_size

        for file_path in generated_dataset.files

    )

    assert actual_size == 10240

    assert generated_dataset.total_size_bytes == (
        actual_size
    )


def test_generated_dataset_filenames(
    generated_dataset
):

    expected_names = [

        build_filename(number)

        for number in range(1, 11)

    ]

    actual_names = [

        file_path.name

        for file_path in generated_dataset.files

    ]

    assert actual_names == expected_names


def test_generated_files_inside_dataset(
    generated_dataset
):

    for file_path in generated_dataset.files:

        assert file_path.parent == (
            generated_dataset.directory
        )


def test_generated_dataset_seed(
    generated_dataset
):

    assert generated_dataset.seed == (
        DEFAULT_RANDOM_SEED
    )


def test_generated_dataset_content_matches_generator(
    generated_dataset
):

    for number, file_path in enumerate(
        generated_dataset.files,
        start=1
    ):

        expected_content = generate_file_content(

            file_size_bytes=1024,

            seed=DEFAULT_RANDOM_SEED,

            file_number=number

        )

        assert file_path.read_bytes() == (
            expected_content
        )


def test_generated_files_have_different_checksums(
    generated_dataset
):

    checksums = {

        hashlib.sha256(
            file_path.read_bytes()
        ).hexdigest()

        for file_path in generated_dataset.files

    }

    assert len(checksums) == 10


def test_generated_dataset_to_dict(
    generated_dataset
):

    assert generated_dataset.to_dict() == {

        "file_count": 10,

        "file_size_bytes": 1024,

        "total_size_bytes": 10240,

        "seed": DEFAULT_RANDOM_SEED

    }


def test_dataset_metadata_does_not_expose_paths(
    generated_dataset
):

    result = generated_dataset.to_dict()

    assert "directory" not in result

    assert "files" not in result


def test_generated_dataset_is_immutable(
    generated_dataset
):

    with pytest.raises(FrozenInstanceError):

        generated_dataset.file_count = 100


# ==================================================
# Воспроизводимость экспериментальных наборов
# ==================================================

def test_dataset_reproducibility(
    app_context
):

    with benchmark_workspace() as workspace:

        first_directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        first_dataset = generate_dataset(
            directory=first_directory,
            file_count=10,
            file_size_bytes=1024,
            seed=2026
        )

        first_checksums = [

            hashlib.sha256(
                file_path.read_bytes()
            ).hexdigest()

            for file_path in first_dataset.files

        ]

        workspace.remove_dataset(10)

        second_directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        second_dataset = generate_dataset(
            directory=second_directory,
            file_count=10,
            file_size_bytes=1024,
            seed=2026
        )

        second_checksums = [

            hashlib.sha256(
                file_path.read_bytes()
            ).hexdigest()

            for file_path in second_dataset.files

        ]

        assert first_checksums == second_checksums


def test_different_dataset_sizes_preserve_common_content(
    app_context
):

    with benchmark_workspace() as workspace:

        small_directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        large_directory = workspace.create_dataset(
            file_count=20,
            file_size_bytes=1024
        )

        small_dataset = generate_dataset(
            directory=small_directory,
            file_count=10,
            file_size_bytes=1024,
            seed=2026
        )

        large_dataset = generate_dataset(
            directory=large_directory,
            file_count=20,
            file_size_bytes=1024,
            seed=2026
        )

        for small_file, large_file in zip(

            small_dataset.files,

            large_dataset.files[:10]

        ):

            assert small_file.name == (
                large_file.name
            )

            assert small_file.read_bytes() == (
                large_file.read_bytes()
            )


def test_different_dataset_seeds(
    app_context
):

    with benchmark_workspace() as workspace:

        first_directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        first_dataset = generate_dataset(
            directory=first_directory,
            file_count=10,
            file_size_bytes=1024,
            seed=2026
        )

        first_contents = [

            file_path.read_bytes()

            for file_path in first_dataset.files

        ]

        workspace.remove_dataset(10)

        second_directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        second_dataset = generate_dataset(
            directory=second_directory,
            file_count=10,
            file_size_bytes=1024,
            seed=2027
        )

        second_contents = [

            file_path.read_bytes()

            for file_path in second_dataset.files

        ]

        assert first_contents != second_contents


# ==================================================
# Уведомления о прогрессе
# ==================================================

def test_generation_progress_callback(
    dataset_directory
):

    progress_events = []

    def callback(completed, total):

        progress_events.append(
            (completed, total)
        )

    generate_dataset(

        directory=dataset_directory,

        file_count=10,

        file_size_bytes=1024,

        progress_callback=callback

    )

    assert progress_events[0] == (0, 10)

    assert progress_events[-1] == (10, 10)

    assert progress_events == [

        (number, 10)

        for number in range(11)

    ]


def test_progress_is_monotonic(
    dataset_directory
):

    completed_values = []

    def callback(completed, total):

        completed_values.append(
            completed
        )

        assert 0 <= completed <= total

    generate_dataset(

        directory=dataset_directory,

        file_count=10,

        file_size_bytes=1024,

        progress_callback=callback

    )

    assert completed_values == sorted(
        completed_values
    )


def test_progress_matches_actual_file_count(
    dataset_directory
):

    def callback(completed, total):

        actual_count = len(
            list(
                dataset_directory.iterdir()
            )
        )

        assert completed == actual_count

        assert total == 10

    generate_dataset(

        directory=dataset_directory,

        file_count=10,

        file_size_bytes=1024,

        progress_callback=callback

    )


def test_progress_notifications_are_limited(
    app_context
):

    progress_events = []

    def callback(completed, total):

        progress_events.append(
            (completed, total)
        )

    with benchmark_workspace() as workspace:

        directory = workspace.create_dataset(
            file_count=250,
            file_size_bytes=1024
        )

        generate_dataset(

            directory=directory,

            file_count=250,

            file_size_bytes=1024,

            progress_callback=callback

        )

    assert progress_events[0] == (0, 250)

    assert progress_events[-1] == (250, 250)

    assert len(progress_events) <= 102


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
    dataset_directory,
    callback
):

    with pytest.raises(GeneratorError):

        generate_dataset(

            directory=dataset_directory,

            file_count=10,

            file_size_bytes=1024,

            progress_callback=callback

        )

    assert not list(
        dataset_directory.iterdir()
    )


# ==================================================
# Ошибки генерации и очистка
# ==================================================

def test_repeated_generation_rejected(
    generated_dataset
):

    with pytest.raises(GeneratorError):

        generate_dataset(

            directory=generated_dataset.directory,

            file_count=10,

            file_size_bytes=1024

        )

    assert len(

        list(
            generated_dataset.directory.iterdir()
        )

    ) == 10


def test_invalid_parameters_do_not_create_files(
    dataset_directory
):

    with pytest.raises(GeneratorError):

        generate_dataset(

            directory=dataset_directory,

            file_count=0,

            file_size_bytes=1024

        )

    assert not list(
        dataset_directory.iterdir()
    )


def test_generation_failure_cleanup(
    app_context
):

    def failing_callback(completed, total):

        if completed == 3:

            raise RuntimeError(
                "Simulated generation failure"
            )

    with pytest.raises(
        RuntimeError,
        match="Simulated generation failure"
    ):

        with benchmark_workspace() as workspace:

            workspace_path = workspace.path

            directory = workspace.create_dataset(
                file_count=10,
                file_size_bytes=1024
            )

            generate_dataset(

                directory=directory,

                file_count=10,

                file_size_bytes=1024,

                progress_callback=failing_callback

            )

    assert not workspace_path.exists()


def test_generated_dataset_cleanup(
    app_context
):

    with benchmark_workspace() as workspace:

        directory = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        result = generate_dataset(

            directory=directory,

            file_count=10,

            file_size_bytes=1024

        )

        created_files = result.files

        assert all(

            file_path.exists()

            for file_path in created_files

        )

    assert not directory.exists()

    assert all(

        not file_path.exists()

        for file_path in created_files

    )

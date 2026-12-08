
"""Тесты безопасности экспериментальной среды FileEco Analytics."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.experiments.constants import (
    BENCHMARK_MARKER_FILENAME,
    BENCHMARK_MARKER_CONTENT,
    BENCHMARK_LOCK_FILENAME,
    BENCHMARK_RUN_PREFIX,
    BENCHMARK_DATASET_PREFIX
)

from app.services.experiments import workspace as workspace_module

from app.services.experiments.workspace import (
    WorkspaceError,
    BenchmarkBusyError,
    InsufficientSpaceError,
    BenchmarkLock,
    ExperimentWorkspace,
    is_reparse_point,
    ensure_no_reparse_points,
    ensure_inside_directory,
    ensure_safe_directory_tree,
    prepare_benchmark_root,
    check_available_space,
    benchmark_workspace
)


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def benchmark_root(app_context):
    """Подготавливает изолированный рабочий каталог."""

    return prepare_benchmark_root()


@pytest.fixture
def available_disk_space(monkeypatch):
    """Моделирует достаточное свободное место."""

    monkeypatch.setattr(

        workspace_module.shutil,

        "disk_usage",

        lambda path: SimpleNamespace(
            total=100 * 1024 ** 3,
            used=10 * 1024 ** 3,
            free=90 * 1024 ** 3
        )

    )


# ==================================================
# Подготовка экспериментальной директории
# ==================================================

def test_prepare_benchmark_root(app_context):

    root = prepare_benchmark_root()

    assert root.exists()

    assert root.is_dir()

    assert root == Path(
        app_context.config["BENCHMARK_DIR"]
    ).resolve()


def test_benchmark_marker_created(benchmark_root):

    marker = (
        benchmark_root / BENCHMARK_MARKER_FILENAME
    )

    assert marker.is_file()

    assert marker.read_text(
        encoding="utf-8"
    ) == BENCHMARK_MARKER_CONTENT


def test_prepare_benchmark_root_repeated(
    benchmark_root
):

    second_root = prepare_benchmark_root()

    assert second_root == benchmark_root


def test_empty_existing_directory_allowed(
    app_context
):

    root = Path(
        app_context.config["BENCHMARK_DIR"]
    )

    root.mkdir(
        parents=True,
        exist_ok=True
    )

    assert prepare_benchmark_root() == root.resolve()


def test_nonempty_unmarked_directory_rejected(
    app_context
):

    root = Path(
        app_context.config["BENCHMARK_DIR"]
    )

    root.mkdir(
        parents=True,
        exist_ok=True
    )

    important_file = root / "important.txt"

    important_file.write_text(
        "Important data",
        encoding="utf-8"
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()

    assert important_file.exists()

    assert important_file.read_text(
        encoding="utf-8"
    ) == "Important data"


def test_invalid_marker_rejected(
    benchmark_root
):

    marker = (
        benchmark_root / BENCHMARK_MARKER_FILENAME
    )

    marker.write_text(
        "Invalid marker",
        encoding="utf-8"
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_marker_directory_rejected(
    benchmark_root
):

    marker = (
        benchmark_root / BENCHMARK_MARKER_FILENAME
    )

    marker.unlink()

    marker.mkdir()

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_file_as_benchmark_root_rejected(
    app_context,
    tmp_path
):

    file_path = tmp_path / "not_directory.txt"

    file_path.write_text(
        "Data",
        encoding="utf-8"
    )

    app_context.config["BENCHMARK_DIR"] = file_path

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()

    assert file_path.is_file()


# ==================================================
# Защита рабочих каталогов приложения
# ==================================================

@pytest.mark.parametrize(
    "protected_key",
    [
        "BACKUP_DIR",
        "ARCHIVE_DIR"
    ]
)
def test_protected_directory_rejected(
    app_context,
    protected_key
):

    app_context.config["BENCHMARK_DIR"] = (
        app_context.config[protected_key]
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


@pytest.mark.parametrize(
    "protected_key",
    [
        "BACKUP_DIR",
        "ARCHIVE_DIR"
    ]
)
def test_nested_protected_directory_rejected(
    app_context,
    protected_key
):

    protected_root = Path(
        app_context.config[protected_key]
    )

    app_context.config["BENCHMARK_DIR"] = (
        protected_root / "experiments"
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_application_directory_rejected(
    app_context
):

    app_context.config["BENCHMARK_DIR"] = Path(
        app_context.root_path
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_instance_directory_rejected(
    app_context
):

    app_context.config["BENCHMARK_DIR"] = Path(
        app_context.instance_path
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_data_sources_directory_rejected(
    app_context
):

    app_context.config["BENCHMARK_DIR"] = (
        Path(app_context.root_path).parent
        / "data_sources"
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_parent_of_protected_directory_rejected(
    app_context
):

    backup_root = Path(
        app_context.config["BACKUP_DIR"]
    )

    app_context.config["BENCHMARK_DIR"] = (
        backup_root.parent
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


def test_drive_root_rejected(
    app_context,
    tmp_path
):

    app_context.config["BENCHMARK_DIR"] = Path(
        tmp_path.anchor
    )

    with pytest.raises(WorkspaceError):

        prepare_benchmark_root()


# ==================================================
# Проверка безопасности путей
# ==================================================

def test_path_inside_directory_allowed(
    benchmark_root
):

    target = benchmark_root / "test_file.bin"

    result = ensure_inside_directory(
        target,
        benchmark_root
    )

    assert result == target.resolve()


def test_root_directory_operation_rejected(
    benchmark_root
):

    with pytest.raises(WorkspaceError):

        ensure_inside_directory(
            benchmark_root,
            benchmark_root
        )


def test_external_path_rejected(
    benchmark_root,
    tmp_path
):

    outside_path = tmp_path / "outside.txt"

    with pytest.raises(WorkspaceError):

        ensure_inside_directory(
            outside_path,
            benchmark_root
        )


def test_parent_traversal_rejected(
    benchmark_root
):

    outside_path = (
        benchmark_root
        / ".."
        / "outside.txt"
    )

    with pytest.raises(WorkspaceError):

        ensure_inside_directory(
            outside_path,
            benchmark_root
        )


def test_similar_directory_name_rejected(
    benchmark_root
):

    outside_path = (
        benchmark_root.parent
        / f"{benchmark_root.name}_outside"
        / "test.txt"
    )

    with pytest.raises(WorkspaceError):

        ensure_inside_directory(
            outside_path,
            benchmark_root
        )


def test_regular_file_is_not_reparse_point(
    tmp_path
):

    file_path = tmp_path / "regular.txt"

    file_path.write_text(
        "Data",
        encoding="utf-8"
    )

    assert not is_reparse_point(file_path)


def test_missing_path_is_not_reparse_point(
    tmp_path
):

    assert not is_reparse_point(
        tmp_path / "missing.txt"
    )


def test_regular_directory_tree_allowed(
    benchmark_root
):

    nested = benchmark_root / "nested"

    nested.mkdir()

    (nested / "file.txt").write_text(
        "Data",
        encoding="utf-8"
    )

    ensure_safe_directory_tree(nested)


# ==================================================
# Защита от символических ссылок
# ==================================================

def create_test_symlink(link, target, directory=False):
    """
    Создаёт ссылку для тестирования.

    Windows может требовать режим разработчика
    или дополнительные разрешения.
    """

    try:

        link.symlink_to(
            target,
            target_is_directory=directory
        )

    except (OSError, NotImplementedError):

        pytest.skip(
            "Создание символических ссылок "
            "недоступно в текущей среде."
        )


def test_symbolic_link_detected(
    tmp_path
):

    target = tmp_path / "target.txt"

    target.write_text(
        "Protected data",
        encoding="utf-8"
    )

    link = tmp_path / "link.txt"

    create_test_symlink(
        link,
        target
    )

    assert is_reparse_point(link)


def test_symbolic_link_path_rejected(
    tmp_path
):

    target = tmp_path / "target.txt"

    target.write_text(
        "Protected data",
        encoding="utf-8"
    )

    link = tmp_path / "link.txt"

    create_test_symlink(
        link,
        target
    )

    with pytest.raises(WorkspaceError):

        ensure_no_reparse_points(link)


def test_symbolic_link_parent_rejected(
    tmp_path
):

    target = tmp_path / "target_directory"

    target.mkdir()

    link = tmp_path / "linked_directory"

    create_test_symlink(
        link,
        target,
        directory=True
    )

    with pytest.raises(WorkspaceError):

        ensure_no_reparse_points(
            link / "test.txt"
        )


def test_cleanup_rejects_symbolic_link(
    benchmark_root,
    tmp_path
):

    protected_file = tmp_path / "protected.txt"

    protected_file.write_text(
        "Protected data",
        encoding="utf-8"
    )

    workspace = ExperimentWorkspace(
        benchmark_root,
        uuid4().hex
    )

    workspace.create()

    link = workspace.path / "external_link.txt"

    try:

        create_test_symlink(
            link,
            protected_file
        )

        with pytest.raises(WorkspaceError):

            workspace.cleanup()

        assert workspace.path.exists()

        assert protected_file.read_text(
            encoding="utf-8"
        ) == "Protected data"

    finally:

        if link.is_symlink():

            link.unlink()

        workspace.cleanup()


# ==================================================
# Проверка ограничений дискового пространства
# ==================================================

def test_available_space_calculation(
    benchmark_root,
    available_disk_space
):

    result = check_available_space(
        benchmark_root,
        file_count=10,
        file_size_bytes=1024
    )

    assert result["logical_size_bytes"] == 10240

    expected_estimated_size = (
        10 * (64 * 1024 + 4096)
    )

    assert result["estimated_size_bytes"] == (
        expected_estimated_size
    )

    assert result["required_space_bytes"] == (

        result["estimated_size_bytes"]

        + result["reserved_space_bytes"]

    )

    assert result["free_space_bytes"] >= (
        result["required_space_bytes"]
    )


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
def test_invalid_file_count_rejected(
    benchmark_root,
    file_count
):

    with pytest.raises(WorkspaceError):

        check_available_space(
            benchmark_root,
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
def test_invalid_file_size_rejected(
    benchmark_root,
    file_size
):

    with pytest.raises(WorkspaceError):

        check_available_space(
            benchmark_root,
            file_count=10,
            file_size_bytes=file_size
        )


def test_minimum_parameters_allowed(
    benchmark_root,
    available_disk_space
):

    result = check_available_space(
        benchmark_root,
        file_count=10,
        file_size_bytes=1024
    )

    assert result["logical_size_bytes"] == (
        10 * 1024
    )


def test_maximum_file_count_allowed(
    benchmark_root,
    available_disk_space
):

    result = check_available_space(
        benchmark_root,
        file_count=1000,
        file_size_bytes=1024
    )

    assert result["logical_size_bytes"] == (
        1000 * 1024
    )


def test_maximum_file_size_allowed(
    benchmark_root,
    available_disk_space
):

    result = check_available_space(
        benchmark_root,
        file_count=10,
        file_size_bytes=1024 * 1024
    )

    assert result["logical_size_bytes"] == (
        10 * 1024 * 1024
    )


def test_dataset_size_limit_rejected(
    benchmark_root
):

    with pytest.raises(WorkspaceError):

        check_available_space(
            benchmark_root,
            file_count=20,
            file_size_bytes=1024 * 1024
        )


def test_insufficient_disk_space_rejected(
    benchmark_root,
    monkeypatch
):

    monkeypatch.setattr(

        workspace_module.shutil,

        "disk_usage",

        lambda path: SimpleNamespace(
            total=1024,
            used=1024,
            free=0
        )

    )

    with pytest.raises(InsufficientSpaceError):

        check_available_space(
            benchmark_root,
            file_count=10,
            file_size_bytes=1024
        )


def test_disk_space_read_error(
    benchmark_root,
    monkeypatch
):

    def failing_disk_usage(path):

        raise OSError(
            "Disk usage unavailable"
        )

    monkeypatch.setattr(

        workspace_module.shutil,

        "disk_usage",

        failing_disk_usage

    )

    with pytest.raises(WorkspaceError):

        check_available_space(
            benchmark_root,
            file_count=10,
            file_size_bytes=1024
        )


# ==================================================
# Блокировка параллельных экспериментов
# ==================================================

def test_benchmark_lock_created(
    benchmark_root
):

    with BenchmarkLock(benchmark_root):

        lock_path = (
            benchmark_root
            / BENCHMARK_LOCK_FILENAME
        )

        assert lock_path.is_file()

        assert lock_path.stat().st_size >= 1


def test_second_lock_rejected(
    benchmark_root
):

    with BenchmarkLock(benchmark_root):

        with pytest.raises(BenchmarkBusyError):

            with BenchmarkLock(benchmark_root):

                pytest.fail(
                    "Получена повторная "
                    "эксклюзивная блокировка."
                )


def test_lock_reusable_after_release(
    benchmark_root
):

    with BenchmarkLock(benchmark_root):

        pass

    with BenchmarkLock(benchmark_root):

        pass


def test_same_lock_cannot_acquire_twice(
    benchmark_root
):

    lock = BenchmarkLock(
        benchmark_root
    )

    lock.acquire()

    try:

        with pytest.raises(WorkspaceError):

            lock.acquire()

    finally:

        lock.release()


def test_lock_released_after_exception(
    benchmark_root
):

    with pytest.raises(RuntimeError):

        with BenchmarkLock(benchmark_root):

            raise RuntimeError(
                "Simulated experiment error"
            )

    with BenchmarkLock(benchmark_root):

        pass


def test_release_without_acquire(
    benchmark_root
):

    lock = BenchmarkLock(
        benchmark_root
    )

    lock.release()


# ==================================================
# Идентификаторы экспериментов
# ==================================================

@pytest.mark.parametrize(
    "experiment_id",
    [
        "",
        "invalid",
        "../outside",
        "..\\outside",
        "a" * 31,
        "a" * 33,
        "g" * 32,
        "A" * 32,
        None,
        123
    ]
)
def test_invalid_experiment_id_rejected(
    benchmark_root,
    experiment_id
):

    with pytest.raises(WorkspaceError):

        ExperimentWorkspace(
            benchmark_root,
            experiment_id
        )


def test_valid_experiment_id_allowed(
    benchmark_root
):

    experiment_id = uuid4().hex

    workspace = ExperimentWorkspace(
        benchmark_root,
        experiment_id
    )

    assert workspace.experiment_id == (
        experiment_id
    )

    assert workspace.path.name == (
        BENCHMARK_RUN_PREFIX
        + experiment_id
    )


# ==================================================
# Создание рабочего каталога
# ==================================================

def test_create_experiment_workspace(
    benchmark_root
):

    workspace = ExperimentWorkspace(
        benchmark_root,
        uuid4().hex
    )

    try:

        path = workspace.create()

        assert path.exists()

        assert path.is_dir()

        assert path.parent == benchmark_root

    finally:

        workspace.cleanup()


def test_existing_workspace_not_overwritten(
    benchmark_root
):

    experiment_id = uuid4().hex

    first = ExperimentWorkspace(
        benchmark_root,
        experiment_id
    )

    first.create()

    important_file = first.path / "important.txt"

    important_file.write_text(
        "Existing experiment",
        encoding="utf-8"
    )

    second = ExperimentWorkspace(
        benchmark_root,
        experiment_id
    )

    try:

        with pytest.raises(WorkspaceError):

            second.create()

        assert important_file.read_text(
            encoding="utf-8"
        ) == "Existing experiment"

    finally:

        second.cleanup()

        first.cleanup()


def test_dataset_requires_created_workspace(
    benchmark_root
):

    workspace = ExperimentWorkspace(
        benchmark_root,
        uuid4().hex
    )

    with pytest.raises(WorkspaceError):

        workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )


# ==================================================
# Создание и удаление тестовых наборов
# ==================================================

def test_create_dataset_directory(
    benchmark_root,
    available_disk_space
):

    with benchmark_workspace() as workspace:

        dataset = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        assert dataset.is_dir()

        assert dataset.parent == workspace.path

        assert dataset.name == (
            BENCHMARK_DATASET_PREFIX + "10"
        )


def test_duplicate_dataset_rejected(
    benchmark_root,
    available_disk_space
):

    with benchmark_workspace() as workspace:

        workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        with pytest.raises(WorkspaceError):

            workspace.create_dataset(
                file_count=10,
                file_size_bytes=1024
            )


def test_multiple_dataset_directories(
    benchmark_root,
    available_disk_space
):

    with benchmark_workspace() as workspace:

        first = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        second = workspace.create_dataset(
            file_count=20,
            file_size_bytes=1024
        )

        assert first.exists()

        assert second.exists()

        assert first != second


def test_remove_dataset(
    benchmark_root,
    available_disk_space
):

    with benchmark_workspace() as workspace:

        dataset = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        file_path = dataset / "test_file.bin"

        file_path.write_bytes(
            b"test data"
        )

        workspace.remove_dataset(10)

        assert not dataset.exists()

        assert workspace.path.exists()


def test_remove_dataset_preserves_other_dataset(
    benchmark_root,
    available_disk_space
):

    with benchmark_workspace() as workspace:

        first = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        second = workspace.create_dataset(
            file_count=20,
            file_size_bytes=1024
        )

        workspace.remove_dataset(10)

        assert not first.exists()

        assert second.exists()


def test_remove_missing_dataset_allowed(
    benchmark_root
):

    with benchmark_workspace() as workspace:

        workspace.remove_dataset(10)

        assert workspace.path.exists()


@pytest.mark.parametrize(
    "file_count",
    [
        0,
        -1,
        True,
        "10",
        "../outside",
        None
    ]
)
def test_remove_invalid_dataset_rejected(
    benchmark_root,
    file_count
):

    with benchmark_workspace() as workspace:

        with pytest.raises(WorkspaceError):

            workspace.remove_dataset(
                file_count
            )


# ==================================================
# Автоматическая очистка
# ==================================================

def test_workspace_cleanup_after_success(
    benchmark_root,
    available_disk_space
):

    with benchmark_workspace() as workspace:

        workspace_path = workspace.path

        dataset = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        (dataset / "test.bin").write_bytes(
            b"temporary data"
        )

        assert workspace_path.exists()

    assert not workspace_path.exists()

    assert benchmark_root.exists()


def test_workspace_cleanup_after_exception(
    benchmark_root,
    available_disk_space
):

    with pytest.raises(RuntimeError):

        with benchmark_workspace() as workspace:

            workspace_path = workspace.path

            dataset = workspace.create_dataset(
                file_count=10,
                file_size_bytes=1024
            )

            (dataset / "test.bin").write_bytes(
                b"temporary data"
            )

            raise RuntimeError(
                "Simulated experiment failure"
            )

    assert not workspace_path.exists()

    assert benchmark_root.exists()


def test_cleanup_preserves_external_files(
    benchmark_root,
    tmp_path,
    available_disk_space
):

    protected_file = tmp_path / "protected.txt"

    protected_file.write_text(
        "Do not delete",
        encoding="utf-8"
    )

    with benchmark_workspace() as workspace:

        dataset = workspace.create_dataset(
            file_count=10,
            file_size_bytes=1024
        )

        (dataset / "temporary.bin").write_bytes(
            b"temporary data"
        )

    assert protected_file.exists()

    assert protected_file.read_text(
        encoding="utf-8"
    ) == "Do not delete"


def test_cleanup_preserves_root_marker(
    benchmark_root
):

    with benchmark_workspace():

        pass

    marker = (
        benchmark_root / BENCHMARK_MARKER_FILENAME
    )

    assert marker.exists()

    assert marker.read_text(
        encoding="utf-8"
    ) == BENCHMARK_MARKER_CONTENT


def test_cleanup_can_be_repeated(
    benchmark_root
):

    workspace = ExperimentWorkspace(
        benchmark_root,
        uuid4().hex
    )

    workspace.create()

    workspace.cleanup()

    workspace.cleanup()

    assert not workspace.path.exists()


def test_cleanup_without_creation(
    benchmark_root
):

    workspace = ExperimentWorkspace(
        benchmark_root,
        uuid4().hex
    )

    workspace.cleanup()

    assert not workspace.path.exists()


def test_cleanup_rejects_modified_workspace_path(
    benchmark_root
):

    workspace = ExperimentWorkspace(
        benchmark_root,
        uuid4().hex
    )

    original_path = workspace.create()

    try:

        workspace.path = benchmark_root

        with pytest.raises(WorkspaceError):

            workspace.cleanup()

        assert benchmark_root.exists()

    finally:

        workspace.path = original_path

        workspace.cleanup()


def test_workspace_releases_lock_after_cleanup(
    benchmark_root
):

    with benchmark_workspace() as first:

        first_path = first.path

    with benchmark_workspace() as second:

        second_path = second.path

        assert second_path != first_path

    assert not first_path.exists()

    assert not second_path.exists()


def test_workspace_releases_lock_after_failure(
    benchmark_root
):

    with pytest.raises(RuntimeError):

        with benchmark_workspace():

            raise RuntimeError(
                "Simulated failure"
            )

    with benchmark_workspace() as workspace:

        assert workspace.path.exists()


def test_workspace_accepts_explicit_identifier(
    benchmark_root
):

    experiment_id = uuid4().hex

    with benchmark_workspace(
        experiment_id=experiment_id
    ) as workspace:

        assert workspace.experiment_id == (
            experiment_id
        )

        assert workspace.path.name == (
            BENCHMARK_RUN_PREFIX
            + experiment_id
        )

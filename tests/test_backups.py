"""Тестирование резервного копирования FileEco Analytics."""

import hashlib
import zipfile

from app.utils.protected_archive import open_protected_archive
from app.utils.stream_encryption import STREAM_MAGIC

from pathlib import Path

import pytest

from flask import url_for

from app.extensions import db

from app.models import (
    AuditLog,
    Backup,
    BackupFile,
    BackupRestore,
    DataSource,
)

from app.services.lifecycle import filesystem

from app.services.backups import service

from app.services.backups.exceptions import (
    BackupError,
    BackupIntegrityError,
    BackupPermissionError,
    BackupValidationError,
    BackupNotFoundError,
)


# ==================================================
# Вспомогательные функции
# ==================================================

def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_tree(directory):
    directory = Path(directory)

    return {
        path.relative_to(directory).as_posix():
        path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }


def archive_path(app, backup):
    return (
        Path(app.config["BACKUP_DIR"])
        / backup.archive_relative_path
    )


def restore_path(app, restore):
    return (
        Path(app.config["BACKUP_DIR"])
        / restore.target_relative_path
    )


# ==================================================
# Тестовый источник
# ==================================================

@pytest.fixture
def backup_source(
    app_context,
    tmp_path,
    monkeypatch,
    owner_id
):
    root = tmp_path / "data_sources"

    root.mkdir()

    directory = root / "backup_demo"

    directory.mkdir()

    nested = directory / "documents"

    nested.mkdir()

    (directory / "report.txt").write_bytes(
        b"Original report"
    )

    (directory / "obsolete.txt").write_bytes(
        b"Obsolete information"
    )

    (nested / "contract.txt").write_bytes(
        b"Contract content"
    )

    (directory / "empty.txt").write_bytes(
        b""
    )

    monkeypatch.setattr(
        filesystem,
        "DATA_SOURCES_ROOT",
        root
    )

    # Дополнительная изоляция физического источника.

    monkeypatch.setattr(
        service,
        "get_source_directory",
        lambda relative_path: directory
    )

    source = DataSource(
        name="Тестовый источник",
        relative_path="backup_demo",
        owner_id=owner_id,
        is_active=True
    )

    db.session.add(source)
    db.session.commit()

    return source.id, directory


@pytest.fixture
def full_backup(
    backup_source,
    admin_id
):
    source_id, directory = backup_source

    return service.create_backup(
        user_id=admin_id,
        source_id=source_id,
        title="Полная тестовая копия",
        backup_type="full"
    )


@pytest.fixture
def incremental_backup(
    backup_source,
    full_backup,
    admin_id
):
    source_id, directory = backup_source

    (directory / "report.txt").write_bytes(
        b"Updated report"
    )

    (directory / "obsolete.txt").unlink()

    (directory / "new.txt").write_bytes(
        b"New information"
    )

    return service.create_backup(
        user_id=admin_id,
        source_id=source_id,
        title="Инкрементальная копия",
        backup_type="incremental"
    )


# ==================================================
# Полное резервное копирование
# ==================================================

def test_full_backup_created(full_backup):
    assert full_backup.id is not None

    assert full_backup.status == "completed"

    assert full_backup.backup_type == "full"

    assert full_backup.parent_id is None

    assert full_backup.total_files == 4

    assert full_backup.copied_files == 4

    assert full_backup.deleted_files == 0


def test_full_backup_verified(full_backup):
    assert full_backup.is_verified

    assert full_backup.verified_at is not None

    assert len(full_backup.archive_checksum) == 64


def test_full_backup_archive_exists(
    app,
    full_backup
):
    path = archive_path(app, full_backup)

    assert path.is_file()

    assert path.name.endswith(".zip.enc")

    with path.open("rb") as encrypted:
        assert encrypted.read(len(STREAM_MAGIC)) == STREAM_MAGIC

    assert not zipfile.is_zipfile(path)

    assert path.stat().st_size == (
        full_backup.archive_size_bytes
    )


def test_full_backup_archive_checksum(
    app,
    full_backup
):
    path = archive_path(app, full_backup)

    assert sha256(path.read_bytes()) == (
        full_backup.archive_checksum
    )


def test_full_backup_file_contents(
    app,
    full_backup,
    backup_source
):
    _, directory = backup_source

    expected = read_tree(directory)

    with open_protected_archive(
        archive_path(app, full_backup)
    ) as archive:

        actual = {
            name: archive.read(name)
            for name in archive.namelist()
        }

    assert actual == expected


def test_full_backup_file_records(
    full_backup,
    backup_source
):
    _, directory = backup_source

    expected = read_tree(directory)

    assert len(full_backup.files) == len(expected)

    for record in full_backup.files:

        content = expected[record.relative_path]

        assert record.operation == "added"

        assert record.size_bytes == len(content)

        assert record.checksum == sha256(content)


def test_full_backup_original_size(
    full_backup,
    backup_source
):
    _, directory = backup_source

    expected_size = sum(
        len(content)
        for content in read_tree(directory).values()
    )

    assert full_backup.original_size_bytes == (
        expected_size
    )


def test_full_backup_preserves_originals(
    backup_source,
    admin_id
):
    source_id, directory = backup_source

    before = read_tree(directory)

    service.create_backup(
        admin_id,
        source_id,
        "Проверка оригиналов"
    )

    assert read_tree(directory) == before


def test_empty_file_in_backup(full_backup):
    record = next(
        item
        for item in full_backup.files
        if item.relative_path == "empty.txt"
    )

    assert record.size_bytes == 0

    assert record.checksum == sha256(b"")


def test_nested_file_in_backup(full_backup):
    paths = {
        record.relative_path
        for record in full_backup.files
    }

    assert "documents/contract.txt" in paths


def test_empty_source_backup(
    backup_source,
    admin_id
):
    source_id, directory = backup_source

    for path in directory.rglob("*"):

        if path.is_file():
            path.unlink()

    backup = service.create_backup(
        admin_id,
        source_id,
        "Пустой источник"
    )

    assert backup.status == "completed"

    assert backup.total_files == 0

    assert backup.copied_files == 0

    assert backup.original_size_bytes == 0

    assert backup.is_verified


# ==================================================
# Инкрементальное копирование
# ==================================================

def test_incremental_requires_full_backup(
    backup_source,
    admin_id
):
    source_id, _ = backup_source

    with pytest.raises(BackupValidationError):

        service.create_backup(
            admin_id,
            source_id,
            "Без полной копии",
            backup_type="incremental"
        )


def test_incremental_parent(
    full_backup,
    incremental_backup
):
    assert incremental_backup.parent_id == (
        full_backup.id
    )

    assert incremental_backup.is_incremental


def test_incremental_statistics(
    incremental_backup
):
    assert incremental_backup.status == "completed"

    assert incremental_backup.total_files == 4

    assert incremental_backup.copied_files == 2

    assert incremental_backup.deleted_files == 1


def test_incremental_added_file(
    incremental_backup
):
    record = next(
        item
        for item in incremental_backup.files
        if item.relative_path == "new.txt"
    )

    assert record.operation == "added"

    assert record.checksum == sha256(
        b"New information"
    )


def test_incremental_modified_file(
    incremental_backup
):
    record = next(
        item
        for item in incremental_backup.files
        if item.relative_path == "report.txt"
    )

    assert record.operation == "modified"

    assert record.checksum == sha256(
        b"Updated report"
    )


def test_incremental_deleted_file(
    incremental_backup
):
    record = next(
        item
        for item in incremental_backup.files
        if item.relative_path == "obsolete.txt"
    )

    assert record.operation == "deleted"

    assert record.size_bytes == 0

    assert record.checksum is None


def test_incremental_unchanged_files_excluded(
    incremental_backup
):
    paths = {
        item.relative_path
        for item in incremental_backup.files
    }

    assert "empty.txt" not in paths

    assert "documents/contract.txt" not in paths


def test_incremental_archive_contents(
    app,
    incremental_backup
):
    with open_protected_archive(
        archive_path(app, incremental_backup)
    ) as archive:

        assert set(archive.namelist()) == {
            "report.txt",
            "new.txt"
        }


def test_incremental_without_changes(
    backup_source,
    full_backup,
    admin_id
):
    source_id, _ = backup_source

    backup = service.create_backup(
        admin_id,
        source_id,
        "Без изменений",
        backup_type="incremental"
    )

    assert backup.status == "completed"

    assert backup.copied_files == 0

    assert backup.deleted_files == 0

    assert backup.total_files == 4

    assert len(backup.files) == 0


def test_multiple_incremental_backups(
    backup_source,
    full_backup,
    incremental_backup,
    admin_id
):
    source_id, directory = backup_source

    (directory / "third.txt").write_bytes(
        b"Third version"
    )

    third = service.create_backup(
        admin_id,
        source_id,
        "Третья копия",
        backup_type="incremental"
    )

    chain = service.get_backup_chain(third)

    assert [item.id for item in chain] == [
        full_backup.id,
        incremental_backup.id,
        third.id
    ]

    assert third.copied_files == 1

    assert third.total_files == 5


def test_new_full_backup_resets_chain(
    backup_source,
    incremental_backup,
    admin_id
):
    source_id, _ = backup_source

    backup = service.create_backup(
        admin_id,
        source_id,
        "Новая полная копия",
        backup_type="full"
    )

    assert backup.parent_id is None

    assert len(
        service.get_backup_chain(backup)
    ) == 1


# ==================================================
# Контроль целостности
# ==================================================

def test_verify_valid_backup(
    full_backup,
    admin_id
):
    verified = service.verify_backup(
        admin_id,
        full_backup.id
    )

    assert verified.status == "completed"

    assert verified.is_verified


def test_verify_corrupted_archive(
    app,
    full_backup,
    admin_id
):
    path = archive_path(app, full_backup)

    with path.open("ab") as stream:

        stream.write(b"CORRUPTED")

    with pytest.raises(BackupIntegrityError):

        service.verify_backup(
            admin_id,
            full_backup.id
        )

    db.session.refresh(full_backup)

    assert full_backup.status == "corrupted"

    assert full_backup.verified_at is None


def test_verify_missing_archive(
    app,
    full_backup,
    admin_id
):
    archive_path(app, full_backup).unlink()

    with pytest.raises(BackupIntegrityError):

        service.verify_backup(
            admin_id,
            full_backup.id
        )

    db.session.refresh(full_backup)

    assert not full_backup.is_verified

    assert full_backup.status in (
        "missing",
        "corrupted"
    )


def test_verify_repaired_archive(
    app,
    full_backup,
    admin_id
):
    path = archive_path(app, full_backup)

    original = path.read_bytes()

    path.write_bytes(b"Invalid archive")

    with pytest.raises(BackupIntegrityError):

        service.verify_backup(
            admin_id,
            full_backup.id
        )

    path.write_bytes(original)

    result = service.verify_backup(
        admin_id,
        full_backup.id
    )

    assert result.status == "completed"

    assert result.is_verified


def test_incremental_rejects_corrupted_parent(
    app,
    backup_source,
    full_backup,
    admin_id
):
    source_id, _ = backup_source

    path = archive_path(app, full_backup)

    with path.open("ab") as stream:

        stream.write(b"Invalid")

    with pytest.raises(BackupIntegrityError):

        service.create_backup(
            admin_id,
            source_id,
            "Повреждённая цепочка",
            backup_type="incremental"
        )


# ==================================================
# Восстановление
# ==================================================

def test_restore_full_backup(
    app,
    full_backup,
    backup_source,
    admin_id
):
    _, directory = backup_source

    expected = read_tree(directory)

    restore = service.restore_backup(
        admin_id,
        full_backup.id
    )

    assert restore.status == "completed"

    assert restore.is_verified

    assert restore.restored_files == 4

    assert restore.verified_files == 4

    assert read_tree(
        restore_path(app, restore)
    ) == expected


def test_restore_incremental_backup(
    app,
    incremental_backup,
    backup_source,
    admin_id
):
    _, directory = backup_source

    expected = read_tree(directory)

    restore = service.restore_backup(
        admin_id,
        incremental_backup.id
    )

    assert restore.status == "completed"

    assert restore.is_verified

    assert read_tree(
        restore_path(app, restore)
    ) == expected


def test_restore_deleted_file_excluded(
    app,
    incremental_backup,
    admin_id
):
    restore = service.restore_backup(
        admin_id,
        incremental_backup.id
    )

    directory = restore_path(app, restore)

    assert not (
        directory / "obsolete.txt"
    ).exists()


def test_restore_old_version(
    app,
    full_backup,
    incremental_backup,
    admin_id
):
    restore = service.restore_backup(
        admin_id,
        full_backup.id
    )

    directory = restore_path(app, restore)

    assert (
        directory / "report.txt"
    ).read_bytes() == b"Original report"

    assert (
        directory / "obsolete.txt"
    ).exists()

    assert not (
        directory / "new.txt"
    ).exists()


def test_restore_preserves_originals(
    backup_source,
    incremental_backup,
    admin_id
):
    _, directory = backup_source

    before = read_tree(directory)

    service.restore_backup(
        admin_id,
        incremental_backup.id
    )

    assert read_tree(directory) == before


def test_restore_after_original_removed(
    app,
    backup_source,
    full_backup,
    admin_id
):
    _, directory = backup_source

    expected = read_tree(directory)

    (directory / "report.txt").unlink()

    restore = service.restore_backup(
        admin_id,
        full_backup.id
    )

    assert read_tree(
        restore_path(app, restore)
    ) == expected

    assert not (
        directory / "report.txt"
    ).exists()


def test_repeated_restore_isolated(
    app,
    full_backup,
    admin_id
):
    first = service.restore_backup(
        admin_id,
        full_backup.id
    )

    second = service.restore_backup(
        admin_id,
        full_backup.id
    )

    assert first.id != second.id

    assert first.target_relative_path != (
        second.target_relative_path
    )

    assert read_tree(
        restore_path(app, first)
    ) == read_tree(
        restore_path(app, second)
    )


def test_restore_size(
    full_backup,
    admin_id
):
    restore = service.restore_backup(
        admin_id,
        full_backup.id
    )

    assert restore.restored_size_bytes == (
        full_backup.original_size_bytes
    )


def test_restore_corrupted_backup_rejected(
    app,
    full_backup,
    admin_id
):
    path = archive_path(app, full_backup)

    with path.open("ab") as stream:

        stream.write(b"Corruption")

    with pytest.raises(BackupIntegrityError):

        service.restore_backup(
            admin_id,
            full_backup.id
        )


def test_restore_corrupted_parent_rejected(
    app,
    full_backup,
    incremental_backup,
    admin_id
):
    path = archive_path(app, full_backup)

    with path.open("ab") as stream:

        stream.write(b"Corruption")

    with pytest.raises(BackupIntegrityError):

        service.restore_backup(
            admin_id,
            incremental_backup.id
        )


# ==================================================
# Валидация
# ==================================================

@pytest.mark.parametrize(
    "title",
    [
        "",
        "   ",
        "x" * 151,
        None,
        123
    ]
)
def test_invalid_backup_title(
    backup_source,
    admin_id,
    title
):
    source_id, _ = backup_source

    with pytest.raises(BackupValidationError):

        service.create_backup(
            admin_id,
            source_id,
            title
        )


@pytest.mark.parametrize(
    "backup_type",
    [
        "",
        "unknown",
        "differential",
        None
    ]
)
def test_invalid_backup_type(
    backup_source,
    admin_id,
    backup_type
):
    source_id, _ = backup_source

    with pytest.raises(BackupValidationError):

        service.create_backup(
            admin_id,
            source_id,
            "Тест",
            backup_type=backup_type
        )


def test_invalid_description(
    backup_source,
    admin_id
):
    source_id, _ = backup_source

    with pytest.raises(BackupValidationError):

        service.create_backup(
            admin_id,
            source_id,
            "Тест",
            description="x" * 2001
        )


def test_missing_source(
    app_context,
    admin_id
):
    with pytest.raises(BackupNotFoundError):

        service.create_backup(
            admin_id,
            999999,
            "Несуществующий источник"
        )


def test_inactive_source(
    backup_source,
    admin_id
):
    source_id, _ = backup_source

    source = db.session.get(
        DataSource,
        source_id
    )

    source.is_active = False

    db.session.commit()

    with pytest.raises(BackupValidationError):

        service.create_backup(
            admin_id,
            source_id,
            "Неактивный источник"
        )


# ==================================================
# Разграничение полномочий
# ==================================================

@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "auditor_id",
        "inactive_user_id"
    ]
)
def test_create_backup_permission_denied(
    request,
    backup_source,
    role_fixture
):
    user_id = request.getfixturevalue(
        role_fixture
    )

    source_id, _ = backup_source

    with pytest.raises(BackupPermissionError):

        service.create_backup(
            user_id,
            source_id,
            "Запрещённая операция"
        )


@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "auditor_id"
    ]
)
def test_verify_permission_denied(
    request,
    full_backup,
    role_fixture
):
    user_id = request.getfixturevalue(
        role_fixture
    )

    with pytest.raises(BackupPermissionError):

        service.verify_backup(
            user_id,
            full_backup.id
        )


@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "auditor_id"
    ]
)
def test_restore_permission_denied(
    request,
    full_backup,
    role_fixture
):
    user_id = request.getfixturevalue(
        role_fixture
    )

    with pytest.raises(BackupPermissionError):

        service.restore_backup(
            user_id,
            full_backup.id
        )


@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id"
    ]
)
def test_registry_permission_denied(
    request,
    full_backup,
    role_fixture
):
    user_id = request.getfixturevalue(
        role_fixture
    )

    with pytest.raises(BackupPermissionError):

        service.get_backups(user_id)


def test_auditor_can_read_registry(
    full_backup,
    auditor_id
):
    backups = service.get_backups(
        auditor_id
    )

    assert full_backup.id in {
        item.id for item in backups
    }


def test_auditor_can_read_overview(
    full_backup,
    auditor_id
):
    overview = service.get_backup_overview(
        auditor_id
    )

    assert overview["total_backups"] == 1

    assert overview["verified_backups"] == 1


# ==================================================
# Журналирование
# ==================================================

def test_create_backup_audit(
    full_backup,
    admin_id
):
    log = AuditLog.query.filter_by(
        user_id=admin_id,
        action="backup_create",
        entity_id=full_backup.id,
        status="success"
    ).first()

    assert log is not None


def test_verify_backup_audit(
    full_backup,
    admin_id
):
    service.verify_backup(
        admin_id,
        full_backup.id
    )

    log = AuditLog.query.filter_by(
        user_id=admin_id,
        action="backup_verify",
        entity_id=full_backup.id,
        status="success"
    ).first()

    assert log is not None


def test_failed_verification_audit(
    app,
    full_backup,
    admin_id
):
    path = archive_path(app, full_backup)

    path.write_bytes(b"Broken")

    with pytest.raises(BackupIntegrityError):

        service.verify_backup(
            admin_id,
            full_backup.id
        )

    log = AuditLog.query.filter_by(
        user_id=admin_id,
        action="backup_verify",
        entity_id=full_backup.id,
        status="failed"
    ).first()

    assert log is not None


def test_restore_audit(
    full_backup,
    admin_id
):
    restore = service.restore_backup(
        admin_id,
        full_backup.id
    )

    log = AuditLog.query.filter_by(
        user_id=admin_id,
        action="backup_restore",
        entity_type="backup_restore",
        entity_id=restore.id,
        status="success"
    ).first()

    assert log is not None


# ==================================================
# Сводные показатели
# ==================================================

def test_backup_overview(
    full_backup,
    incremental_backup,
    admin_id
):
    service.restore_backup(
        admin_id,
        incremental_backup.id
    )

    overview = service.get_backup_overview(
        admin_id
    )

    assert overview["total_backups"] == 2

    assert overview["full_backups"] == 1

    assert overview["incremental_backups"] == 1

    assert overview["completed_backups"] == 2

    assert overview["verified_backups"] == 2

    assert overview["problem_backups"] == 0

    assert overview["total_restores"] == 1

    assert overview["completed_restores"] == 1

    assert overview["verified_restores"] == 1


# ==================================================
# HTTP-маршруты
# ==================================================

@pytest.mark.parametrize(
    "endpoint",
    [
        "backups.index",
        "backups.registry",
        "backups.create",
        "backups.restores"
    ]
)
def test_admin_backup_pages(
    app,
    client,
    login_as,
    admin_id,
    endpoint
):
    login_as(admin_id)

    with app.test_request_context():

        url = url_for(endpoint)

    response = client.get(url)

    assert response.status_code == 200


@pytest.mark.parametrize(
    "endpoint",
    [
        "backups.index",
        "backups.registry",
        "backups.restores"
    ]
)
def test_auditor_backup_pages(
    app,
    client,
    login_as,
    auditor_id,
    endpoint
):
    login_as(auditor_id)

    with app.test_request_context():

        url = url_for(endpoint)

    response = client.get(url)

    assert response.status_code == 200


@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id"
    ]
)
def test_backup_pages_forbidden(
    request,
    client,
    login_as,
    role_fixture
):
    user_id = request.getfixturevalue(
        role_fixture
    )

    login_as(user_id)

    response = client.get("/backups/")

    assert response.status_code == 403


def test_auditor_create_page_forbidden(
    client,
    login_as,
    auditor_id
):
    login_as(auditor_id)

    response = client.get(
        "/backups/create"
    )

    assert response.status_code == 403


def test_anonymous_backup_access(
    client
):
    response = client.get(
        "/backups/"
    )

    assert response.status_code == 302


@pytest.mark.parametrize(
    "role_fixture, visible",
    [
        ("admin_id", True),
        ("auditor_id", True),
        ("owner_id", False),
        ("steward_id", False)
    ]
)
def test_backup_navigation_visibility(
    request,
    client,
    login_as,
    role_fixture,
    visible
):
    user_id = request.getfixturevalue(
        role_fixture
    )

    login_as(user_id)

    response = client.get("/")

    assert response.status_code == 200

    html = response.get_data(
        as_text=True
    )

    assert (
        'href="/backups/"' in html
    ) == visible


def test_backup_detail_page(
    client,
    login_as,
    admin_id,
    full_backup
):
    backup_id = full_backup.id

    login_as(admin_id)

    response = client.get(
        f"/backups/{backup_id}"
    )

    assert response.status_code == 200


def test_restore_detail_page(
    client,
    login_as,
    admin_id,
    full_backup
):
    restore = service.restore_backup(
        admin_id,
        full_backup.id
    )

    restore_id = restore.id

    login_as(admin_id)

    response = client.get(
        f"/backups/restores/{restore_id}"
    )

    assert response.status_code == 200


def test_verify_requires_post(
    client,
    login_as,
    admin_id,
    full_backup
):
    backup_id = full_backup.id

    login_as(admin_id)

    response = client.get(
        f"/backups/{backup_id}/verify"
    )

    assert response.status_code == 405


def test_restore_requires_post(
    client,
    login_as,
    admin_id,
    full_backup
):
    backup_id = full_backup.id

    login_as(admin_id)

    response = client.get(
        f"/backups/{backup_id}/restore"
    )

    assert response.status_code == 405


@pytest.mark.parametrize(
    "operation",
    [
        "verify",
        "restore"
    ]
)
def test_auditor_post_forbidden(
    client,
    login_as,
    auditor_id,
    full_backup,
    operation
):
    backup_id = full_backup.id

    login_as(auditor_id)

    response = client.post(
        f"/backups/{backup_id}/{operation}"
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "operation",
    [
        "verify",
        "restore"
    ]
)
def test_backup_post_requires_csrf(
    app,
    client,
    login_as,
    admin_id,
    full_backup,
    operation
):
    backup_id = full_backup.id

    login_as(admin_id)

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        f"/backups/{backup_id}/{operation}"
    )

    assert response.status_code == 400
import hashlib
import json
import os
import shutil
import stat
import time
import zipfile

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from flask import current_app

from app.extensions import db

from app.models import (
    User,
    DataSource,
    AuditLog,
    Backup,
    BackupFile,
    BackupRestore,
)

from app.services.lifecycle.filesystem import (
    get_source_directory,
    validate_relative_path,
    validate_directory,
    validate_regular_file,
    calculate_file_fingerprint,
    ensure_inside_directory,
    create_safe_directory,
    get_stat_signature,
    is_reparse_point,
)

from app.services.backups.constants import (
    BACKUP_READ_ROLES,
    BACKUP_MANAGEMENT_ROLES,
    MAX_TITLE_LENGTH,
    MAX_DESCRIPTION_LENGTH,
    MAX_CHAIN_LENGTH,
    BUFFER_SIZE,
)

from app.services.backups.exceptions import (
    BackupError,
    BackupPermissionError,
    BackupNotFoundError,
    BackupValidationError,
    BackupIntegrityError,
    BackupFilesystemError,
    BackupConflictError,
)
from tempfile import TemporaryFile
from app.utils.stream_encryption import encrypt_stream
from app.utils.protected_archive import open_protected_archive


# ==================================================
# Общие функции
# ==================================================

def utc_now():
    return datetime.now(timezone.utc)


def require_user(user_id, roles):
    user = db.session.get(User, user_id)

    if (
        user is None
        or not user.is_active
        or not any(user.has_role(role) for role in roles)
    ):
        raise BackupPermissionError(
            "Недостаточно полномочий."
        )

    return user


def get_source(source_id):
    source = db.session.get(DataSource, source_id)

    if source is None:
        raise BackupNotFoundError(
            "Источник данных не найден."
        )

    if not source.is_active:
        raise BackupValidationError(
            "Источник данных отключён."
        )

    return source


def get_backup_root():
    root = Path(current_app.config["BACKUP_DIR"])

    validate_directory(root.parent)

    root.mkdir(exist_ok=True)

    return validate_directory(root)


def get_backup_record(backup_id):
    backup = db.session.get(Backup, backup_id)

    if backup is None:
        raise BackupNotFoundError(
            "Резервная копия не найдена."
        )

    return backup


def add_audit(
    user_id,
    action,
    entity_id=None,
    details=None,
    status="success",
    entity_type="backup"
):
    log = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=json.dumps(
            details or {},
            ensure_ascii=False,
            default=str
        ),
        status=status
    )

    db.session.add(log)


def validate_backup_parameters(
    title,
    description,
    backup_type
):
    if not isinstance(title, str):
        raise BackupValidationError(
            "Укажите название резервной копии."
        )

    title = title.strip()

    if not title or len(title) > MAX_TITLE_LENGTH:
        raise BackupValidationError(
            "Некорректное название резервной копии."
        )

    if description is not None:
        if not isinstance(description, str):
            raise BackupValidationError(
                "Некорректное описание."
            )

        description = description.strip()

        if len(description) > MAX_DESCRIPTION_LENGTH:
            raise BackupValidationError(
                "Описание слишком длинное."
            )

    if backup_type not in ("full", "incremental"):
        raise BackupValidationError(
            "Неизвестный тип резервного копирования."
        )

    return title, description


# ==================================================
# Сканирование физических файлов
# ==================================================

def scan_source_files(source_directory):
    source_directory = validate_directory(
        source_directory
    )

    result = {}
    pending = [source_directory]

    while pending:
        directory = validate_directory(
            pending.pop()
        )

        with os.scandir(directory) as entries:
            for entry in entries:
                path = Path(entry.path)

                file_stat = path.lstat()

                if (
                    stat.S_ISLNK(file_stat.st_mode)
                    or is_reparse_point(file_stat)
                ):
                    raise BackupFilesystemError(
                        "Обнаружена символическая ссылка "
                        "или точка перенаправления."
                    )

                if stat.S_ISDIR(file_stat.st_mode):
                    pending.append(path)
                    continue

                validate_regular_file(path)

                relative_path = path.relative_to(
                    source_directory
                ).as_posix()

                validate_relative_path(relative_path)

                fingerprint = calculate_file_fingerprint(
                    path
                )

                result[relative_path] = {
                    "path": path,
                    "name": path.name,
                    "size_bytes": fingerprint.size_bytes,
                    "checksum": fingerprint.checksum,
                    "modified_ns": fingerprint.modified_ns,
                    "fingerprint": fingerprint,
                }

    return dict(sorted(result.items()))


# ==================================================
# Цепочки резервных копий
# ==================================================

def get_backup_chain(backup):
    chain = []
    visited = set()

    current = backup

    while current is not None:
        if current.id in visited:
            raise BackupIntegrityError(
                "Обнаружен цикл резервных копий."
            )

        if len(chain) >= MAX_CHAIN_LENGTH:
            raise BackupIntegrityError(
                "Превышена допустимая длина цепочки."
            )

        if (
            current.source_id != backup.source_id
            or current.source_relative_path
            != backup.source_relative_path
        ):
            raise BackupIntegrityError(
                "Цепочка содержит копии разных источников."
            )

        visited.add(current.id)
        chain.append(current)

        if current.backup_type == "full":
            if current.parent_id is not None:
                raise BackupIntegrityError(
                    "Некорректная полная копия."
                )

            break

        if current.parent_id is None:
            raise BackupIntegrityError(
                "Отсутствует родительская копия."
            )

        current = db.session.get(
            Backup,
            current.parent_id
        )

    if not chain or chain[-1].backup_type != "full":
        raise BackupIntegrityError(
            "Полная резервная копия не найдена."
        )

    return list(reversed(chain))


def build_snapshot(backup):
    snapshot = {}

    for item in get_backup_chain(backup):
        for file in item.files:
            if file.operation == "deleted":
                snapshot.pop(
                    file.relative_path,
                    None
                )
            else:
                snapshot[file.relative_path] = {
                    "name": file.name,
                    "size_bytes": file.size_bytes,
                    "checksum": file.checksum,
                    "modified_ns": file.modified_ns,
                    "backup_id": item.id,
                }

    return snapshot


def get_latest_backup(source):
    return (
        Backup.query
        .filter_by(
            source_id=source.id,
            source_relative_path=source.relative_path
        )
        .filter(
            Backup.status.in_(
                ["completed", "corrupted", "missing"]
            )
        )
        .order_by(Backup.id.desc())
        .first()
    )


# ==================================================
# Контроль целостности
# ==================================================

def get_archive_path(backup):
    if not backup.archive_relative_path:
        raise BackupIntegrityError(
            "Путь к архиву отсутствует."
        )

    root = get_backup_root()

    relative_path = validate_relative_path(
        backup.archive_relative_path
    )

    return ensure_inside_directory(
        root / relative_path,
        root
    )


def _verify_archive(backup):
    path = get_archive_path(backup)

    fingerprint = calculate_file_fingerprint(path)

    if (
        fingerprint.checksum != backup.archive_checksum
        or fingerprint.size_bytes
        != backup.archive_size_bytes
    ):
        raise BackupIntegrityError(
            "Контрольная сумма или размер "
            "резервной копии не совпадает."
        )

    expected = {
        file.relative_path: file
        for file in backup.files
        if file.operation != "deleted"
    }

    with open_protected_archive(path) as archive:
        members = archive.infolist()

        names = [member.filename for member in members]

        if (
            len(names) != len(set(names))
            or set(names) != set(expected)
        ):
            raise BackupIntegrityError(
                "Состав архива не соответствует реестру."
            )

        for member in members:
            validate_relative_path(member.filename)

            file = expected[member.filename]

            if member.is_dir():
                raise BackupIntegrityError(
                    "Некорректный элемент архива."
                )

            if member.file_size != file.size_bytes:
                raise BackupIntegrityError(
                    "Размер файла в архиве не совпадает."
                )

            checksum = hashlib.sha256()
            total_bytes = 0

            with archive.open(member, "r") as stream:
                while True:
                    chunk = stream.read(BUFFER_SIZE)

                    if not chunk:
                        break

                    total_bytes += len(chunk)

                    if total_bytes > file.size_bytes:
                        raise BackupIntegrityError(
                            "Превышен ожидаемый размер файла."
                        )

                    checksum.update(chunk)

            if (
                total_bytes != file.size_bytes
                or checksum.hexdigest() != file.checksum
            ):
                raise BackupIntegrityError(
                    "Нарушена целостность файла в архиве."
                )

    if calculate_file_fingerprint(path) != fingerprint:
        raise BackupIntegrityError(
            "Архив изменился во время проверки."
        )

    return True


def verify_archive(backup):
    try:
        return _verify_archive(backup)

    except BackupError:
        raise

    except Exception as error:
        current_app.logger.exception(
            "Archive verification error"
        )

        raise BackupIntegrityError(
            "Archive is unavailable or damaged."
        ) from error


def get_failed_verification_status(backup):
    try:
        path = get_archive_path(backup)

        try:
            path.lstat()
        except FileNotFoundError:
            return "missing"

    except Exception:
        current_app.logger.exception(
            "Unable to determine archive status"
        )

    return "corrupted"


def verify_backup(user_id, backup_id):
    require_user(
        user_id,
        BACKUP_MANAGEMENT_ROLES
    )

    backup = get_backup_record(backup_id)

    if backup.status not in (
        "completed",
        "corrupted",
        "missing"
    ):
        raise BackupConflictError(
            "Копия недоступна для проверки."
        )

    try:
        verify_archive(backup)

        backup.status = "completed"
        backup.verified_at = utc_now()
        backup.error_message = None

        add_audit(
            user_id,
            "backup_verify",
            backup.id
        )

        db.session.commit()

        return backup

    except Exception as error:
        db.session.rollback()

        backup = get_backup_record(backup_id)

        backup.status = get_failed_verification_status(
            backup
        )
        backup.verified_at = None
        backup.error_message = (
            "Проверка целостности не пройдена."
        )

        add_audit(
            user_id,
            "backup_verify",
            backup.id,
            status="failed"
        )

        db.session.commit()

        current_app.logger.exception(
            "Backup verification failed"
        )

        raise BackupIntegrityError(
            "Проверка резервной копии не пройдена."
        ) from error


# ==================================================
# Запись файла в архив
# ==================================================

def write_file_to_archive(
    archive,
    relative_path,
    metadata
):
    path = metadata["path"]

    expected = metadata["fingerprint"]

    before = validate_regular_file(path)

    checksum = hashlib.sha256()
    total_bytes = 0

    with path.open("rb") as source:
        opened = os.fstat(source.fileno())

        if (
            get_stat_signature(opened)
            != get_stat_signature(before)
        ):
            raise BackupConflictError(
                "Файл изменился перед копированием."
            )

        with archive.open(
            relative_path,
            "w",
            force_zip64=True
        ) as target:

            while True:
                chunk = source.read(BUFFER_SIZE)

                if not chunk:
                    break

                target.write(chunk)
                checksum.update(chunk)
                total_bytes += len(chunk)

        after_read = os.fstat(source.fileno())

    after = validate_regular_file(path)

    if (
        get_stat_signature(before)
        != get_stat_signature(after_read)
        or get_stat_signature(before)
        != get_stat_signature(after)
        or total_bytes != expected.size_bytes
        or checksum.hexdigest() != expected.checksum
        or before.st_dev != expected.device
        or before.st_ino != expected.inode
        or before.st_mtime_ns != expected.modified_ns
    ):
        raise BackupConflictError(
            "Исходный файл изменился во время копирования."
        )


# ==================================================
# Создание резервной копии
# ==================================================

def cleanup_operation_directory(directory):
    if directory is None:
        return

    try:
        validate_directory(directory)

        shutil.rmtree(directory)

    except Exception:
        current_app.logger.exception(
            "Operation directory cleanup failed"
        )


def create_backup(
    user_id,
    source_id,
    title,
    backup_type="full",
    description=None
):
    require_user(
        user_id,
        BACKUP_MANAGEMENT_ROLES
    )

    title, description = validate_backup_parameters(
        title,
        description,
        backup_type
    )

    source = get_source(source_id)

    source_directory = get_source_directory(
        source.relative_path
    )

    root = get_backup_root()

    if (
        root == source_directory
        or root.is_relative_to(source_directory)
        or source_directory.is_relative_to(root)
    ):
        raise BackupValidationError(
            "Каталоги источника и резервных копий "
            "не должны пересекаться."
        )

    parent = None
    previous_snapshot = {}

    if backup_type == "incremental":
        parent = get_latest_backup(source)

        if parent is None:
            raise BackupValidationError(
                "Сначала создайте полную резервную копию."
            )

        chain = get_backup_chain(parent)

        if len(chain) >= MAX_CHAIN_LENGTH:
            raise BackupValidationError(
                "Необходимо создать новую полную копию."
            )

        for item in chain:
            if item.status != "completed":
                raise BackupIntegrityError(
                    "Предыдущая копия недоступна."
                )

            verify_archive(item)

        previous_snapshot = build_snapshot(parent)

    started = time.perf_counter()

    backup = Backup(
        source_id=source.id,
        source_name=source.name,
        source_relative_path=source.relative_path,
        parent_id=parent.id if parent else None,
        title=title,
        description=description,
        backup_type=backup_type,
        status="creating",
        created_by_id=user_id
    )

    db.session.add(backup)
    db.session.commit()

    backup_id = backup.id

    temporary_path = None
    created_directory = None

    try:
        current_files = scan_source_files(
            source_directory
        )

        changes = {}

        for relative_path, metadata in current_files.items():
            previous = previous_snapshot.get(
                relative_path
            )

            if previous is None:
                changes[relative_path] = "added"

            elif (
                previous["checksum"] != metadata["checksum"]
                or previous["size_bytes"] != metadata["size_bytes"]
                or previous["modified_ns"] != metadata["modified_ns"]
            ):
                changes[relative_path] = "modified"

        deleted = set(previous_snapshot) - set(current_files)

        directory = create_safe_directory(
            root,
            f"copies/source_{source.id}"
        )

        target_directory = directory / f"backup_{backup_id}"

        target_directory.mkdir(exist_ok=False)
        created_directory = target_directory

        validate_directory(target_directory)

        archive_path = target_directory / "data.zip.enc"

        required_bytes = sum(
            current_files[name]["size_bytes"]
            for name in changes
        )

        reserve_bytes = (
            required_bytes * 2
            + required_bytes // 50
            + len(changes) * 8192
            + 16 * 1024 * 1024
        )

        if shutil.disk_usage(target_directory).free < reserve_bytes:
            raise BackupFilesystemError(
                "Insufficient disk space for encrypted backup."
            )

        with TemporaryFile(
            mode="w+b",
            dir=target_directory,
        ) as output:

            with zipfile.ZipFile(
                output,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
                allowZip64=True
            ) as archive:

                for relative_path, operation in changes.items():
                    metadata = current_files[relative_path]

                    write_file_to_archive(
                        archive,
                        relative_path,
                        metadata
                    )

                    db.session.add(
                        BackupFile(
                            backup_id=backup_id,
                            relative_path=relative_path,
                            name=metadata["name"],
                            operation=operation,
                            size_bytes=metadata["size_bytes"],
                            checksum=metadata["checksum"],
                            modified_ns=metadata["modified_ns"]
                        )
                    )

            output.seek(0)

            with archive_path.open("xb") as encrypted:
                encrypt_stream(output, encrypted)
                encrypted.flush()
                os.fsync(encrypted.fileno())

        for relative_path in sorted(deleted):
            db.session.add(
                BackupFile(
                    backup_id=backup_id,
                    relative_path=relative_path,
                    name=Path(relative_path).name,
                    operation="deleted",
                    size_bytes=0
                )
            )

        # Повторная проверка состояния источника.

        final_files = scan_source_files(
            source_directory
        )

        if (
            set(current_files) != set(final_files)
            or any(
                current_files[path]["fingerprint"]
                != final_files[path]["fingerprint"]
                for path in current_files
            )
        ):
            raise BackupConflictError(
                "Источник изменился во время "
                "резервного копирования."
            )

        fingerprint = calculate_file_fingerprint(
            archive_path
        )

        backup.archive_relative_path = (
            archive_path.relative_to(root).as_posix()
        )

        backup.archive_checksum = fingerprint.checksum
        backup.archive_size_bytes = fingerprint.size_bytes

        backup.total_files = len(current_files)
        backup.copied_files = len(changes)
        backup.deleted_files = len(deleted)

        backup.original_size_bytes = sum(
            file["size_bytes"]
            for file in current_files.values()
        )

        db.session.flush()
        db.session.expire(backup, ["files"])

        verify_archive(backup)

        backup.status = "completed"
        backup.verified_at = utc_now()
        backup.completed_at = utc_now()

        backup.duration_seconds = (
            time.perf_counter() - started
        )

        add_audit(
            user_id,
            "backup_create",
            backup_id,
            details={
                "backup_type": backup_type,
                "total_files": backup.total_files,
                "copied_files": backup.copied_files,
                "deleted_files": backup.deleted_files,
                "archive_size_bytes": backup.archive_size_bytes
            }
        )

        db.session.commit()

        return backup

    except Exception as error:
        db.session.rollback()

        cleanup_operation_directory(
            created_directory
        )

        backup = get_backup_record(backup_id)

        backup.status = "failed"
        backup.completed_at = utc_now()
        backup.error_message = (
            "Не удалось создать резервную копию."
        )

        backup.duration_seconds = (
            time.perf_counter() - started
        )

        add_audit(
            user_id,
            "backup_create",
            backup_id,
            status="failed"
        )

        db.session.commit()

        current_app.logger.exception(
            "Backup creation failed"
        )

        raise BackupError(
            "Создание резервной копии завершилось ошибкой."
        ) from error


# ==================================================
# Восстановление данных
# ==================================================

def restore_backup(user_id, backup_id):
    require_user(
        user_id,
        BACKUP_MANAGEMENT_ROLES
    )

    backup = get_backup_record(backup_id)

    chain = get_backup_chain(backup)

    for item in chain:
        if item.status != "completed":
            raise BackupIntegrityError(
                "Цепочка содержит недоступную копию."
            )

        verify_archive(item)

    snapshot = build_snapshot(backup)

    started = time.perf_counter()

    restore = BackupRestore(
        backup_id=backup.id,
        restored_by_id=user_id,
        status="restoring"
    )

    db.session.add(restore)
    db.session.commit()

    restore_id = restore.id
    created_directory = None

    try:
        root = get_backup_root()

        restored_root = create_safe_directory(
            root,
            "restored"
        )

        target_directory = (
            restored_root / f"restore_{restore_id}"
        )

        target_directory.mkdir(exist_ok=False)
        created_directory = target_directory

        validate_directory(target_directory)

        restore.target_relative_path = (
            target_directory.relative_to(root).as_posix()
        )

        expected_size = sum(
            item["size_bytes"]
            for item in snapshot.values()
        )

        if shutil.disk_usage(target_directory).free < expected_size:
            raise BackupFilesystemError(
                "Недостаточно свободного места."
            )

        restored_files = 0
        restored_bytes = 0

        for relative_path, metadata in sorted(snapshot.items()):
            safe_relative_path = validate_relative_path(
                relative_path
            )

            destination = ensure_inside_directory(
                target_directory / safe_relative_path,
                target_directory
            )

            if safe_relative_path.parent != Path("."):
                create_safe_directory(
                    target_directory,
                    safe_relative_path.parent
                )

            source_backup = get_backup_record(
                metadata["backup_id"]
            )

            archive_path = get_archive_path(
                source_backup
            )

            validate_regular_file(archive_path)

            checksum = hashlib.sha256()
            total_bytes = 0

            with open_protected_archive(archive_path) as archive:

                with archive.open(
                    relative_path,
                    "r"
                ) as source:

                    with destination.open("xb") as target:

                        while True:
                            chunk = source.read(BUFFER_SIZE)

                            if not chunk:
                                break

                            total_bytes += len(chunk)

                            if total_bytes > metadata["size_bytes"]:
                                raise BackupIntegrityError(
                                    "Превышен ожидаемый размер."
                                )

                            target.write(chunk)
                            checksum.update(chunk)

            if (
                total_bytes != metadata["size_bytes"]
                or checksum.hexdigest() != metadata["checksum"]
            ):
                raise BackupIntegrityError(
                    "Контрольная сумма восстановленного "
                    "файла не совпадает."
                )

            if metadata["modified_ns"] is not None:
                os.utime(
                    destination,
                    ns=(
                        metadata["modified_ns"],
                        metadata["modified_ns"]
                    )
                )

            restored_files += 1
            restored_bytes += total_bytes

        # Независимая повторная проверка результата.

        restored_snapshot = scan_source_files(
            target_directory
        )

        if set(restored_snapshot) != set(snapshot):
            raise BackupIntegrityError(
                "Состав восстановленных данных не совпадает."
            )

        for relative_path, metadata in snapshot.items():
            actual = restored_snapshot[relative_path]

            if (
                actual["checksum"] != metadata["checksum"]
                or actual["size_bytes"] != metadata["size_bytes"]
            ):
                raise BackupIntegrityError(
                    "Восстановленные данные повреждены."
                )

        restore.restored_files = restored_files
        restore.verified_files = len(restored_snapshot)
        restore.restored_size_bytes = restored_bytes

        restore.status = "completed"
        restore.completed_at = utc_now()

        restore.duration_seconds = (
            time.perf_counter() - started
        )

        add_audit(
            user_id,
            "backup_restore",
            restore.id,
            entity_type="backup_restore",
            details={
                "backup_id": backup_id,
                "restored_files": restored_files,
                "verified_files": restore.verified_files,
                "restored_size_bytes": restored_bytes
            }
        )

        db.session.commit()

        return restore

    except Exception as error:
        db.session.rollback()

        cleanup_operation_directory(
            created_directory
        )

        restore = db.session.get(
            BackupRestore,
            restore_id
        )

        restore.status = "failed"
        restore.completed_at = utc_now()

        restore.error_message = (
            "Восстановление не завершено. "
            "Полученные данные нельзя считать проверенными."
        )

        restore.duration_seconds = (
            time.perf_counter() - started
        )

        add_audit(
            user_id,
            "backup_restore",
            restore_id,
            entity_type="backup_restore",
            status="failed"
        )

        db.session.commit()

        current_app.logger.exception(
            "Backup restoration failed"
        )

        raise BackupError(
            "Не удалось восстановить резервную копию."
        ) from error


# ==================================================
# Получение данных для интерфейса
# ==================================================

def get_backups(user_id, source_id=None):
    require_user(
        user_id,
        BACKUP_READ_ROLES
    )

    query = Backup.query

    if source_id is not None:
        query = query.filter_by(
            source_id=source_id
        )

    return query.order_by(
        Backup.id.desc()
    ).all()


def get_restores(user_id):
    require_user(
        user_id,
        BACKUP_READ_ROLES
    )

    return BackupRestore.query.order_by(
        BackupRestore.id.desc()
    ).all()


def get_backup_overview(user_id):
    backups = get_backups(user_id)
    restores = get_restores(user_id)

    completed = [
        backup
        for backup in backups
        if backup.status == "completed"
    ]

    return {
        "total_backups": len(backups),

        "full_backups": sum(
            backup.is_full
            for backup in backups
        ),

        "incremental_backups": sum(
            backup.is_incremental
            for backup in backups
        ),

        "completed_backups": len(completed),

        "verified_backups": sum(
            backup.is_verified
            for backup in backups
        ),

        "problem_backups": sum(
            backup.status in (
                "failed",
                "corrupted",
                "missing"
            )
            for backup in backups
        ),

        "archive_size_bytes": sum(
            backup.archive_size_bytes
            for backup in completed
        ),

        "total_restores": len(restores),

        "completed_restores": sum(
            restore.status == "completed"
            for restore in restores
        ),

        "verified_restores": sum(
            restore.is_verified
            for restore in restores
        ),

        "latest_backups": backups[:5],

        "latest_restores": restores[:5],
    }
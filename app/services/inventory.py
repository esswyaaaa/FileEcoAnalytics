
import hashlib
import os
import stat
import time

from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

import win32security

from flask import current_app
from pymongo.errors import PyMongoError
from sqlalchemy import select

from app.extensions import db
from app.models import DataSource, FileObject, AuditLog
from app.mongo import get_mongo_db

from app.services.versions import register_file_version


class InventoryError(Exception):
    """Ошибка инвентаризации файловой системы."""


def utc_now():
    """Текущее время UTC."""

    return datetime.now(timezone.utc)


def timestamp_to_datetime(timestamp):
    """Преобразование системного времени в UTC."""

    return datetime.fromtimestamp(
        timestamp,
        tz=timezone.utc
    )


def get_sources_root():
    """Корневая директория источников данных."""

    root = (
        Path(current_app.root_path).parent
        / "data_sources"
    )

    root.mkdir(parents=True, exist_ok=True)

    return root.resolve()


def is_unsafe_path(path):
    """Проверка ссылок и точек повторной обработки."""

    info = path.lstat()

    attributes = getattr(
        info,
        "st_file_attributes",
        0
    )

    return (
        path.is_symlink()
        or bool(
            attributes
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
    )


def resolve_source_path(relative_path):
    """Безопасное определение пути источника."""

    root = get_sources_root()
    relative = Path(relative_path)

    if (
        relative.anchor
        or ".." in relative.parts
        or not relative.parts
    ):
        raise InventoryError(
            "Указан недопустимый путь к источнику."
        )

    candidate = root

    try:

        for part in relative.parts:

            candidate = candidate / part

            if is_unsafe_path(candidate):
                raise InventoryError(
                    "Использование ссылок запрещено."
                )

        candidate = candidate.resolve(strict=True)

        if (
            candidate == root
            or not candidate.is_relative_to(root)
        ):
            raise InventoryError(
                "Источник находится вне разрешённой "
                "директории."
            )

        if not candidate.is_dir():
            raise InventoryError(
                "Источник должен быть каталогом."
            )

    except OSError as error:

        raise InventoryError(
            "Каталог не существует или недоступен."
        ) from error

    return candidate


def normalize_path(relative_path):
    """Нормализация пути для сравнения в Windows."""

    return PureWindowsPath(relative_path)


def calculate_checksum(file_path):
    """Вычисление контрольной суммы SHA-256."""

    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:

        while chunk := file.read(1024 * 1024):

            sha256.update(chunk)

    return sha256.hexdigest()


def get_file_owner(path):
    """Получение владельца объекта Windows."""

    try:

        security = win32security.GetFileSecurity(
            str(path),
            win32security.OWNER_SECURITY_INFORMATION
        )

        owner_sid = security.GetSecurityDescriptorOwner()

        try:

            name, domain, account_type = (
                win32security.LookupAccountSid(
                    None,
                    owner_sid
                )
            )

            if domain:
                return f"{domain}\\{name}"

            return name

        except Exception:

            return win32security.ConvertSidToStringSid(
                owner_sid
            )

    except Exception:

        return None


def collect_metadata(path, source_path, scanned_at):
    """Сбор метаданных отдельного объекта."""

    if is_unsafe_path(path):
        return None

    info = path.stat()

    if stat.S_ISDIR(info.st_mode):

        object_type = "directory"

    elif stat.S_ISREG(info.st_mode):

        object_type = "file"

    else:

        return None

    is_file = object_type == "file"

    creation_time = getattr(
        info,
        "st_birthtime",
        info.st_ctime
    )

    checksum = None

    if is_file:

        checksum = calculate_checksum(path)

        updated_info = path.stat()

        if (
            updated_info.st_size != info.st_size
            or updated_info.st_mtime_ns != info.st_mtime_ns
        ):
            raise InventoryError(
                "Файл изменился во время сканирования. "
                "Повторите операцию."
            )

    return {
        "name": path.name,

        "relative_path": (
            path.relative_to(source_path).as_posix()
        ),

        "object_type": object_type,

        "extension": (
            path.suffix.lower()
            if is_file else None
        ),

        "size_bytes": (
            info.st_size if is_file else 0
        ),

        "owner_name": get_file_owner(path),

        "created_at": timestamp_to_datetime(
            creation_time
        ),

        "modified_at": timestamp_to_datetime(
            info.st_mtime
        ),

        "accessed_at": timestamp_to_datetime(
            info.st_atime
        ),

        "checksum": checksum,

        "scanned_at": scanned_at,

        "is_present": True,

        "origin": "automatic",
    }


def scan_directory(source_path):
    """Рекурсивное сканирование каталога."""

    scanned_at = utc_now()
    started = time.perf_counter()

    records = []
    skipped_count = 0

    def walk(directory):

        nonlocal skipped_count

        total_size = 0

        for path in directory.iterdir():

            metadata = collect_metadata(
                path,
                source_path,
                scanned_at
            )

            if metadata is None:

                skipped_count += 1

                continue

            if metadata["object_type"] == "directory":

                metadata["size_bytes"] = walk(path)

            total_size += metadata["size_bytes"]

            records.append(metadata)

        return total_size

    try:

        total_size = walk(source_path)

    except OSError as error:

        raise InventoryError(
            "Не удалось прочитать один из объектов. "
            "Проверьте доступность файлов и каталогов."
        ) from error

    files_count = sum(
        item["object_type"] == "file"
        for item in records
    )

    directories_count = sum(
        item["object_type"] == "directory"
        for item in records
    )

    return {
        "records": records,

        "scanned_at": scanned_at,

        "files_count": files_count,

        "directories_count": directories_count,

        "objects_count": len(records),

        "total_size_bytes": total_size,

        "skipped_count": skipped_count,

        "unknown_owners_count": sum(
            item["owner_name"] is None
            for item in records
        ),

        "duration_seconds": (
            time.perf_counter() - started
        ),
    }


def save_inventory_snapshot(
    source_id,
    user_id,
    result
):
    """Сохранение исторического снимка в MongoDB."""

    mongo_db = get_mongo_db()

    snapshot = {
        "source_id": source_id,

        "user_id": user_id,

        "scanned_at": result["scanned_at"],

        "files_count": result["files_count"],

        "directories_count": result["directories_count"],

        "objects_count": result["objects_count"],

        "total_size_bytes": result["total_size_bytes"],

        "skipped_count": result["skipped_count"],

        "unknown_owners_count": result[
            "unknown_owners_count"
        ],

        "duration_seconds": result["duration_seconds"],

        "new_objects": result["new_objects"],

        "updated_objects": result["updated_objects"],

        "missing_objects": result["missing_objects"],

        "confirmed_objects": result["confirmed_objects"],

        "initial_versions": result["initial_versions"],

        "changed_versions": result["changed_versions"],

        "registered_versions": result[
            "registered_versions"
        ],
    }

    mongo_db.inventory_snapshots.insert_one(snapshot)


def inventory_source(source_id, user_id):
    """Инвентаризация зарегистрированного источника."""

    source = db.session.get(DataSource, source_id)

    if source is None:

        raise InventoryError(
            "Источник данных не найден."
        )

    if not source.is_active:

        raise InventoryError(
            "Источник данных отключён."
        )

    source_path = resolve_source_path(
        source.relative_path
    )

    result = scan_directory(source_path)

    existing_objects = db.session.scalars(
        select(FileObject).where(
            FileObject.source_id == source_id
        )
    ).all()

    # Формирование словаря существующих объектов
    # с учётом особенностей путей Windows.

    existing_by_path = {}

    for item in existing_objects:

        path_key = normalize_path(
            item.relative_path
        )

        if path_key in existing_by_path:

            raise InventoryError(
                "В базе данных обнаружены "
                "конфликтующие пути объектов."
            )

        existing_by_path[path_key] = item

    # Проверка конфликтующих путей
    # среди обнаруженных объектов.

    discovered_paths = set()

    for metadata in result["records"]:

        path_key = normalize_path(
            metadata["relative_path"]
        )

        if path_key in discovered_paths:

            raise InventoryError(
                "Обнаружены объекты с конфликтующими "
                "путями. Проверьте структуру каталога."
            )

        discovered_paths.add(path_key)

    new_objects = 0
    updated_objects = 0
    missing_objects = 0
    confirmed_objects = 0

    # Счётчики истории версий.

    initial_versions = 0
    changed_versions = 0

    comparable_fields = (
        "name",
        "relative_path",
        "object_type",
        "extension",
        "size_bytes",
        "owner_name",
        "created_at",
        "modified_at",
        "accessed_at",
        "checksum",
        "is_present",
        "origin",
    )

    def normalize(value):

        if isinstance(value, datetime):

            if value.tzinfo is None:

                return value.replace(
                    tzinfo=timezone.utc
                )

        return value

    def track_version(file_object):
        """Регистрация версии и обновление счётчиков."""

        nonlocal initial_versions
        nonlocal changed_versions

        version = register_file_version(
            file_object=file_object,
            user_id=user_id,
            detected_at=result["scanned_at"]
        )

        if version is None:
            return

        if version.version_number == 1:

            initial_versions += 1

        else:

            changed_versions += 1

    try:

        # Сохранение известных состояний файлов
        # до обновления их метаданных.
        #
        # Это позволяет начать ведение истории
        # для ранее проинвентаризированных объектов.
        #
        # Ручные записи, каталоги и отсутствующие
        # объекты исключаются сервисом версий.

        for existing in existing_objects:

            track_version(existing)

        for metadata in result["records"]:

            relative_path = metadata["relative_path"]

            path_key = normalize_path(
                relative_path
            )

            existing = existing_by_path.get(
                path_key
            )

            if existing is None:

                file_object = FileObject(
                    source_id=source_id,
                    **metadata
                )

                db.session.add(file_object)

                new_objects += 1

                # Регистрация первой версии
                # нового обнаруженного файла.

                track_version(file_object)

            else:

                was_manual = existing.is_manual

                changed = any(
                    normalize(getattr(existing, field))
                    != normalize(metadata[field])
                    for field in comparable_fields
                )

                # Обновляются только фактические
                # метаданные файловой системы.
                #
                # Пользовательское описание и сведения
                # о ручном редактировании сохраняются.

                for field, value in metadata.items():

                    setattr(existing, field, value)

                if was_manual:

                    confirmed_objects += 1

                if changed:

                    updated_objects += 1

                # Регистрация новой версии при изменении
                # контрольной суммы или размера.
                #
                # Если ручная запись была подтверждена
                # инвентаризацией, регистрируется её
                # первая фактическая версия.

                track_version(existing)

        # Отметка отсутствующих объектов.
        # Ручные неподтверждённые записи не изменяются.

        for existing in existing_objects:

            if existing.is_manual:

                continue

            path_key = normalize_path(
                existing.relative_path
            )

            if (
                path_key not in discovered_paths
                and existing.is_present
            ):

                existing.is_present = False

                missing_objects += 1

        source.last_scan_at = result["scanned_at"]

        result["new_objects"] = new_objects

        result["updated_objects"] = updated_objects

        result["missing_objects"] = missing_objects

        result["confirmed_objects"] = confirmed_objects

        result["initial_versions"] = initial_versions

        result["changed_versions"] = changed_versions

        result["registered_versions"] = (
            initial_versions + changed_versions
        )

        audit = AuditLog(
            user_id=user_id,

            action="inventory_scan",

            entity_type="data_source",

            entity_id=source_id,

            details=(
                f"Инвентаризация источника: {source.name}. "
                f"Объектов: {result['objects_count']}. "
                f"Новых: {new_objects}. "
                f"Изменённых: {updated_objects}. "
                f"Отсутствующих: {missing_objects}. "
                f"Подтверждённых ручных записей: "
                f"{confirmed_objects}. "
                f"Первичных версий: {initial_versions}. "
                f"Новых версий содержимого: "
                f"{changed_versions}. "
                f"Всего зарегистрировано версий: "
                f"{result['registered_versions']}."
            ),

            status="success"
        )

        db.session.add(audit)

        # Метаданные, история версий и журнал
        # сохраняются в одной транзакции SQLite.

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    result["snapshot_saved"] = True

    try:

        save_inventory_snapshot(
            source_id,
            user_id,
            result
        )

    except PyMongoError:

        result["snapshot_saved"] = False

        current_app.logger.exception(
            "Не удалось сохранить снимок "
            "инвентаризации в MongoDB."
        )

    return result

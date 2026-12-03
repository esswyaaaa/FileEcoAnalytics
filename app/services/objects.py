
import json
import re

from datetime import datetime, timezone
from pathlib import PureWindowsPath

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import DataSource, FileObject, AuditLog


class ObjectManagementError(Exception):
    """Ошибка управления объектами файловой системы."""


def utc_now():
    """Получение текущего времени в UTC."""

    return datetime.now(timezone.utc)


def validate_object_data(data):
    """Проверка и нормализация метаданных объекта."""

    relative_path = str(
        data.get("relative_path") or ""
    ).strip().replace("\\", "/")

    if not relative_path:
        raise ObjectManagementError(
            "Укажите относительный путь объекта."
        )

    path = PureWindowsPath(relative_path)

    if (
        path.anchor
        or ".." in path.parts
        or not path.parts
    ):
        raise ObjectManagementError(
            "Указан недопустимый относительный путь."
        )

    for part in path.parts:
        if (
            re.search(r'[<>:"|?*\x00-\x1f]', part)
            or part.endswith((" ", "."))
            or PureWindowsPath(part).is_reserved()
        ):
            raise ObjectManagementError(
                "Путь содержит недопустимое имя файла "
                "или каталога."
            )

    relative_path = path.as_posix()
    name = path.name

    if len(relative_path) > 2048:
        raise ObjectManagementError(
            "Относительный путь слишком длинный."
        )

    if len(name) > 255:
        raise ObjectManagementError(
            "Имя объекта слишком длинное."
        )

    object_type = data.get("object_type")

    if object_type not in ("file", "directory"):
        raise ObjectManagementError(
            "Выбран недопустимый тип объекта."
        )

    size_bytes = data.get("size_bytes")

    if size_bytes is None:
        size_bytes = 0

    if isinstance(size_bytes, bool):
        raise ObjectManagementError(
            "Размер объекта должен быть целым числом."
        )

    if not isinstance(size_bytes, int):
        if not re.fullmatch(r"[0-9]+", str(size_bytes)):
            raise ObjectManagementError(
                "Размер объекта должен быть целым числом."
            )

        try:
            size_bytes = int(size_bytes)

        except (ValueError, OverflowError) as error:
            raise ObjectManagementError(
                "Указан недопустимый размер объекта."
            ) from error

    if size_bytes < 0:
        raise ObjectManagementError(
            "Размер объекта не может быть отрицательным."
        )

    if size_bytes > 9223372036854775807:
        raise ObjectManagementError(
            "Размер объекта превышает допустимое значение."
        )

    owner_name = str(
        data.get("owner_name") or ""
    ).strip() or None

    if owner_name and len(owner_name) > 255:
        raise ObjectManagementError(
            "Имя владельца слишком длинное."
        )

    description = validate_description(
        data.get("description")
    )

    checksum = str(
        data.get("checksum") or ""
    ).strip().lower() or None

    if checksum and not re.fullmatch(
        r"[0-9a-f]{64}",
        checksum
    ):
        raise ObjectManagementError(
            "Контрольная сумма SHA-256 должна содержать "
            "64 шестнадцатеричных символа."
        )

    if object_type == "directory":
        checksum = None
        extension = None

    else:
        extension = path.suffix.lower() or None

    dates = {}

    for field in (
        "created_at",
        "modified_at",
        "accessed_at"
    ):
        value = data.get(field)

        if value is not None:
            if not isinstance(value, datetime):
                raise ObjectManagementError(
                    "Указана некорректная дата."
                )

            if value.tzinfo is None:
                value = value.replace(
                    tzinfo=timezone.utc
                )

            else:
                value = value.astimezone(
                    timezone.utc
                )

        dates[field] = value

    created_at = dates["created_at"]
    modified_at = dates["modified_at"]
    accessed_at = dates["accessed_at"]

    if (
        created_at is not None
        and modified_at is not None
        and modified_at < created_at
    ):
        raise ObjectManagementError(
            "Дата изменения не может быть раньше "
            "даты создания."
        )

    if (
        created_at is not None
        and accessed_at is not None
        and accessed_at < created_at
    ):
        raise ObjectManagementError(
            "Дата обращения не может быть раньше "
            "даты создания."
        )

    return {
        "name": name,
        "relative_path": relative_path,
        "object_type": object_type,
        "extension": extension,
        "size_bytes": size_bytes,
        "owner_name": owner_name,
        "description": description,
        "checksum": checksum,
        "created_at": created_at,
        "modified_at": modified_at,
        "accessed_at": accessed_at,
    }


def validate_description(value):
    """Проверка пользовательского описания."""

    description = str(value or "").strip() or None

    if description and len(description) > 2000:
        raise ObjectManagementError(
            "Описание не должно превышать "
            "2000 символов."
        )

    return description


def serialize_object(file_object):
    """Преобразование объекта в словарь для журнала."""

    fields = (
        "id",
        "source_id",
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
        "scanned_at",
        "is_present",
        "origin",
        "description",
        "created_by_id",
        "updated_by_id",
        "updated_at",
    )

    result = {}

    for field in fields:
        value = getattr(file_object, field)

        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(
                    tzinfo=timezone.utc
                )

            value = value.isoformat()

        result[field] = value

    return result


def write_audit_log(
    user_id,
    action,
    object_id,
    before=None,
    after=None
):
    """Добавление записи в журнал изменений."""

    details = {
        "before": before,
        "after": after,
    }

    audit_log = AuditLog(
        user_id=user_id,
        action=action,
        entity_type="file_object",
        entity_id=object_id,
        details=json.dumps(
            details,
            ensure_ascii=False
        ),
        status="success"
    )

    db.session.add(audit_log)


def ensure_unique_path(
    source_id,
    relative_path,
    exclude_id=None
):
    """Проверка уникальности пути внутри источника."""

    statement = select(FileObject).where(
        FileObject.source_id == source_id
    )

    if exclude_id is not None:
        statement = statement.where(
            FileObject.id != exclude_id
        )

    objects = db.session.scalars(statement).all()

    normalized_path = PureWindowsPath(
        relative_path
    )

    for file_object in objects:
        existing_path = PureWindowsPath(
            file_object.relative_path
        )

        if existing_path == normalized_path:
            raise ObjectManagementError(
                "Объект с таким путём уже существует "
                "в выбранном источнике."
            )


def create_object(source_id, user_id, data):
    """Создание объекта вручную."""

    source = db.session.get(
        DataSource,
        source_id
    )

    if source is None:
        raise ObjectManagementError(
            "Источник данных не найден."
        )

    if not source.is_active:
        raise ObjectManagementError(
            "Источник данных отключён."
        )

    metadata = validate_object_data(data)

    ensure_unique_path(
        source_id,
        metadata["relative_path"]
    )

    file_object = FileObject(
        source_id=source_id,
        origin="manual",
        created_by_id=user_id,
        updated_by_id=None,
        updated_at=None,
        scanned_at=db.null(),
        is_present=False,
        **metadata
    )

    try:
        db.session.add(file_object)
        db.session.flush()

        write_audit_log(
            user_id=user_id,
            action="object_create",
            object_id=file_object.id,
            before=None,
            after=serialize_object(file_object)
        )

        db.session.commit()

    except IntegrityError as error:
        db.session.rollback()

        raise ObjectManagementError(
            "Не удалось добавить объект. "
            "Проверьте уникальность и корректность данных."
        ) from error

    except Exception:
        db.session.rollback()
        raise

    return file_object


def update_object(object_id, user_id, data):
    """Редактирование существующего объекта."""

    file_object = db.session.get(
        FileObject,
        object_id
    )

    if file_object is None:
        raise ObjectManagementError(
            "Объект не найден."
        )

    if not file_object.source.is_active:
        raise ObjectManagementError(
            "Источник данных отключён."
        )

    before = serialize_object(file_object)

    if file_object.is_automatic:
        metadata = {
            "description": validate_description(
                data.get("description")
            )
        }

    else:
        metadata = validate_object_data(data)

        ensure_unique_path(
            file_object.source_id,
            metadata["relative_path"],
            exclude_id=file_object.id
        )

    try:
        for field, value in metadata.items():
            setattr(
                file_object,
                field,
                value
            )

        after = serialize_object(file_object)

        if before == after:
            return file_object

        file_object.updated_by_id = user_id
        file_object.updated_at = utc_now()

        db.session.flush()

        write_audit_log(
            user_id=user_id,
            action="object_update",
            object_id=file_object.id,
            before=before,
            after=serialize_object(file_object)
        )

        db.session.commit()

    except IntegrityError as error:
        db.session.rollback()

        raise ObjectManagementError(
            "Не удалось сохранить изменения. "
            "Проверьте корректность данных."
        ) from error

    except Exception:
        db.session.rollback()
        raise

    return file_object


def delete_object(object_id, user_id):
    """Удаление записи объекта из базы данных."""

    file_object = db.session.get(
        FileObject,
        object_id
    )

    if file_object is None:
        raise ObjectManagementError(
            "Объект не найден."
        )

    if not file_object.source.is_active:
        raise ObjectManagementError(
            "Источник данных отключён."
        )

    before = serialize_object(file_object)
    source_id = file_object.source_id

    try:
        write_audit_log(
            user_id=user_id,
            action="object_delete",
            object_id=file_object.id,
            before=before,
            after=None
        )

        db.session.delete(file_object)
        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return source_id

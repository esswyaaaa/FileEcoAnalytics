"""Сводные показатели жизненного цикла данных."""

from datetime import datetime, timezone

from flask import current_app

from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from app.extensions import db

from app.models import (
    DataSource,
    FileObject,
    LifecycleRequest,
    RetentionPolicy,
    ArchivedObject,
)

from app.services.lifecycle.constants import (
    LifecycleAction,
    LifecycleStatus,
    ACTIVE_REQUEST_STATUSES,
)

from app.services.lifecycle.permissions import (
    can_access_lifecycle,
    can_view_all_objects,
    can_view_archive,
    can_view_source,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    get_lifecycle_user,
)

from app.services.lifecycle.expiration import (
    get_expiration_report,
)

from app.services.lifecycle.policies import (
    get_retention_policy_overview,
)


DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MAX_SEARCH_LENGTH = 200
LATEST_REQUESTS_LIMIT = 10
LATEST_ARCHIVES_LIMIT = 5


ARCHIVE_STATUS_TITLES = {
    "staged": "Подготовлен",
    "archived": "Архивирован",
    "restored": "Восстановлен",
    "missing": "Архив отсутствует",
    "corrupted": "Архив повреждён",
    "reconciliation_required": "Требуется проверка",
}


REQUEST_STATUS_TITLES = {
    "pending": "Ожидает подтверждения",
    "approved": "Подтверждён",
    "rejected": "Отклонён",
    "cancelled": "Отменён",
    "executing": "Выполняется",
    "completed": "Завершён",
    "failed": "Ошибка выполнения",
    "reconciliation_required": "Требуется проверка",
}


class LifecycleOverviewError(LifecycleRequestError):
    """Ошибка получения сводных показателей."""


class LifecycleOverviewValidationError(
    LifecycleOverviewError
):
    """Некорректные параметры запроса."""


class ArchivedObjectNotFoundError(
    LifecycleOverviewError
):
    """Архивный объект не найден."""


# ==================================================
# Вспомогательные функции
# ==================================================

def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def serialize_datetime(value):
    """Преобразование даты в ISO 8601."""

    if value is None:
        return None

    if value.tzinfo is None:

        value = value.replace(
            tzinfo=timezone.utc
        )

    else:

        value = value.astimezone(
            timezone.utc
        )

    return value.isoformat()


def validate_positive_id(
    value,
    field_name
):
    """Проверка идентификатора."""

    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
    ):

        raise LifecycleOverviewValidationError(
            f"Некорректное значение: {field_name}."
        )

    return value


def validate_pagination(
    page,
    per_page
):
    """Проверка параметров пагинации."""

    validate_positive_id(
        page,
        "номер страницы"
    )

    validate_positive_id(
        per_page,
        "количество записей"
    )

    if per_page > MAX_PAGE_SIZE:

        raise LifecycleOverviewValidationError(
            f"На одной странице допускается "
            f"не более {MAX_PAGE_SIZE} записей."
        )

    return page, per_page


def normalize_search(search):
    """Нормализация поисковой строки."""

    if search is None:
        return None

    if not isinstance(search, str):

        raise LifecycleOverviewValidationError(
            "Некорректная поисковая строка."
        )

    search = search.strip()

    if not search:
        return None

    if len(search) > MAX_SEARCH_LENGTH:

        raise LifecycleOverviewValidationError(
            "Поисковая строка слишком длинная."
        )

    return search


def calculate_percent(
    value,
    total
):
    """Расчёт процентного отношения."""

    if total <= 0:
        return 0.0

    return round(
        value / total * 100,
        2
    )


def require_overview_access(user_id):
    """Проверка доступа к модулю."""

    user = get_lifecycle_user(
        user_id
    )

    if not can_access_lifecycle(user):

        raise LifecyclePermissionError(
            "Недостаточно прав для просмотра "
            "сведений жизненного цикла."
        )

    return user


# ==================================================
# Источники данных
# ==================================================

def get_accessible_sources(
    user_id,
    active_only=False
):
    """Получение доступных источников данных."""

    user = require_overview_access(
        user_id
    )

    if not isinstance(active_only, bool):

        raise LifecycleOverviewValidationError(
            "Некорректный фильтр источников."
        )

    try:

        query = DataSource.query

        if not can_view_all_objects(user):

            query = query.filter(
                DataSource.owner_id == user.id
            )

        if active_only:

            query = query.filter(
                DataSource.is_active.is_(True)
            )

        return (
            query.order_by(
                DataSource.name.asc(),
                DataSource.id.asc()
            )
            .all()
        )

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка получения источников "
            "данных жизненного цикла."
        )

        raise LifecycleOverviewError(
            "Не удалось получить источники данных."
        ) from error


def validate_accessible_source(
    user,
    source_id
):
    """Проверка доступности источника."""

    if source_id is None:
        return None

    validate_positive_id(
        source_id,
        "источник данных"
    )

    source = db.session.get(
        DataSource,
        source_id
    )

    if not can_view_source(
        user,
        source
    ):

        raise LifecyclePermissionError(
            "Источник данных недоступен."
        )

    return source


# ==================================================
# Базовые запросы к базе данных
# ==================================================

def build_accessible_requests_query(
    user,
    source_id=None
):
    """Выборка доступных запросов."""

    query = LifecycleRequest.query

    if not can_view_all_objects(user):

        query = (
            query.outerjoin(
                DataSource,

                LifecycleRequest.source_id
                == DataSource.id
            )
            .filter(

                LifecycleRequest.source_owner_id
                == user.id,

                or_(
                    LifecycleRequest.source_id
                    .is_(None),

                    DataSource.owner_id
                    == user.id
                )
            )
        )

    if source_id is not None:

        query = query.filter(
            LifecycleRequest.source_id
            == source_id
        )

    return query


def build_accessible_archives_query(
    user,
    source_id=None
):
    """Выборка доступных архивных объектов."""

    query = ArchivedObject.query

    if not can_view_all_objects(user):

        query = (
            query.outerjoin(
                DataSource,

                ArchivedObject.source_id
                == DataSource.id
            )
            .filter(

                ArchivedObject.source_owner_id
                == user.id,

                or_(
                    ArchivedObject.source_id
                    .is_(None),

                    DataSource.owner_id
                    == user.id
                )
            )
        )

    if source_id is not None:

        query = query.filter(
            ArchivedObject.source_id
            == source_id
        )

    return query


def build_accessible_files_query(
    user,
    source_id=None
):
    """Выборка файлов инвентаризации."""

    query = (
        FileObject.query
        .join(
            DataSource,

            FileObject.source_id
            == DataSource.id
        )
        .filter(
            FileObject.object_type == "file"
        )
    )

    if not can_view_all_objects(user):

        query = query.filter(
            DataSource.owner_id == user.id
        )

    if source_id is not None:

        query = query.filter(
            FileObject.source_id
            == source_id
        )

    return query


# ==================================================
# Сериализация запросов
# ==================================================

def serialize_request_summary(
    lifecycle_request
):
    """Краткое представление запроса."""

    return {
        "id": lifecycle_request.id,

        "file_object_id": (
            lifecycle_request.file_object_id
        ),

        "source_id": (
            lifecycle_request.source_id
        ),

        "source_name": (
            lifecycle_request.source_name
        ),

        "file_name": (
            lifecycle_request.file_name
        ),

        "relative_path": (
            lifecycle_request.relative_path
        ),

        "category": (
            lifecycle_request.category
        ),

        "size_bytes": (
            lifecycle_request.size_bytes
        ),

        "action": lifecycle_request.action,

        "action_title": (
            lifecycle_request.action_title
        ),

        "status": lifecycle_request.status,

        "status_title": (
            lifecycle_request.status_title
        ),

        "origin": lifecycle_request.origin,

        "origin_title": (
            lifecycle_request.origin_title
        ),

        "requested_at": serialize_datetime(
            lifecycle_request.requested_at
        ),

        "approved_at": serialize_datetime(
            lifecycle_request.approved_at
        ),

        "executed_at": serialize_datetime(
            lifecycle_request.executed_at
        ),

        "updated_at": serialize_datetime(
            lifecycle_request.updated_at
        ),
    }


# ==================================================
# Сериализация архивных объектов
# ==================================================

def serialize_archived_object(
    archived_object
):
    """Подготовка архивного объекта для интерфейса."""

    return {
        "id": archived_object.id,

        "request_id": (
            archived_object.request_id
        ),

        "file_object_id": (
            archived_object.file_object_id
        ),

        "source_id": (
            archived_object.source_id
        ),

        "source_owner_id": (
            archived_object.source_owner_id
        ),

        "source_name": (
            archived_object.source_name
        ),

        "original_name": (
            archived_object.original_name
        ),

        "original_relative_path": (
            archived_object.original_relative_path
        ),

        "original_size_bytes": (
            archived_object.original_size_bytes
        ),

        "original_checksum": (
            archived_object.original_checksum
        ),

        "original_modified_at": (
            serialize_datetime(
                archived_object.original_modified_at
            )
        ),

        "archive_relative_path": (
            archived_object.archive_relative_path
        ),

        "archive_member_name": (
            archived_object.archive_member_name
        ),

        "archive_format": (
            archived_object.archive_format
        ),

        "archive_size_bytes": (
            archived_object.archive_size_bytes
        ),

        "archive_checksum": (
            archived_object.archive_checksum
        ),

        "status": archived_object.status,

        "status_title": (
            archived_object.status_title
        ),

        "is_archived": (
            archived_object.is_archived
        ),

        "is_verified": (
            archived_object.is_verified
        ),

        "size_difference_bytes": (
            archived_object.size_difference_bytes
        ),

        "compression_ratio": (
            archived_object.compression_ratio
        ),

        "compression_percent": (
            round(
                archived_object.compression_percent,
                2
            )

            if archived_object.compression_percent
            is not None

            else None
        ),

        "archived_by_id": (
            archived_object.archived_by_id
        ),

        "archived_by_username": (
            archived_object.archived_by.username

            if archived_object.archived_by
            is not None

            else None
        ),

        "archived_at": serialize_datetime(
            archived_object.archived_at
        ),

        "verified_at": serialize_datetime(
            archived_object.verified_at
        ),

        "original_removed_at": (
            serialize_datetime(
                archived_object.original_removed_at
            )
        ),

        "restored_at": serialize_datetime(
            archived_object.restored_at
        ),

        "updated_at": serialize_datetime(
            archived_object.updated_at
        ),
    }


# ==================================================
# Фильтрация архивных объектов
# ==================================================

def apply_archive_filters(
    query,
    status=None,
    search=None
):
    """Применение фильтров реестра архивов."""

    if status is not None:

        if status not in ARCHIVE_STATUS_TITLES:

            raise LifecycleOverviewValidationError(
                "Некорректное состояние архива."
            )

        query = query.filter(
            ArchivedObject.status == status
        )

    search = normalize_search(
        search
    )

    if search is not None:

        query = query.filter(

            or_(

                ArchivedObject.original_name.icontains(
                    search,
                    autoescape=True
                ),

                ArchivedObject.original_relative_path
                .icontains(
                    search,
                    autoescape=True
                ),

                ArchivedObject.source_name.icontains(
                    search,
                    autoescape=True
                ),

                ArchivedObject.archive_relative_path
                .icontains(
                    search,
                    autoescape=True
                ),

                ArchivedObject.original_checksum
                .icontains(
                    search,
                    autoescape=True
                )
            )
        )

    return query


# ==================================================
# Реестр архивных объектов
# ==================================================

def get_archived_objects(
    user_id,
    source_id=None,
    status=None,
    search=None,
    page=1,
    per_page=DEFAULT_PAGE_SIZE
):
    """Получение архивов с фильтрами и пагинацией."""

    user = require_overview_access(
        user_id
    )

    page, per_page = validate_pagination(
        page,
        per_page
    )

    try:

        validate_accessible_source(
            user,
            source_id
        )

        query = build_accessible_archives_query(
            user=user,
            source_id=source_id
        )

        query = apply_archive_filters(
            query=query,
            status=status,
            search=search
        )

        pagination = (
            query.options(
                joinedload(
                    ArchivedObject.archived_by
                )
            )
            .order_by(
                ArchivedObject.archived_at.desc(),
                ArchivedObject.id.desc()
            )
            .paginate(
                page=page,
                per_page=per_page,
                error_out=False
            )
        )

        return {
            "items": [
                serialize_archived_object(item)

                for item in pagination.items
            ],

            "total": pagination.total,

            "page": pagination.page,

            "per_page": pagination.per_page,

            "pages": pagination.pages,

            "has_next": pagination.has_next,

            "has_prev": pagination.has_prev,

            "next_num": pagination.next_num,

            "prev_num": pagination.prev_num,

            "filters": {
                "source_id": source_id,

                "status": status,

                "search": normalize_search(
                    search
                ),
            },
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка получения реестра архивов."
        )

        raise LifecycleOverviewError(
            "Не удалось получить реестр архивов."
        ) from error


def get_archived_object(
    user_id,
    archive_id
):
    """Получение конкретного архивного объекта."""

    user = require_overview_access(
        user_id
    )

    validate_positive_id(
        archive_id,
        "архивный объект"
    )

    try:

        archived_object = (
            ArchivedObject.query

            .options(
                joinedload(
                    ArchivedObject.source
                ),

                joinedload(
                    ArchivedObject.archived_by
                )
            )

            .filter(
                ArchivedObject.id == archive_id
            )

            .first()
        )

        if archived_object is None:

            raise ArchivedObjectNotFoundError(
                "Архивный объект не найден."
            )

        if not can_view_archive(
            user,
            archived_object
        ):

            raise ArchivedObjectNotFoundError(
                "Архивный объект не найден."
            )

        return archived_object

    except SQLAlchemyError as error:

        db.session.rollback()

        raise LifecycleOverviewError(
            "Не удалось получить архивный объект."
        ) from error


# ==================================================
# Статистика инвентаризации
# ==================================================

def build_inventory_statistics(
    user,
    source_id=None
):
    """Расчёт показателей активных файлов."""

    query = build_accessible_files_query(
        user=user,
        source_id=source_id
    )

    total_files = query.count()

    present_query = query.filter(

        FileObject.is_present.is_(True),

        FileObject.origin == "automatic"
    )

    present_files = present_query.count()

    present_size_bytes = (
        present_query.with_entities(

            func.coalesce(
                func.sum(
                    FileObject.size_bytes
                ),
                0
            )
        )
        .scalar()
    )

    missing_files = (
        query.filter(

            FileObject.is_present.is_(False),

            FileObject.origin == "automatic"
        )
        .count()
    )

    manual_files = (
        query.filter(
            FileObject.origin == "manual"
        )
        .count()
    )

    return {
        "total_file_records": total_files,

        "present_files": present_files,

        "present_size_bytes": int(
            present_size_bytes or 0
        ),

        "missing_files": missing_files,

        "manual_files": manual_files,
    }


# ==================================================
# Статистика запросов
# ==================================================

def build_request_statistics(
    user,
    source_id=None
):
    """Расчёт показателей запросов."""

    query = build_accessible_requests_query(
        user=user,
        source_id=source_id
    )

    status_rows = (
        query.with_entities(

            LifecycleRequest.status,

            func.count(
                LifecycleRequest.id
            )
        )
        .group_by(
            LifecycleRequest.status
        )
        .all()
    )

    statuses = {
        status: int(count)

        for status, count in status_rows
    }

    total = sum(
        statuses.values()
    )

    completed_query = query.filter(

        LifecycleRequest.status
        == LifecycleStatus.COMPLETED.value
    )

    completed_action_rows = (
        completed_query.with_entities(

            LifecycleRequest.action,

            func.count(
                LifecycleRequest.id
            ),

            func.coalesce(
                func.sum(
                    LifecycleRequest.size_bytes
                ),
                0
            )
        )
        .group_by(
            LifecycleRequest.action
        )
        .all()
    )

    completed_actions = {
        action: {
            "count": int(count),

            "size_bytes": int(
                size_bytes or 0
            ),
        }

        for action, count, size_bytes
        in completed_action_rows
    }

    archive_statistics = completed_actions.get(
        LifecycleAction.ARCHIVE.value,

        {
            "count": 0,
            "size_bytes": 0,
        }
    )

    deletion_statistics = completed_actions.get(
        LifecycleAction.DELETE.value,

        {
            "count": 0,
            "size_bytes": 0,
        }
    )

    active_count = sum(

        statuses.get(
            status.value,
            0
        )

        for status in ACTIVE_REQUEST_STATUSES
    )

    active_size_bytes = (
        query.filter(

            LifecycleRequest.status.in_(
                tuple(
                    status.value

                    for status
                    in ACTIVE_REQUEST_STATUSES
                )
            )
        )
        .with_entities(

            func.coalesce(
                func.sum(
                    LifecycleRequest.size_bytes
                ),
                0
            )
        )
        .scalar()
    )

    latest_requests = (
        query.order_by(

            LifecycleRequest.requested_at.desc(),

            LifecycleRequest.id.desc()
        )
        .limit(
            LATEST_REQUESTS_LIMIT
        )
        .all()
    )

    return {
        "total": total,

        "active": active_count,

        "pending": statuses.get(
            "pending",
            0
        ),

        "approved": statuses.get(
            "approved",
            0
        ),

        "rejected": statuses.get(
            "rejected",
            0
        ),

        "cancelled": statuses.get(
            "cancelled",
            0
        ),

        "executing": statuses.get(
            "executing",
            0
        ),

        "completed": statuses.get(
            "completed",
            0
        ),

        "failed": statuses.get(
            "failed",
            0
        ),

        "reconciliation_required": statuses.get(
            "reconciliation_required",
            0
        ),

        "active_size_bytes": int(
            active_size_bytes or 0
        ),

        "completed_archives": (
            archive_statistics["count"]
        ),

        "completed_deletions": (
            deletion_statistics["count"]
        ),

        "archived_logical_bytes": (
            archive_statistics["size_bytes"]
        ),

        "deleted_logical_bytes": (
            deletion_statistics["size_bytes"]
        ),

        "completion_percent": calculate_percent(
            statuses.get(
                "completed",
                0
            ),
            total
        ),

        "status_distribution": [
            {
                "status": status,

                "title": title,

                "count": statuses.get(
                    status,
                    0
                ),

                "percent": calculate_percent(
                    statuses.get(
                        status,
                        0
                    ),
                    total
                ),
            }

            for status, title
            in REQUEST_STATUS_TITLES.items()
        ],

        "latest_requests": [
            serialize_request_summary(item)

            for item in latest_requests
        ],
    }


# ==================================================
# Статистика архивирования
# ==================================================

def build_archive_statistics(
    user,
    source_id=None
):
    """Расчёт показателей архивных объектов."""

    query = build_accessible_archives_query(
        user=user,
        source_id=source_id
    )

    status_rows = (
        query.with_entities(

            ArchivedObject.status,

            func.count(
                ArchivedObject.id
            )
        )
        .group_by(
            ArchivedObject.status
        )
        .all()
    )

    statuses = {
        status: int(count)

        for status, count in status_rows
    }

    total = sum(
        statuses.values()
    )

    archived_query = query.filter(

        ArchivedObject.status == "archived",

        ArchivedObject.verified_at.is_not(None),

        ArchivedObject.original_removed_at
        .is_not(None)
    )

    original_size, archive_size = (
        archived_query.with_entities(

            func.coalesce(
                func.sum(
                    ArchivedObject.original_size_bytes
                ),
                0
            ),

            func.coalesce(
                func.sum(
                    ArchivedObject.archive_size_bytes
                ),
                0
            )
        )
        .one()
    )

    original_size = int(
        original_size or 0
    )

    archive_size = int(
        archive_size or 0
    )

    size_difference = (
        original_size - archive_size
    )

    compression_percent = (

        round(
            (
                1 - archive_size / original_size
            ) * 100,
            2
        )

        if original_size > 0

        else None
    )

    verified_count = archived_query.count()

    latest_archives = (
        query.options(
            joinedload(
                ArchivedObject.archived_by
            )
        )
        .order_by(

            ArchivedObject.archived_at.desc(),

            ArchivedObject.id.desc()
        )
        .limit(
            LATEST_ARCHIVES_LIMIT
        )
        .all()
    )

    return {
        "total": total,

        "staged": statuses.get(
            "staged",
            0
        ),

        "archived": statuses.get(
            "archived",
            0
        ),

        "restored": statuses.get(
            "restored",
            0
        ),

        "missing": statuses.get(
            "missing",
            0
        ),

        "corrupted": statuses.get(
            "corrupted",
            0
        ),

        "reconciliation_required": statuses.get(
            "reconciliation_required",
            0
        ),

        "verified_archived_count": (
            verified_count
        ),

        "original_size_bytes": original_size,

        "archive_size_bytes": archive_size,

        "size_difference_bytes": size_difference,

        "compression_percent": (
            compression_percent
        ),

        "status_distribution": [
            {
                "status": status,

                "title": title,

                "count": statuses.get(
                    status,
                    0
                ),

                "percent": calculate_percent(
                    statuses.get(
                        status,
                        0
                    ),
                    total
                ),
            }

            for status, title
            in ARCHIVE_STATUS_TITLES.items()
        ],

        "latest_archives": [
            serialize_archived_object(item)

            for item in latest_archives
        ],
    }


def get_archive_overview(
    user_id,
    source_id=None
):
    """Получение сводной статистики архивов."""

    user = require_overview_access(
        user_id
    )

    try:

        validate_accessible_source(
            user,
            source_id
        )

        return build_archive_statistics(
            user=user,
            source_id=source_id
        )

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка расчёта статистики архивов."
        )

        raise LifecycleOverviewError(
            "Не удалось получить статистику архивов."
        ) from error


# ==================================================
# Оценка результатов оптимизации
# ==================================================

def build_optimization_statistics(
    request_statistics,
    archive_statistics
):
    """Расчёт учётного эффекта операций."""

    completed_archives = (
        request_statistics[
            "completed_archives"
        ]
    )

    completed_deletions = (
        request_statistics[
            "completed_deletions"
        ]
    )

    deleted_logical_bytes = (
        request_statistics[
            "deleted_logical_bytes"
        ]
    )

    archive_size_difference = (
        archive_statistics[
            "size_difference_bytes"
        ]
    )

    return {
        "completed_archive_operations": (
            completed_archives
        ),

        "completed_delete_operations": (
            completed_deletions
        ),

        "completed_removal_operations": (
            completed_archives
            + completed_deletions
        ),

        "deleted_logical_bytes": (
            deleted_logical_bytes
        ),

        "archived_logical_bytes": (
            request_statistics[
                "archived_logical_bytes"
            ]
        ),

        "current_archived_objects": (
            archive_statistics[
                "verified_archived_count"
            ]
        ),

        "archive_size_difference_bytes": (
            archive_size_difference
        ),

        "estimated_accounting_savings_bytes": (
            deleted_logical_bytes
            + archive_size_difference
        ),

        "compression_percent": (
            archive_statistics[
                "compression_percent"
            ]
        ),

        "is_physical_disk_measurement": False,

        "calculation_note": (
            "Показатели рассчитаны по метаданным "
            "и истории завершённых операций. "
            "Они не являются измерением "
            "фактически освобождённого "
            "дискового пространства."
        ),
    }


# ==================================================
# Главная сводка жизненного цикла
# ==================================================

def get_lifecycle_overview(
    user_id,
    source_id=None,
    warning_days=30
):
    """Получение данных главной страницы модуля."""

    user = require_overview_access(
        user_id
    )

    reference_time = utc_now()

    try:

        source = validate_accessible_source(
            user,
            source_id
        )

        inventory_statistics = (
            build_inventory_statistics(
                user=user,
                source_id=source_id
            )
        )

        policy_statistics = (
            get_retention_policy_overview(
                user_id=user_id
            )
        )

        expiration_report = (
            get_expiration_report(
                user_id=user_id,

                source_id=source_id,

                warning_days=warning_days,

                reference_time=reference_time
            )
        )

        request_statistics = (
            build_request_statistics(
                user=user,
                source_id=source_id
            )
        )

        archive_statistics = (
            build_archive_statistics(
                user=user,
                source_id=source_id
            )
        )

        optimization_statistics = (
            build_optimization_statistics(
                request_statistics=(
                    request_statistics
                ),

                archive_statistics=(
                    archive_statistics
                )
            )
        )

        accessible_sources = (
            get_accessible_sources(
                user_id=user_id
            )
        )

        return {
            "generated_at": (
                reference_time.isoformat()
            ),

            "source_id": source_id,

            "source_name": (
                source.name

                if source is not None

                else "Все доступные источники"
            ),

            "warning_days": warning_days,

            "sources_count": len(
                accessible_sources
            ),

            "active_sources_count": sum(

                1

                for item in accessible_sources

                if item.is_active
            ),

            "inventory": inventory_statistics,

            "policies": policy_statistics,

            "expiration": (
                expiration_report["summary"]
            ),

            "requests": request_statistics,

            "archives": archive_statistics,

            "optimization": (
                optimization_statistics
            ),

            "requires_attention": (

                request_statistics[
                    "reconciliation_required"
                ] > 0

                or archive_statistics[
                    "reconciliation_required"
                ] > 0

                or archive_statistics[
                    "corrupted"
                ] > 0

                or archive_statistics[
                    "missing"
                ] > 0
            ),
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка формирования сводки "
            "жизненного цикла."
        )

        raise LifecycleOverviewError(
            "Не удалось сформировать "
            "сводные показатели."
        ) from error
import json

from datetime import datetime, timezone

from flask import current_app

from sqlalchemy import or_, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from app.extensions import db

from app.models import (
    AuditLog,
    LifecycleRequest,
    User,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    get_lifecycle_user,
)

from app.services.lifecycle.permissions import (
    can_view_audit,
    can_view_request,
)


DEFAULT_PAGE_SIZE = 25

MAX_PAGE_SIZE = 100

MAX_SEARCH_LENGTH = 200


AUDIT_ACTION_TITLES = {
    "lifecycle_automatic_archive": (
        "Пакетное автоматическое архивирование"
    ),

    "retention_policy_create": (
        "Создание правила хранения"
    ),

    "retention_policy_update": (
        "Изменение правила хранения"
    ),

    "retention_policy_activate": (
        "Активация правила хранения"
    ),

    "retention_policy_deactivate": (
        "Отключение правила хранения"
    ),

    "lifecycle_request_create": (
        "Создание запроса"
    ),

    "lifecycle_request_approve": (
        "Подтверждение запроса"
    ),

    "lifecycle_request_reject": (
        "Отклонение запроса"
    ),

    "lifecycle_request_cancel": (
        "Отмена запроса"
    ),

    "lifecycle_archive_start": (
        "Начало архивирования"
    ),

    "lifecycle_archive_verified": (
        "Проверка целостности архива"
    ),

    "lifecycle_archive_complete": (
        "Завершение архивирования"
    ),

    "lifecycle_archive_failed": (
        "Ошибка архивирования"
    ),

    "lifecycle_delete_start": (
        "Начало удаления"
    ),

    "lifecycle_delete_complete": (
        "Завершение удаления"
    ),

    "lifecycle_delete_failed": (
        "Ошибка удаления"
    ),

    "lifecycle_retention_automation": (
        "Автоматическое применение правил"
    ),
}


AUDIT_STATUS_TITLES = {
    "success": "Успешно",
    "failed": "Ошибка",
    "denied": "Доступ запрещён",
    "warning": "Предупреждение",
}


AUDIT_ENTITY_TITLES = {
    "lifecycle_request": (
        "Запрос жизненного цикла"
    ),

    "retention_policy": (
        "Правило хранения"
    ),

    "retention_automation": (
        "Автоматизация хранения"
    ),

    "archived_object": (
        "Архивный объект"
    ),
}


class LifecycleAuditError(
    LifecycleRequestError
):
    """Ошибка получения журнала."""


class LifecycleAuditValidationError(
    LifecycleAuditError
):
    """Некорректные параметры журнала."""


def validate_positive_integer(
    value,
    field_name
):
    """Проверка положительного целого числа."""

    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
    ):
        raise LifecycleAuditValidationError(
            f"Некорректное значение: {field_name}."
        )

    return value


def validate_pagination(
    page,
    per_page
):
    """Проверка параметров пагинации."""

    validate_positive_integer(
        page,
        "номер страницы"
    )

    validate_positive_integer(
        per_page,
        "размер страницы"
    )

    if per_page > MAX_PAGE_SIZE:
        raise LifecycleAuditValidationError(
            f"На одной странице допускается "
            f"не более {MAX_PAGE_SIZE} записей."
        )

    return page, per_page


def normalize_search(search):
    """Нормализация поискового запроса."""

    if search is None:
        return None

    if not isinstance(search, str):
        raise LifecycleAuditValidationError(
            "Некорректная поисковая строка."
        )

    search = search.strip()

    if not search:
        return None

    if len(search) > MAX_SEARCH_LENGTH:
        raise LifecycleAuditValidationError(
            "Поисковая строка слишком длинная."
        )

    return search


def normalize_datetime(value):
    """Приведение даты к UTC без часового пояса."""

    if value is None:
        return None

    if not isinstance(value, datetime):
        raise LifecycleAuditValidationError(
            "Некорректная дата."
        )

    if value.tzinfo is None:
        return value

    return value.astimezone(
        timezone.utc
    ).replace(
        tzinfo=None
    )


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


def parse_audit_details(details):
    """Безопасное чтение подробностей операции."""

    if details is None:
        return {}

    if isinstance(details, dict):
        return details

    if not isinstance(details, str):
        return {
            "message": str(details)
        }

    try:

        parsed = json.loads(details)

    except (
        json.JSONDecodeError,
        TypeError,
        ValueError,
    ):

        return {
            "message": details
        }

    if isinstance(parsed, dict):
        return parsed

    return {
        "value": parsed
    }


def get_action_title(action):
    """Название действия на русском языке."""

    return AUDIT_ACTION_TITLES.get(
        action,
        action
    )


def get_status_title(status):
    """Название результата операции."""

    return AUDIT_STATUS_TITLES.get(
        status,
        status
    )


def get_entity_title(entity_type):
    """Название типа сущности."""

    return AUDIT_ENTITY_TITLES.get(
        entity_type,
        entity_type
    )


def serialize_audit_log(audit_log):
    """Подготовка записи для интерфейса."""

    user = db.session.get(
        User,
        audit_log.user_id
    ) if audit_log.user_id is not None else None

    if user is not None:

        username = user.username

        full_name = user.full_name

    else:

        username = (
            "Система"
            if audit_log.user_id is None
            else "Пользователь недоступен"
        )

        full_name = None

    return {
        "id": audit_log.id,

        "user_id": audit_log.user_id,

        "username": username,

        "full_name": full_name,

        "action": audit_log.action,

        "action_title": get_action_title(
            audit_log.action
        ),

        "entity_type": audit_log.entity_type,

        "entity_title": get_entity_title(
            audit_log.entity_type
        ),

        "entity_id": audit_log.entity_id,

        "status": audit_log.status,

        "status_title": get_status_title(
            audit_log.status
        ),

        "details": parse_audit_details(
            audit_log.details
        ),

        "created_at": serialize_datetime(
            audit_log.created_at
        ),
    }


def build_lifecycle_audit_query():
    """Базовая выборка журнала жизненного цикла."""

    return AuditLog.query.filter(

        or_(

            AuditLog.action.startswith(
                "lifecycle_",
                autoescape=True
            ),

            AuditLog.action.startswith(
                "retention_policy_",
                autoescape=True
            ),

            AuditLog.entity_type.in_(
                tuple(
                    AUDIT_ENTITY_TITLES.keys()
                )
            )
        )
    )


def apply_audit_filters(
    query,
    action=None,
    status=None,
    actor_id=None,
    entity_type=None,
    entity_id=None,
    date_from=None,
    date_to=None,
    search=None
):
    """Применение фильтров журнала."""

    if action is not None:

        if not isinstance(action, str):
            raise LifecycleAuditValidationError(
                "Некорректное действие."
            )

        query = query.filter(
            AuditLog.action == action
        )

    if status is not None:

        if status not in AUDIT_STATUS_TITLES:
            raise LifecycleAuditValidationError(
                "Некорректный статус операции."
            )

        query = query.filter(
            AuditLog.status == status
        )

    if actor_id is not None:

        validate_positive_integer(
            actor_id,
            "пользователь"
        )

        query = query.filter(
            AuditLog.user_id == actor_id
        )

    if entity_type is not None:

        if entity_type not in AUDIT_ENTITY_TITLES:
            raise LifecycleAuditValidationError(
                "Некорректный тип сущности."
            )

        query = query.filter(
            AuditLog.entity_type == entity_type
        )

    if entity_id is not None:

        validate_positive_integer(
            entity_id,
            "идентификатор сущности"
        )

        query = query.filter(
            AuditLog.entity_id == entity_id
        )

    date_from = normalize_datetime(
        date_from
    )

    date_to = normalize_datetime(
        date_to
    )

    if (
        date_from is not None
        and date_to is not None
        and date_from > date_to
    ):
        raise LifecycleAuditValidationError(
            "Начальная дата не может быть "
            "позднее конечной."
        )

    if date_from is not None:

        query = query.filter(
            AuditLog.created_at >= date_from
        )

    if date_to is not None:

        query = query.filter(
            AuditLog.created_at <= date_to
        )

    search = normalize_search(
        search
    )

    if search is not None:

        matching_users = (
            db.session.query(User.id)
            .filter(
                or_(
                    User.username.icontains(
                        search,
                        autoescape=True
                    ),

                    User.full_name.icontains(
                        search,
                        autoescape=True
                    )
                )
            )
        )

        matching_actions = [
            action_name

            for action_name, title
            in AUDIT_ACTION_TITLES.items()

            if search.casefold()
            in title.casefold()
        ]

        conditions = [

            AuditLog.action.icontains(
                search,
                autoescape=True
            ),

            AuditLog.details.icontains(
                search,
                autoescape=True
            ),

            AuditLog.user_id.in_(
                matching_users
            ),
        ]

        if matching_actions:

            conditions.append(
                AuditLog.action.in_(
                    matching_actions
                )
            )

        query = query.filter(
            or_(*conditions)
        )

    return query


def get_lifecycle_audit_logs(
    user_id,
    page=1,
    per_page=DEFAULT_PAGE_SIZE,
    action=None,
    status=None,
    actor_id=None,
    entity_type=None,
    entity_id=None,
    date_from=None,
    date_to=None,
    search=None
):
    """Получение журнала с фильтрами и пагинацией."""

    user = get_lifecycle_user(
        user_id
    )

    if not can_view_audit(user):
        raise LifecyclePermissionError(
            "Недостаточно прав для просмотра "
            "журнала жизненного цикла."
        )

    page, per_page = validate_pagination(
        page,
        per_page
    )

    try:

        query = build_lifecycle_audit_query()

        query = apply_audit_filters(
            query=query,

            action=action,

            status=status,

            actor_id=actor_id,

            entity_type=entity_type,

            entity_id=entity_id,

            date_from=date_from,

            date_to=date_to,

            search=search
        )

        pagination = (
            query.order_by(

                AuditLog.created_at.desc(),

                AuditLog.id.desc()

            ).paginate(
                page=page,
                per_page=per_page,
                error_out=False
            )
        )

        return {
            "items": [
                serialize_audit_log(item)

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
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка получения журнала "
            "жизненного цикла."
        )

        raise LifecycleAuditError(
            "Не удалось получить журнал операций."
        ) from error


def get_lifecycle_audit_log(
    user_id,
    audit_id
):
    """Получение подробностей одной записи."""

    user = get_lifecycle_user(
        user_id
    )

    if not can_view_audit(user):
        raise LifecyclePermissionError(
            "Недостаточно прав для просмотра журнала."
        )

    validate_positive_integer(
        audit_id,
        "запись журнала"
    )

    try:

        audit_log = (
            build_lifecycle_audit_query()

            .filter(
                AuditLog.id == audit_id
            )

            .first()
        )

        if audit_log is None:
            raise LifecycleAuditError(
                "Запись журнала не найдена."
            )

        return serialize_audit_log(
            audit_log
        )

    except SQLAlchemyError as error:

        db.session.rollback()

        raise LifecycleAuditError(
            "Не удалось получить запись журнала."
        ) from error


def get_lifecycle_audit_overview(
    user_id
):
    """Сводная статистика журнала."""

    user = get_lifecycle_user(
        user_id
    )

    if not can_view_audit(user):
        raise LifecyclePermissionError(
            "Недостаточно прав для просмотра журнала."
        )

    try:

        query = build_lifecycle_audit_query()

        total = query.count()

        status_rows = (
            query.with_entities(

                AuditLog.status,

                func.count(AuditLog.id)

            )
            .group_by(
                AuditLog.status
            )
            .all()
        )

        action_rows = (
            query.with_entities(

                AuditLog.action,

                func.count(AuditLog.id)

            )
            .group_by(
                AuditLog.action
            )
            .all()
        )

        statuses = dict(status_rows)

        actions = dict(action_rows)

        latest = (
            query.order_by(

                AuditLog.created_at.desc(),

                AuditLog.id.desc()

            )
            .limit(10)
            .all()
        )

        return {
            "total": total,

            "successful": statuses.get(
                "success",
                0
            ),

            "failed": statuses.get(
                "failed",
                0
            ),

            "denied": statuses.get(
                "denied",
                0
            ),

            "warnings": statuses.get(
                "warning",
                0
            ),

            "completed_archives": actions.get(
                "lifecycle_archive_complete",
                0
            ),

            "completed_deletions": actions.get(
                "lifecycle_delete_complete",
                0
            ),

            "status_distribution": [
                {
                    "status": status,

                    "title": get_status_title(
                        status
                    ),

                    "count": count,
                }

                for status, count
                in status_rows
            ],

            "action_distribution": [
                {
                    "action": action,

                    "title": get_action_title(
                        action
                    ),

                    "count": count,
                }

                for action, count
                in sorted(
                    action_rows,

                    key=lambda item: (
                        -item[1],
                        item[0]
                    )
                )
            ],

            "latest_events": [
                serialize_audit_log(item)

                for item in latest
            ],
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка получения статистики аудита."
        )

        raise LifecycleAuditError(
            "Не удалось получить статистику журнала."
        ) from error


def build_timeline_event(
    action,
    title,
    timestamp,
    user_id=None,
    comment=None
):
    """Формирование события истории запроса."""

    if timestamp is None:
        return None

    user = db.session.get(
        User,
        user_id
    ) if user_id is not None else None

    return {
        "action": action,

        "title": title,

        "created_at": serialize_datetime(
            timestamp
        ),

        "user_id": user_id,

        "username": (
            user.username

            if user is not None

            else (
                "Система"
                if user_id is None
                else "Пользователь недоступен"
            )
        ),

        "comment": comment,
    }


def get_request_timeline(
    user_id,
    request_id
):
    """История изменения состояния запроса."""

    user = get_lifecycle_user(
        user_id
    )

    validate_positive_integer(
        request_id,
        "запрос жизненного цикла"
    )

    try:

        lifecycle_request = (
            db.session.query(LifecycleRequest)

            .options(
                joinedload(
                    LifecycleRequest.source
                )
            )

            .filter(
                LifecycleRequest.id == request_id
            )

            .first()
        )

        if not can_view_request(
            user,
            lifecycle_request
        ):
            raise LifecyclePermissionError(
                "Запрос недоступен."
            )

        events = [

            build_timeline_event(
                action="created",

                title="Запрос создан",

                timestamp=(
                    lifecycle_request.requested_at
                ),

                user_id=(
                    lifecycle_request.requested_by_id
                ),

                comment=lifecycle_request.reason
            ),

            build_timeline_event(
                action="approved",

                title="Запрос подтверждён",

                timestamp=(
                    lifecycle_request.approved_at
                ),

                user_id=(
                    lifecycle_request.approved_by_id
                ),

                comment=(
                    lifecycle_request.decision_comment
                )
            ),

            build_timeline_event(
                action="rejected",

                title="Запрос отклонён",

                timestamp=(
                    lifecycle_request.rejected_at
                ),

                user_id=(
                    lifecycle_request.rejected_by_id
                ),

                comment=(
                    lifecycle_request.decision_comment
                )
            ),

            build_timeline_event(
                action="cancelled",

                title="Запрос отменён",

                timestamp=(
                    lifecycle_request.cancelled_at
                ),

                user_id=(
                    lifecycle_request.cancelled_by_id
                ),

                comment=(
                    lifecycle_request.cancellation_reason
                )
            ),

            build_timeline_event(
                action="executing",

                title="Начато исполнение",

                timestamp=(
                    lifecycle_request.execution_started_at
                ),

                user_id=(
                    lifecycle_request.executed_by_id
                )
            ),

            build_timeline_event(
                action="completed",

                title="Операция завершена",

                timestamp=(
                    lifecycle_request.executed_at
                ),

                user_id=(
                    lifecycle_request.executed_by_id
                ),

                comment=(
                    lifecycle_request.result_message
                )
            ),
        ]

        if lifecycle_request.status in (
            "failed",
            "reconciliation_required",
        ):

            events.append(

                build_timeline_event(
                    action=lifecycle_request.status,

                    title=(
                        lifecycle_request.status_title
                    ),

                    timestamp=(
                        lifecycle_request.updated_at
                    ),

                    user_id=(
                        lifecycle_request.executed_by_id
                    ),

                    comment=(
                        lifecycle_request.error_message
                    )
                )
            )

        events = [
            event

            for event in events

            if event is not None
        ]

        events.sort(
            key=lambda event: event["created_at"]
        )

        return events

    except SQLAlchemyError as error:

        db.session.rollback()

        raise LifecycleAuditError(
            "Не удалось получить историю запроса."
        ) from error


def get_audit_filter_options(user_id):
    """Варианты фильтрации для интерфейса."""

    user = get_lifecycle_user(
        user_id
    )

    if not can_view_audit(user):
        raise LifecyclePermissionError(
            "Недостаточно прав для просмотра журнала."
        )

    try:

        action_rows = (
            build_lifecycle_audit_query()

            .with_entities(
                AuditLog.action
            )

            .distinct()

            .all()
        )

        actions = [
            {
                "value": action,

                "label": get_action_title(
                    action
                ),
            }

            for action, in action_rows
        ]

        actions.sort(
            key=lambda item: item["label"]
        )

        return {
            "actions": actions,

            "statuses": [
                {
                    "value": status,

                    "label": title,
                }

                for status, title
                in AUDIT_STATUS_TITLES.items()
            ],

            "entity_types": [
                {
                    "value": entity_type,

                    "label": title,
                }

                for entity_type, title
                in AUDIT_ENTITY_TITLES.items()
            ],
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        raise LifecycleAuditError(
            "Не удалось получить фильтры журнала."
        ) from error
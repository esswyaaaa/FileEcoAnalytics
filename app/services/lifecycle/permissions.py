from functools import wraps

from flask import abort
from flask_login import current_user, login_required

from app.services.lifecycle.constants import (
    READ_ROLES,
    GLOBAL_READ_ROLES,
    REQUEST_ROLES,
    POLICY_MANAGEMENT_ROLES,
    APPROVAL_ROLES,
    EXECUTION_ROLES,
    LifecycleAction,
    LifecycleStatus,
)

from app.services.lifecycle.requests import (
    LifecyclePermissionError,
)


AUDIT_READ_ROLES = (
    "steward",
    "admin",
    "auditor",
)

AUTOMATION_ROLES = (
    "steward",
    "admin",
)


def has_any_role(user, roles):
    """Безопасная проверка роли пользователя."""

    return bool(
        user is not None
        and user.is_authenticated
        and user.is_active
        and user.has_role(*roles)
    )


def can_access_lifecycle(user):
    """Доступ к модулю жизненного цикла."""

    return has_any_role(
        user,
        READ_ROLES
    )


def can_view_all_objects(user):
    """Просмотр объектов всех владельцев."""

    return has_any_role(
        user,
        GLOBAL_READ_ROLES
    )


def can_view_source(user, source):
    """Просмотр конкретного источника."""

    if source is None:
        return False

    if not can_access_lifecycle(user):
        return False

    if can_view_all_objects(user):
        return True

    return source.owner_id == user.id


def can_view_request(user, lifecycle_request):
    """Просмотр конкретного запроса."""

    if lifecycle_request is None:
        return False

    if not can_access_lifecycle(user):
        return False

    if can_view_all_objects(user):
        return True

    if lifecycle_request.source_owner_id != user.id:
        return False

    source = lifecycle_request.source

    return (
        source is None
        or source.owner_id == user.id
    )


def can_view_archive(user, archived_object):
    """Просмотр архивного объекта."""

    if archived_object is None:
        return False

    if not can_access_lifecycle(user):
        return False

    if can_view_all_objects(user):
        return True

    if archived_object.source_owner_id != user.id:
        return False

    source = archived_object.source

    return (
        source is None
        or source.owner_id == user.id
    )


def can_view_policies(user):
    """Просмотр правил хранения."""

    return can_access_lifecycle(user)


def can_manage_policies(user):
    """Создание и изменение правил хранения."""

    return has_any_role(
        user,
        POLICY_MANAGEMENT_ROLES
    )


def can_create_requests(user):
    """Право создания запросов."""

    return has_any_role(
        user,
        REQUEST_ROLES
    )


def can_create_request_for_file(
    user,
    file_object
):
    """Создание запроса для конкретного файла."""

    if not can_create_requests(user):
        return False

    if file_object is None:
        return False

    if not file_object.is_file:
        return False

    if not file_object.is_automatic:
        return False

    if not file_object.is_present:
        return False

    source = file_object.source

    if source is None or not source.is_active:
        return False

    if not can_view_source(user, source):
        return False

    return True


def can_approve_requests(user):
    """Право подтверждения запросов."""

    return has_any_role(
        user,
        APPROVAL_ROLES
    )


def can_approve_request(
    user,
    lifecycle_request
):
    """Подтверждение конкретного запроса."""

    if not can_approve_requests(user):
        return False

    if not can_view_request(
        user,
        lifecycle_request
    ):
        return False

    return (
        lifecycle_request.status
        == LifecycleStatus.PENDING.value
    )


def can_reject_request(
    user,
    lifecycle_request
):
    """Отклонение ожидающего запроса."""

    return can_approve_request(
        user,
        lifecycle_request
    )


def can_cancel_request(
    user,
    lifecycle_request
):
    """Отмена запроса до начала исполнения."""

    if not can_view_request(
        user,
        lifecycle_request
    ):
        return False

    if not can_create_requests(user):
        return False

    if has_any_role(
        user,
        ("steward", "admin")
    ):
        return lifecycle_request.status in (
            LifecycleStatus.PENDING.value,
            LifecycleStatus.APPROVED.value,
        )

    return (
        lifecycle_request.status
        == LifecycleStatus.PENDING.value

        and lifecycle_request.requested_by_id
        == user.id

        and lifecycle_request.source_owner_id
        == user.id
    )


def can_execute_requests(user):
    """Право исполнения подтверждённых операций."""

    return has_any_role(
        user,
        EXECUTION_ROLES
    )


def can_execute_request(
    user,
    lifecycle_request
):
    """Исполнение конкретного запроса."""

    if not can_execute_requests(user):
        return False

    if not can_view_request(
        user,
        lifecycle_request
    ):
        return False

    if lifecycle_request.status != (
        LifecycleStatus.APPROVED.value
    ):
        return False

    if lifecycle_request.approved_by_id is None:
        return False

    if lifecycle_request.approved_at is None:
        return False

    if lifecycle_request.file_object_id is None:
        return False

    if lifecycle_request.source_id is None:
        return False

    return lifecycle_request.action in (
        LifecycleAction.ARCHIVE.value,
        LifecycleAction.DELETE.value,
    )


def can_archive_request(
    user,
    lifecycle_request
):
    """Исполнение запроса архивирования."""

    return (
        can_execute_request(
            user,
            lifecycle_request
        )

        and lifecycle_request.action
        == LifecycleAction.ARCHIVE.value
    )


def can_delete_request(
    user,
    lifecycle_request
):
    """Исполнение запроса удаления."""

    return (
        can_execute_request(
            user,
            lifecycle_request
        )

        and lifecycle_request.action
        == LifecycleAction.DELETE.value
    )


def can_run_automation(user):
    """Запуск автоматического применения правил."""

    return has_any_role(
        user,
        AUTOMATION_ROLES
    )


def can_view_audit(user):
    """Просмотр журнала жизненного цикла."""

    return has_any_role(
        user,
        AUDIT_READ_ROLES
    )


def require_permission(
    allowed,
    message="Недостаточно прав для выполнения операции."
):
    """Обязательная серверная проверка доступа."""

    if not allowed:
        raise LifecyclePermissionError(
            message
        )


def lifecycle_access_required(view_function):
    """Защита маршрутов модуля."""

    @wraps(view_function)
    @login_required
    def wrapped(*args, **kwargs):

        if not can_access_lifecycle(
            current_user
        ):
            abort(403)

        return view_function(
            *args,
            **kwargs
        )

    return wrapped


def lifecycle_permission_required(
    permission_checker
):
    """Защита маршрута конкретным полномочием."""

    def decorator(view_function):

        @wraps(view_function)
        @login_required
        def wrapped(*args, **kwargs):

            if not permission_checker(
                current_user
            ):
                abort(403)

            return view_function(
                *args,
                **kwargs
            )

        return wrapped

    return decorator


def get_lifecycle_permissions(user):
    """Набор полномочий для интерфейса."""

    return {
        "can_access": (
            can_access_lifecycle(user)
        ),

        "can_view_all": (
            can_view_all_objects(user)
        ),

        "can_view_policies": (
            can_view_policies(user)
        ),

        "can_manage_policies": (
            can_manage_policies(user)
        ),

        "can_create_requests": (
            can_create_requests(user)
        ),

        "can_approve_requests": (
            can_approve_requests(user)
        ),

        "can_execute_requests": (
            can_execute_requests(user)
        ),

        "can_run_automation": (
            can_run_automation(user)
        ),

        "can_view_audit": (
            can_view_audit(user)
        ),
    }


def get_request_permissions(
    user,
    lifecycle_request
):
    """Доступные действия для карточки запроса."""

    return {
        "can_view": can_view_request(
            user,
            lifecycle_request
        ),

        "can_approve": can_approve_request(
            user,
            lifecycle_request
        ),

        "can_reject": can_reject_request(
            user,
            lifecycle_request
        ),

        "can_cancel": can_cancel_request(
            user,
            lifecycle_request
        ),

        "can_execute": can_execute_request(
            user,
            lifecycle_request
        ),

        "can_archive": can_archive_request(
            user,
            lifecycle_request
        ),

        "can_delete": can_delete_request(
            user,
            lifecycle_request
        ),
    }
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import LifecycleRequest

from app.services.lifecycle.constants import (
    LifecycleStatus,
    RequestOrigin,
    LifecycleAction,
    APPROVAL_ROLES,
    MAX_COMMENT_LENGTH,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    LifecycleConflictError,
    get_lifecycle_user,
    get_lifecycle_request,
    get_request_file,
    get_current_recommendation,
    ensure_file_not_protected,
    validate_saved_recommendation,
    validate_retention_policy,
    build_policy_snapshot,
    normalize_datetime,
    add_request_audit,
    utc_now,
)


class LifecycleDecisionError(LifecycleRequestError):
    """Ошибка согласования запроса."""


def normalize_comment(
    comment,
    required=False
):
    """Проверка комментария пользователя."""

    if comment is None:
        comment = ""

    if not isinstance(comment, str):
        raise LifecycleDecisionError(
            "Комментарий должен быть строкой."
        )

    comment = comment.strip()

    if required and not comment:
        raise LifecycleDecisionError(
            "Необходимо указать причину решения."
        )

    if len(comment) > MAX_COMMENT_LENGTH:
        raise LifecycleDecisionError(
            f"Комментарий должен содержать "
            f"не более {MAX_COMMENT_LENGTH} символов."
        )

    return comment or None


def can_approve_request(
    user,
    lifecycle_request
):
    """Проверка возможности подтверждения."""

    return (
        user is not None
        and user.is_active
        and user.has_role(*APPROVAL_ROLES)
        and lifecycle_request is not None
        and lifecycle_request.status
        == LifecycleStatus.PENDING.value
    )


def can_reject_request(
    user,
    lifecycle_request
):
    """Проверка возможности отклонения."""

    return can_approve_request(
        user,
        lifecycle_request
    )


def can_cancel_request(
    user,
    lifecycle_request
):
    """Проверка возможности отмены."""

    if (
        user is None
        or not user.is_active
        or lifecycle_request is None
    ):
        return False

    if lifecycle_request.status not in (
        LifecycleStatus.PENDING.value,
        LifecycleStatus.APPROVED.value,
    ):
        return False

    if user.has_role("admin", "steward"):
        return True

    if not user.has_role("owner"):
        return False

    if lifecycle_request.status != (
        LifecycleStatus.PENDING.value
    ):
        return False

    if lifecycle_request.source is None:
        return False

    return (
        lifecycle_request.requested_by_id
        == user.id

        and lifecycle_request.source.owner_id
        == user.id
    )


def require_approval_permission(user):
    """Обязательная проверка права согласования."""

    if not user.has_role(*APPROVAL_ROLES):
        raise LifecyclePermissionError(
            "Подтверждать и отклонять запросы "
            "может только дата-стюард."
        )


def require_pending_status(lifecycle_request):
    """Проверка исходного состояния запроса."""

    if lifecycle_request.status != (
        LifecycleStatus.PENDING.value
    ):
        raise LifecycleConflictError(
            "Запрос больше не находится "
            "в состоянии ожидания подтверждения."
        )


def validate_request_snapshot(
    lifecycle_request,
    user
):
    """Проверка актуальности метаданных запроса."""

    if lifecycle_request.file_object_id is None:
        raise LifecycleConflictError(
            "Исходная запись файла отсутствует."
        )

    file_object = get_request_file(
        user=user,
        file_object_id=(
            lifecycle_request.file_object_id
        )
    )

    source = file_object.source

    if (
        file_object.source_id
        != lifecycle_request.source_id

        or source.owner_id
        != lifecycle_request.source_owner_id

        or source.relative_path
        != lifecycle_request.source_relative_path

        or file_object.relative_path
        != lifecycle_request.relative_path

        or file_object.name
        != lifecycle_request.file_name

        or file_object.size_bytes
        != lifecycle_request.size_bytes

        or file_object.checksum.lower()
        != lifecycle_request.checksum.lower()

        or normalize_datetime(
            file_object.modified_at
        )
        != normalize_datetime(
            lifecycle_request.file_modified_at
        )
    ):
        raise LifecycleConflictError(
            "Метаданные файла или его источника "
            "изменились после создания запроса. "
            "Отмените запрос и создайте новый."
        )

    return file_object


def validate_request_before_approval(
    lifecycle_request,
    user
):
    """Повторная проверка основания запроса."""

    file_object = validate_request_snapshot(
        lifecycle_request=lifecycle_request,
        user=user
    )

    origin = lifecycle_request.origin

    # 1. Запрос из аналитических рекомендаций.

    if origin == RequestOrigin.RECOMMENDATION.value:

        recommendation = (
            validate_saved_recommendation(
                file_object=file_object,
                user=user,
                analysis_id=(
                    lifecycle_request.analysis_id
                )
            )
        )

        if recommendation["action"] != (
            lifecycle_request.action
        ):
            raise LifecycleConflictError(
                "Рекомендуемое действие изменилось."
            )

    # 2. Запрос по правилу хранения.

    elif origin == RequestOrigin.RETENTION.value:

        if lifecycle_request.action != (
            LifecycleAction.ARCHIVE.value
        ):
            raise LifecycleConflictError(
                "Правила хранения не могут "
                "инициировать удаление."
            )

        if lifecycle_request.policy_id is None:
            raise LifecycleConflictError(
                "Исходное правило хранения "
                "больше не существует."
            )

        policy = validate_retention_policy(
            file_object=file_object,
            policy_id=lifecycle_request.policy_id
        )

        current_snapshot = build_policy_snapshot(
            policy
        )

        if current_snapshot != (
            lifecycle_request.policy_snapshot
        ):
            raise LifecycleConflictError(
                "Правило хранения изменилось "
                "после создания запроса."
            )

        recommendation = get_current_recommendation(
            file_object
        )

        ensure_file_not_protected(
            recommendation
        )

    # 3. Ручной запрос пользователя.

    elif origin == RequestOrigin.MANUAL.value:

        recommendation = get_current_recommendation(
            file_object
        )

        ensure_file_not_protected(
            recommendation
        )

    else:
        raise LifecycleDecisionError(
            "Неизвестный источник запроса."
        )

    return file_object


def save_request_decision(
    lifecycle_request,
    user_id,
    expected_status,
    new_status,
    values,
    audit_action,
    extra_details=None
):
    """Атомарное изменение статуса и запись аудита."""

    request_id = lifecycle_request.id

    update_values = dict(values)

    update_values.update({
        "status": new_status,
        "updated_at": utc_now(),
    })

    try:

        statement = (
            update(LifecycleRequest)
            .where(
                LifecycleRequest.id
                == request_id,

                LifecycleRequest.status
                == expected_status
            )
            .values(**update_values)
            .execution_options(
                synchronize_session=False
            )
        )

        result = db.session.execute(
            statement
        )

        if result.rowcount != 1:
            raise LifecycleConflictError(
                "Состояние запроса уже изменилось. "
                "Обновите страницу."
            )

        db.session.refresh(
            lifecycle_request
        )

        details = {
            "previous_status": expected_status,
            "new_status": new_status,
        }

        if extra_details is not None:
            details.update(extra_details)

        add_request_audit(
            lifecycle_request=lifecycle_request,
            user_id=user_id,
            action=audit_action,
            status="success",
            extra_details=details
        )

        db.session.commit()

    except LifecycleRequestError:

        db.session.rollback()

        raise

    except SQLAlchemyError as error:

        db.session.rollback()

        raise LifecycleDecisionError(
            "Не удалось сохранить решение "
            "в базе данных."
        ) from error

    except Exception:

        db.session.rollback()

        raise

    return lifecycle_request


def approve_request(
    user_id,
    request_id,
    comment=None
):
    """Подтверждение запроса дата-стюардом."""

    user = get_lifecycle_user(
        user_id
    )

    require_approval_permission(
        user
    )

    comment = normalize_comment(
        comment
    )

    lifecycle_request = get_lifecycle_request(
        user_id=user.id,
        request_id=request_id
    )

    require_pending_status(
        lifecycle_request
    )

    # Проверяем, что файл и основание
    # запроса остаются актуальными.

    validate_request_before_approval(
        lifecycle_request=lifecycle_request,
        user=user
    )

    return save_request_decision(
        lifecycle_request=lifecycle_request,

        user_id=user.id,

        expected_status=(
            LifecycleStatus.PENDING.value
        ),

        new_status=(
            LifecycleStatus.APPROVED.value
        ),

        values={
            "approved_by_id": user.id,
            "approved_at": utc_now(),
            "decision_comment": comment,
        },

        audit_action=(
            "lifecycle_request_approve"
        ),

        extra_details={
            "comment": comment,
        }
    )


def reject_request(
    user_id,
    request_id,
    comment
):
    """Отклонение запроса дата-стюардом."""

    user = get_lifecycle_user(
        user_id
    )

    require_approval_permission(
        user
    )

    comment = normalize_comment(
        comment,
        required=True
    )

    lifecycle_request = get_lifecycle_request(
        user_id=user.id,
        request_id=request_id
    )

    require_pending_status(
        lifecycle_request
    )

    return save_request_decision(
        lifecycle_request=lifecycle_request,

        user_id=user.id,

        expected_status=(
            LifecycleStatus.PENDING.value
        ),

        new_status=(
            LifecycleStatus.REJECTED.value
        ),

        values={
            "rejected_by_id": user.id,
            "rejected_at": utc_now(),
            "decision_comment": comment,
        },

        audit_action=(
            "lifecycle_request_reject"
        ),

        extra_details={
            "comment": comment,
        }
    )


def cancel_request(
    user_id,
    request_id,
    reason
):
    """Отмена запроса до начала исполнения."""

    user = get_lifecycle_user(
        user_id
    )

    reason = normalize_comment(
        reason,
        required=True
    )

    lifecycle_request = get_lifecycle_request(
        user_id=user.id,
        request_id=request_id
    )

    if lifecycle_request.status not in (
        LifecycleStatus.PENDING.value,
        LifecycleStatus.APPROVED.value,
    ):
        raise LifecycleConflictError(
            "Запрос нельзя отменить "
            "в текущем состоянии."
        )

    if not can_cancel_request(
        user,
        lifecycle_request
    ):
        raise LifecyclePermissionError(
            "Недостаточно прав "
            "для отмены запроса."
        )

    previous_status = lifecycle_request.status

    return save_request_decision(
        lifecycle_request=lifecycle_request,

        user_id=user.id,

        expected_status=previous_status,

        new_status=(
            LifecycleStatus.CANCELLED.value
        ),

        values={
            "cancelled_by_id": user.id,
            "cancelled_at": utc_now(),
            "cancellation_reason": reason,
        },

        audit_action=(
            "lifecycle_request_cancel"
        ),

        extra_details={
            "reason": reason,
        }
    )


def get_available_request_actions(
    user_id,
    request_id
):
    """Доступные пользователю действия над запросом."""

    user = get_lifecycle_user(
        user_id
    )

    lifecycle_request = get_lifecycle_request(
        user_id=user.id,
        request_id=request_id
    )

    return {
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

        "can_execute": (
            user.has_role("admin")

            and lifecycle_request.status
            == LifecycleStatus.APPROVED.value
        ),
    }
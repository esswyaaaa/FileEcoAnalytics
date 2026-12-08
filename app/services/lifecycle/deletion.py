import os

from flask import current_app
from sqlalchemy import update

from app.extensions import db

from app.models import (
    LifecycleRequest,
    FileObject,
)

from app.services.lifecycle.constants import (
    LifecycleAction,
    LifecycleStatus,
    RequestOrigin,
    EXECUTION_ROLES,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    LifecycleConflictError,
    get_lifecycle_user,
    get_lifecycle_request,
    add_request_audit,
    utc_now,
)

from app.services.lifecycle.decisions import (
    validate_request_before_approval,
)

from app.services.lifecycle.filesystem import (
    validate_physical_file,
    ensure_file_unchanged,
)

from app.services.lifecycle.archiving import (
    update_parent_directory_sizes,
)


class LifecycleDeletionError(LifecycleRequestError):
    """Ошибка физического удаления файла."""


def require_deletion_permission(user):
    """Проверка полномочий исполнителя."""

    if (
        user is None
        or not user.is_active
        or not user.has_role(*EXECUTION_ROLES)
    ):
        raise LifecyclePermissionError(
            "Выполнять физическое удаление "
            "может только администратор."
        )


def validate_deletion_request(lifecycle_request):
    """Проверка запроса на удаление."""

    if lifecycle_request.action != (
        LifecycleAction.DELETE.value
    ):
        raise LifecycleDeletionError(
            "Запрос не предназначен "
            "для удаления файла."
        )

    if lifecycle_request.status != (
        LifecycleStatus.APPROVED.value
    ):
        raise LifecycleConflictError(
            "Удаление допускается только "
            "после подтверждения запроса."
        )

    if (
        lifecycle_request.approved_by_id is None
        or lifecycle_request.approved_at is None
    ):
        raise LifecycleConflictError(
            "Отсутствует подтверждение "
            "уполномоченного пользователя."
        )

    if lifecycle_request.origin == (
        RequestOrigin.RETENTION.value
    ):
        raise LifecycleDeletionError(
            "Автоматическое удаление "
            "по правилам хранения запрещено."
        )

    if lifecycle_request.archived_object is not None:
        raise LifecycleConflictError(
            "Запрос связан с архивной копией."
        )

    if lifecycle_request.file_object_id is None:
        raise LifecycleConflictError(
            "Исходная запись объекта отсутствует."
        )

    if lifecycle_request.source_id is None:
        raise LifecycleConflictError(
            "Источник данных отсутствует."
        )


def validate_deletion_object(lifecycle_request):
    """Проверка записи инвентаризации."""

    file_object = db.session.get(
        FileObject,
        lifecycle_request.file_object_id
    )

    if file_object is None:
        raise LifecycleConflictError(
            "Объект инвентаризации не найден."
        )

    if not file_object.is_file:
        raise LifecycleDeletionError(
            "Физическое удаление каталогов "
            "не поддерживается."
        )

    if not file_object.is_automatic:
        raise LifecycleDeletionError(
            "Удаление допускается только "
            "для проинвентаризированных файлов."
        )

    if not file_object.is_present:
        raise LifecycleConflictError(
            "Физический файл уже отсутствует."
        )

    if (
        file_object.source_id
        != lifecycle_request.source_id

        or file_object.name
        != lifecycle_request.file_name

        or file_object.relative_path
        != lifecycle_request.relative_path

        or file_object.size_bytes
        != lifecycle_request.size_bytes

        or file_object.checksum
        != lifecycle_request.checksum
    ):
        raise LifecycleConflictError(
            "Метаданные объекта изменились "
            "после создания запроса."
        )

    source = file_object.source

    if source is None or not source.is_active:
        raise LifecycleConflictError(
            "Источник данных недоступен "
            "или отключён."
        )

    if (
        source.owner_id
        != lifecycle_request.source_owner_id

        or source.relative_path
        != lifecycle_request.source_relative_path
    ):
        raise LifecycleConflictError(
            "Параметры источника данных изменились."
        )

    return file_object


def begin_deletion_execution(
    lifecycle_request,
    user_id
):
    """Атомарное резервирование запроса."""

    request_id = lifecycle_request.id

    try:

        statement = (
            update(LifecycleRequest)
            .where(
                LifecycleRequest.id
                == request_id,

                LifecycleRequest.status
                == LifecycleStatus.APPROVED.value,

                LifecycleRequest.action
                == LifecycleAction.DELETE.value,

                LifecycleRequest.approved_by_id
                .is_not(None),

                LifecycleRequest.approved_at
                .is_not(None)
            )
            .values(
                status=(
                    LifecycleStatus.EXECUTING.value
                ),

                executed_by_id=user_id,

                execution_started_at=utc_now(),

                updated_at=utc_now(),

                error_message=None
            )
            .execution_options(
                synchronize_session=False
            )
        )

        result = db.session.execute(
            statement
        )

        if result.rowcount != 1:
            raise LifecycleConflictError(
                "Запрос уже изменён "
                "другим пользователем."
            )

        db.session.refresh(
            lifecycle_request
        )

        add_request_audit(
            lifecycle_request=lifecycle_request,

            user_id=user_id,

            action="lifecycle_delete_start",

            status="success",

            extra_details={
                "file_name": (
                    lifecycle_request.file_name
                ),

                "size_bytes": (
                    lifecycle_request.size_bytes
                ),

                "checksum": (
                    lifecycle_request.checksum
                ),
            }
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    return lifecycle_request


def validate_execution_state(
    lifecycle_request,
    user_id
):
    """Проверка состояния исполняемого запроса."""

    db.session.refresh(
        lifecycle_request
    )

    if lifecycle_request.status != (
        LifecycleStatus.EXECUTING.value
    ):
        raise LifecycleConflictError(
            "Запрос больше не находится "
            "в состоянии исполнения."
        )

    if lifecycle_request.executed_by_id != user_id:
        raise LifecyclePermissionError(
            "Запрос зарезервирован "
            "другим исполнителем."
        )

    if (
        lifecycle_request.approved_by_id is None
        or lifecycle_request.approved_at is None
    ):
        raise LifecycleConflictError(
            "Подтверждение запроса отсутствует."
        )

    if lifecycle_request.action != (
        LifecycleAction.DELETE.value
    ):
        raise LifecycleConflictError(
            "Тип операции изменился."
        )


def finalize_deletion_execution(
    lifecycle_request,
    user_id
):
    """Обновление каталога и истории операций."""

    try:

        validate_execution_state(
            lifecycle_request,
            user_id
        )

        file_object = validate_deletion_object(
            lifecycle_request
        )

        completed_at = utc_now()

        # Уменьшаем суммарные размеры
        # родительских каталогов.

        update_parent_directory_sizes(
            file_object
        )

        # Запись инвентаризации сохраняется.
        # История версий не удаляется.

        file_object.is_present = False

        lifecycle_request.status = (
            LifecycleStatus.COMPLETED.value
        )

        lifecycle_request.executed_at = (
            completed_at
        )

        lifecycle_request.updated_at = (
            completed_at
        )

        lifecycle_request.error_message = None

        lifecycle_request.result_message = (
            "Физический файл успешно удалён. "
            "Метаданные и история объекта "
            "сохранены."
        )

        add_request_audit(
            lifecycle_request=lifecycle_request,

            user_id=user_id,

            action="lifecycle_delete_complete",

            status="success",

            extra_details={
                "file_object_id": file_object.id,

                "file_name": file_object.name,

                "relative_path": (
                    file_object.relative_path
                ),

                "checksum": file_object.checksum,

                "released_logical_bytes": (
                    lifecycle_request.size_bytes
                ),

                "physical_file_removed": True,

                "metadata_preserved": True,
            }
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    return lifecycle_request


def record_deletion_failure(
    request_id,
    user_id,
    reconciliation_required=False
):
    """Регистрация ошибки удаления."""

    db.session.rollback()

    try:

        lifecycle_request = db.session.get(
            LifecycleRequest,
            request_id
        )

        if lifecycle_request is None:
            return

        if lifecycle_request.status == (
            LifecycleStatus.COMPLETED.value
        ):
            return

        if lifecycle_request.status != (
            LifecycleStatus.EXECUTING.value
        ):
            return

        if reconciliation_required:

            lifecycle_request.status = (
                LifecycleStatus
                .RECONCILIATION_REQUIRED.value
            )

            lifecycle_request.error_message = (
                "Операция удаления прервана. "
                "Необходимо проверить наличие "
                "физического файла и состояние "
                "записи инвентаризации."
            )

        else:

            lifecycle_request.status = (
                LifecycleStatus.FAILED.value
            )

            lifecycle_request.error_message = (
                "Удаление не выполнено. "
                "Физическое удаление файла "
                "не было начато."
            )

        lifecycle_request.updated_at = utc_now()

        add_request_audit(
            lifecycle_request=lifecycle_request,

            user_id=user_id,

            action="lifecycle_delete_failed",

            status="failed",

            extra_details={
                "reconciliation_required": (
                    reconciliation_required
                ),
            }
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        current_app.logger.exception(
            "Не удалось сохранить состояние "
            "прерванного удаления."
        )


def execute_deletion_request(
    user_id,
    request_id
):
    """Полное исполнение запроса на удаление."""

    user = get_lifecycle_user(
        user_id
    )

    require_deletion_permission(
        user
    )

    lifecycle_request = get_lifecycle_request(
        user_id=user.id,
        request_id=request_id
    )

    validate_deletion_request(
        lifecycle_request
    )

    validate_deletion_object(
        lifecycle_request
    )

    # Проверяем актуальность основания
    # для выполнения операции.

    validate_request_before_approval(
        lifecycle_request=lifecycle_request,
        user=user
    )

    # Проверяем физический файл
    # и его контрольную сумму.

    source_path, source_fingerprint = (
        validate_physical_file(
            lifecycle_request
        )
    )

    # Резервируем запрос за исполнителем.

    begin_deletion_execution(
        lifecycle_request=lifecycle_request,
        user_id=user_id
    )

    removal_started = False

    try:

        validate_execution_state(
            lifecycle_request,
            user_id
        )

        user = get_lifecycle_user(
            user_id
        )

        require_deletion_permission(
            user
        )

        validate_deletion_object(
            lifecycle_request
        )

        validate_request_before_approval(
            lifecycle_request=lifecycle_request,
            user=user
        )

        # Проверяем согласованность размеров
        # каталогов до необратимой операции.
        # Изменения пока не сохраняются.

        file_object = validate_deletion_object(
            lifecycle_request
        )

        update_parent_directory_sizes(
            file_object
        )

        db.session.rollback()

        validate_execution_state(
            lifecycle_request,
            user_id
        )

        # Повторно разрешаем путь и проверяем,
        # что файл не был заменён.

        current_path, current_fingerprint = (
            validate_physical_file(
                lifecycle_request
            )
        )

        if (
            current_path != source_path
            or current_fingerprint
            != source_fingerprint
        ):
            raise LifecycleConflictError(
                "Исходный файл изменился "
                "после начала исполнения."
            )

        ensure_file_unchanged(
            source_path,
            source_fingerprint
        )

        # После этого момента ошибка требует
        # проверки фактического состояния файла.

        removal_started = True

        source_path.unlink()

        if os.path.lexists(source_path):
            raise LifecycleConflictError(
                "По исходному пути обнаружен "
                "объект после удаления."
            )

        return finalize_deletion_execution(
            lifecycle_request=lifecycle_request,
            user_id=user_id
        )

    except Exception as error:

        current_app.logger.exception(
            "Ошибка удаления по запросу %s.",
            request_id
        )

        record_deletion_failure(
            request_id=request_id,

            user_id=user_id,

            reconciliation_required=(
                removal_started
            )
        )

        if isinstance(
            error,
            LifecycleRequestError
        ):
            raise

        raise LifecycleDeletionError(
            "Не удалось завершить удаление. "
            "Проверьте состояние запроса."
        ) from error
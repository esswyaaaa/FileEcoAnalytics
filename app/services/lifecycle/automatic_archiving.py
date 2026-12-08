
"""Пакетное исполнение согласованных запросов на архивирование."""

from datetime import datetime, timezone
from time import perf_counter

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import LifecycleRequest

from app.models.user import User

from app.models.retention_policy import RetentionPolicy

from app.services.lifecycle.constants import (
    LifecycleAction,
    LifecycleStatus,
    RequestOrigin,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
)

from app.services.lifecycle.decisions import (
    validate_request_before_approval,
)

from app.services.lifecycle.expiration import (
    evaluate_file_expiration,
)

from app.services.lifecycle.archiving import (
    execute_archive_request,
)


# ==========================================================
# Настройки пакетной обработки
# ==========================================================

DEFAULT_BATCH_LIMIT = 100

MAX_BATCH_LIMIT = 1000


# ==========================================================
# Исключения
# ==========================================================

class AutomaticArchivingError(LifecycleRequestError):
    """Ошибка автоматического архивирования."""


# ==========================================================
# Вспомогательные функции
# ==========================================================

def utc_now():
    """Текущее время UTC."""

    return datetime.now(timezone.utc)


def validate_batch_limit(batch_limit):
    """Проверка допустимого размера пакета."""

    if isinstance(batch_limit, bool):

        raise AutomaticArchivingError(
            "Некорректный размер пакета."
        )

    if not isinstance(batch_limit, int):

        raise AutomaticArchivingError(
            "Размер пакета должен быть целым числом."
        )

    if not 1 <= batch_limit <= MAX_BATCH_LIMIT:

        raise AutomaticArchivingError(
            f"Размер пакета должен находиться "
            f"в диапазоне от 1 до {MAX_BATCH_LIMIT}."
        )

    return batch_limit


def get_execution_user(user_id):
    """Получение администратора, выполняющего обработку."""

    if (
        isinstance(user_id, bool)
        or not isinstance(user_id, int)
        or user_id <= 0
    ):

        raise LifecyclePermissionError(
            "Некорректный идентификатор пользователя."
        )

    user = db.session.get(
        User,
        user_id,
    )

    if (
        user is None
        or not user.is_active
        or not user.has_role("admin")
    ):

        raise LifecyclePermissionError(
            "Автоматическое архивирование доступно "
            "только действующему администратору."
        )

    return user


# ==========================================================
# Получение кандидатов
# ==========================================================

def build_automatic_archiving_query(source_id=None):
    """Запрос согласованных операций по правилам хранения."""

    query = (
        LifecycleRequest.query
        .join(
            RetentionPolicy,
            LifecycleRequest.policy_id
            == RetentionPolicy.id,
        )
        .filter(
            LifecycleRequest.status
            == LifecycleStatus.APPROVED.value,

            LifecycleRequest.action
            == LifecycleAction.ARCHIVE.value,

            LifecycleRequest.origin
            == RequestOrigin.RETENTION.value,

            LifecycleRequest.approved_by_id.isnot(None),

            LifecycleRequest.approved_at.isnot(None),

            LifecycleRequest.file_object_id.isnot(None),

            LifecycleRequest.source_id.isnot(None),

            RetentionPolicy.is_active.is_(True),

            RetentionPolicy.automatic_archive.is_(True),

            RetentionPolicy.expiration_action
            == "archive",
        )
    )

    if source_id is not None:

        if (
            isinstance(source_id, bool)
            or not isinstance(source_id, int)
            or source_id <= 0
        ):

            raise AutomaticArchivingError(
                "Некорректный идентификатор источника."
            )

        query = query.filter(
            LifecycleRequest.source_id == source_id
        )

    return query


def get_automatic_archiving_candidates(
    user_id,
    source_id=None,
):
    """Получение идентификаторов потенциальных кандидатов."""

    get_execution_user(user_id)

    query = build_automatic_archiving_query(
        source_id=source_id,
    )

    rows = (
        query
        .with_entities(LifecycleRequest.id)
        .order_by(
            LifecycleRequest.approved_at.asc(),
            LifecycleRequest.id.asc(),
        )
        .all()
    )

    return [
        row.id
        for row in rows
    ]


# ==========================================================
# Проверка кандидата
# ==========================================================

def validate_automatic_archive_request(
    lifecycle_request,
    user,
):
    """Проверка возможности автоматического исполнения."""

    if lifecycle_request is None:

        raise AutomaticArchivingError(
            "Запрос не найден."
        )

    if lifecycle_request.status != (
        LifecycleStatus.APPROVED.value
    ):

        raise AutomaticArchivingError(
            "Запрос не находится в подтверждённом состоянии."
        )

    if lifecycle_request.action != (
        LifecycleAction.ARCHIVE.value
    ):

        raise AutomaticArchivingError(
            "Автоматическое удаление запрещено."
        )

    if lifecycle_request.origin != (
        RequestOrigin.RETENTION.value
    ):

        raise AutomaticArchivingError(
            "Запрос создан не на основании правила хранения."
        )

    if (
        lifecycle_request.approved_by_id is None
        or lifecycle_request.approved_at is None
    ):

        raise AutomaticArchivingError(
            "Подтверждение запроса отсутствует."
        )

    if lifecycle_request.policy_id is None:

        raise AutomaticArchivingError(
            "Исходное правило хранения отсутствует."
        )

    policy = db.session.get(
        RetentionPolicy,
        lifecycle_request.policy_id,
    )

    if policy is None:

        raise AutomaticArchivingError(
            "Правило хранения не найдено."
        )

    if not policy.is_active:

        raise AutomaticArchivingError(
            "Правило хранения отключено."
        )

    if not policy.automatic_archive:

        raise AutomaticArchivingError(
            "Автоматическое архивирование отключено."
        )

    if policy.expiration_action != "archive":

        raise AutomaticArchivingError(
            "Правило не предусматривает архивирование."
        )

    # Повторно используем существующий механизм проверки
    # метаданных, основания запроса и защищённых файлов.

    file_object = validate_request_before_approval(
        lifecycle_request=lifecycle_request,
        user=user,
    )

    if (
        file_object.source is None
        or not file_object.source.is_active
    ):

        raise AutomaticArchivingError(
            "Источник данных недоступен или отключён."
        )

    # Повторно проверяем срок хранения.

    expiration = evaluate_file_expiration(
        file_object=file_object,
        policy=policy,
        reference_time=utc_now(),
        lookup_policy=False,
    )

    if not expiration.get("is_eligible"):

        raise AutomaticArchivingError(
            "Файл не соответствует условиям "
            "жизненного цикла."
        )

    if not expiration.get("is_expired"):

        raise AutomaticArchivingError(
            "Срок хранения файла не истёк."
        )

    if not expiration.get("archive_candidate"):

        raise AutomaticArchivingError(
            "Файл не является кандидатом "
            "на архивирование."
        )

    if not expiration.get("automatic_archive"):

        raise AutomaticArchivingError(
            "Автоматическое архивирование "
            "для файла недоступно."
        )

    return file_object


# ==========================================================
# Формирование результатов
# ==========================================================

def build_candidate_result(lifecycle_request):
    """Формирование сведений об обрабатываемом запросе."""

    return {
        "request_id": lifecycle_request.id,
        "file_object_id": lifecycle_request.file_object_id,
        "source_id": lifecycle_request.source_id,
        "source_name": lifecycle_request.source_name,
        "file_name": lifecycle_request.file_name,
        "relative_path": lifecycle_request.relative_path,
        "policy_id": lifecycle_request.policy_id,
        "size_bytes": lifecycle_request.size_bytes,
        "archive_id": None,
        "archive_size_bytes": None,
        "size_difference_bytes": None,
        "status": "pending",
        "message": "",
    }


def build_batch_result(
    user_id,
    source_id,
    dry_run,
    batch_limit,
):
    """Начальное состояние пакетной обработки."""

    return {
        "user_id": user_id,
        "source_id": source_id,
        "dry_run": dry_run,
        "batch_limit": batch_limit,

        "started_at": utc_now().isoformat(),
        "finished_at": None,
        "duration_seconds": 0.0,

        "status": "running",

        "total_candidates": 0,
        "selected_candidates": 0,
        "processed_candidates": 0,
        "remaining_candidates": 0,

        "ready_candidates": 0,
        "completed_archives": 0,
        "skipped_candidates": 0,
        "failed_candidates": 0,
        "reconciliation_required": 0,

        "ready_size_bytes": 0,
        "original_size_bytes": 0,
        "archive_size_bytes": 0,
        "size_difference_bytes": 0,

        "completed_request_ids": [],
        "results": [],
    }


# ==========================================================
# Обработка одного запроса
# ==========================================================

def process_automatic_archive_request(
    user_id,
    request_id,
    dry_run=True,
):
    """Проверка и исполнение отдельного запроса."""

    if not isinstance(dry_run, bool):

        raise AutomaticArchivingError(
            "Некорректный режим обработки."
        )

    db.session.expire_all()

    user = get_execution_user(user_id)

    lifecycle_request = db.session.get(
        LifecycleRequest,
        request_id,
    )

    if lifecycle_request is None:

        return {
            "request_id": request_id,
            "size_bytes": 0,
            "status": "skipped",
            "message": "Запрос больше не существует.",
        }

    result = build_candidate_result(
        lifecycle_request
    )

    # ------------------------------------------------------
    # Проверка возможности исполнения
    # ------------------------------------------------------

    try:

        validate_automatic_archive_request(
            lifecycle_request=lifecycle_request,
            user=user,
        )

    except LifecyclePermissionError:

        db.session.rollback()

        raise

    except LifecycleRequestError as error:

        db.session.rollback()

        result["status"] = "skipped"

        result["message"] = str(error)

        return result

    # ------------------------------------------------------
    # Предварительный режим
    # ------------------------------------------------------

    if dry_run:

        result["status"] = "ready"

        result["message"] = (
            "Запрос прошёл предварительную проверку. "
            "Физическое архивирование не выполнялось."
        )

        return result

    # ------------------------------------------------------
    # Физическое архивирование
    # ------------------------------------------------------

    execution_error = None

    try:

        execute_archive_request(
            user_id=user_id,
            request_id=request_id,
        )

    except LifecyclePermissionError:

        db.session.rollback()

        raise

    except LifecycleRequestError as error:

        db.session.rollback()

        execution_error = str(error)

    # ------------------------------------------------------
    # Проверка фактического результата
    # ------------------------------------------------------

    db.session.expire_all()

    lifecycle_request = db.session.get(
        LifecycleRequest,
        request_id,
    )

    if lifecycle_request is None:

        result["status"] = "reconciliation_required"

        result["message"] = (
            "Не удалось получить итоговое состояние запроса."
        )

        return result

    if lifecycle_request.status == (
        LifecycleStatus.RECONCILIATION_REQUIRED.value
    ):

        result["status"] = "reconciliation_required"

        result["message"] = (
            lifecycle_request.error_message
            or execution_error
            or "Необходима сверка состояния файловой системы."
        )

        return result

    if lifecycle_request.status == (
        LifecycleStatus.COMPLETED.value
    ):

        archived_object = lifecycle_request.archived_object

        if (
            archived_object is None
            or not archived_object.is_archived
            or not archived_object.is_verified
        ):

            result["status"] = "reconciliation_required"

            result["message"] = (
                "Завершение запроса не подтверждено "
                "корректной архивной записью."
            )

            return result

        result["status"] = "completed"

        result["archive_id"] = archived_object.id

        result["archive_size_bytes"] = (
            archived_object.archive_size_bytes
        )

        result["size_difference_bytes"] = (
            archived_object.size_difference_bytes
        )

        result["message"] = (
            lifecycle_request.result_message
            or "Файл успешно архивирован."
        )

        return result

    result["status"] = "failed"

    result["message"] = (
        lifecycle_request.error_message
        or execution_error
        or "Успешное архивирование не подтверждено."
    )

    return result


# ==========================================================
# Накопление статистики
# ==========================================================

def register_candidate_result(
    batch_result,
    candidate_result,
):
    """Обновление итоговых показателей пакета."""

    batch_result["results"].append(
        candidate_result
    )

    batch_result["processed_candidates"] += 1

    status = candidate_result["status"]

    if status == "ready":

        batch_result["ready_candidates"] += 1

        batch_result["ready_size_bytes"] += (
            candidate_result["size_bytes"]
        )

    elif status == "completed":

        batch_result["completed_archives"] += 1

        batch_result["completed_request_ids"].append(
            candidate_result["request_id"]
        )

        batch_result["original_size_bytes"] += (
            candidate_result["size_bytes"]
        )

        batch_result["archive_size_bytes"] += (
            candidate_result["archive_size_bytes"]
        )

        batch_result["size_difference_bytes"] += (
            candidate_result["size_difference_bytes"]
        )

    elif status == "skipped":

        batch_result["skipped_candidates"] += 1

    elif status == "reconciliation_required":

        batch_result["reconciliation_required"] += 1

    else:

        batch_result["failed_candidates"] += 1


# ==========================================================
# Основная функция автоматического архивирования
# ==========================================================

def run_automatic_archiving(
    user_id,
    source_id=None,
    dry_run=True,
    batch_limit=DEFAULT_BATCH_LIMIT,
):
    """Пакетная обработка подтверждённых запросов."""

    if not isinstance(dry_run, bool):

        raise AutomaticArchivingError(
            "Некорректный режим обработки."
        )

    validate_batch_limit(batch_limit)

    get_execution_user(user_id)

    started = perf_counter()

    result = build_batch_result(
        user_id=user_id,
        source_id=source_id,
        dry_run=dry_run,
        batch_limit=batch_limit,
    )

    try:

        candidate_ids = (
            get_automatic_archiving_candidates(
                user_id=user_id,
                source_id=source_id,
            )
        )

        result["total_candidates"] = len(
            candidate_ids
        )

        selected_ids = candidate_ids[:batch_limit]

        result["selected_candidates"] = len(
            selected_ids
        )

        for request_id in selected_ids:

            candidate_result = (
                process_automatic_archive_request(
                    user_id=user_id,
                    request_id=request_id,
                    dry_run=dry_run,
                )
            )

            register_candidate_result(
                batch_result=result,
                candidate_result=candidate_result,
            )

            # При неопределённом состоянии прекращаем
            # пакетную обработку до проверки администратором.

            if candidate_result["status"] == (
                "reconciliation_required"
            ):

                result["status"] = "interrupted"

                break

    except LifecyclePermissionError:

        db.session.rollback()

        raise

    except Exception:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка пакетного автоматического архивирования."
        )

        result["status"] = "interrupted"

        result["message"] = (
            "Пакетная обработка прервана. "
            "Необходимо проверить журнал и состояние запросов."
        )

    finally:

        result["finished_at"] = utc_now().isoformat()

        result["duration_seconds"] = round(
            perf_counter() - started,
            6,
        )

        result["remaining_candidates"] = max(
            0,
            result["total_candidates"]
            - result["processed_candidates"],
        )

    if result["status"] != "interrupted":

        if result["failed_candidates"] > 0:

            result["status"] = "completed_with_errors"

        elif result["remaining_candidates"] > 0:

            result["status"] = "batch_completed"

        else:

            result["status"] = "completed"

    result["audit_saved"] = None

    if not dry_run:

        from app.services.lifecycle.automatic_archive_audit import (
            save_automatic_archive_audit,
        )

        result["audit_saved"] = (
            save_automatic_archive_audit(result)
        )

        if not result["audit_saved"]:

            result["status"] = "completed_with_errors"

    return result


# ==========================================================
# Предварительный просмотр
# ==========================================================

def preview_automatic_archiving(
    user_id,
    source_id=None,
    batch_limit=DEFAULT_BATCH_LIMIT,
):
    """Предварительная проверка без физических операций."""

    return run_automatic_archiving(
        user_id=user_id,
        source_id=source_id,
        dry_run=True,
        batch_limit=batch_limit,
    )


# ==========================================================
# Сводные показатели автоматического исполнения
# ==========================================================

def get_automatic_archiving_overview(
    user_id,
    source_id=None,
):
    """Получение сводной информации о кандидатах."""

    get_execution_user(user_id)

    try:

        query = build_automatic_archiving_query(
            source_id=source_id,
        )

        candidates = query.all()

        return {
            "source_id": source_id,
            "checked_at": utc_now().isoformat(),

            "total_candidates": len(candidates),

            "candidate_size_bytes": sum(
                item.size_bytes
                for item in candidates
            ),

            "default_batch_limit": DEFAULT_BATCH_LIMIT,

            "max_batch_limit": MAX_BATCH_LIMIT,
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        raise AutomaticArchivingError(
            "Не удалось получить показатели "
            "автоматического архивирования."
        ) from error

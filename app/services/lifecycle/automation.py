from datetime import datetime, timezone
import json

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import (
    AuditLog,
    FileObject,
    RetentionPolicy,
)

from app.services.lifecycle.constants import (
    LifecycleAction,
    LifecycleStatus,
    RetentionAction,
)

from app.services.lifecycle.expiration import (
    get_expiration_report,
    get_automatic_archive_candidates,
    evaluate_file_expiration,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    LifecycleConflictError,
    get_lifecycle_user,
    get_request_file,
    get_active_request,
    get_current_recommendation,
    ensure_file_not_protected,
    create_retention_request,
    validate_identifier,
)


AUTOMATION_ROLES = (
    "steward",
    "admin",
)

DEFAULT_BATCH_LIMIT = 100

MAX_BATCH_LIMIT = 1000


class LifecycleAutomationError(
    LifecycleRequestError
):
    """Ошибка автоматического применения правил."""


def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def can_run_retention_automation(user):
    """Проверка права запуска автоматизации."""

    return (
        user is not None
        and user.is_active
        and user.has_role(*AUTOMATION_ROLES)
    )


def require_automation_permission(user):
    """Обязательная проверка полномочий."""

    if not can_run_retention_automation(user):
        raise LifecyclePermissionError(
            "Запускать автоматическое применение "
            "правил хранения могут только "
            "дата-стюард и администратор."
        )


def validate_batch_limit(batch_limit):
    """Проверка размера пакета обработки."""

    if (
        isinstance(batch_limit, bool)
        or not isinstance(batch_limit, int)
        or not 1 <= batch_limit <= MAX_BATCH_LIMIT
    ):
        raise LifecycleAutomationError(
            f"Количество объектов за один запуск "
            f"должно составлять от 1 "
            f"до {MAX_BATCH_LIMIT}."
        )

    return batch_limit


def validate_dry_run(dry_run):
    """Проверка режима предварительного просмотра."""

    if not isinstance(dry_run, bool):
        raise LifecycleAutomationError(
            "Некорректный режим автоматизации."
        )

    return dry_run


def build_automation_result(
    user_id,
    source_id,
    dry_run,
    batch_limit
):
    """Формирование структуры результата."""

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

        "created_requests": 0,

        "ready_candidates": 0,

        "skipped_candidates": 0,

        "existing_requests": 0,

        "protected_candidates": 0,

        "invalid_candidates": 0,

        "failed_candidates": 0,

        "created_request_ids": [],

        "candidate_size_bytes": 0,

        "created_request_size_bytes": 0,

        "ready_size_bytes": 0,

        "results": [],
    }


def build_candidate_result(candidate):
    """Формирование результата обработки файла."""

    return {
        "file_object_id": candidate.get(
            "file_object_id"
        ),

        "source_id": candidate.get(
            "source_id"
        ),

        "file_name": candidate.get(
            "name"
        ),

        "relative_path": candidate.get(
            "relative_path"
        ),

        "category": candidate.get(
            "category"
        ),

        "category_title": candidate.get(
            "category_title"
        ),

        "size_bytes": candidate.get(
            "size_bytes",
            0
        ),

        "policy_id": candidate.get(
            "policy_id"
        ),

        "policy_name": candidate.get(
            "policy_name"
        ),

        "retention_days": candidate.get(
            "retention_days"
        ),

        "expiration_date": candidate.get(
            "expiration_date"
        ),

        "overdue_days": candidate.get(
            "overdue_days"
        ),

        "request_id": None,

        "status": None,

        "status_title": None,

        "message": None,
    }


def set_candidate_status(
    result,
    status,
    message,
    request_id=None
):
    """Установка результата обработки кандидата."""

    titles = {
        "ready": "Готов к созданию запроса",

        "created": "Запрос создан",

        "existing": "Запрос уже существует",

        "protected": "Файл защищён",

        "invalid": "Кандидат неактуален",

        "failed": "Ошибка обработки",
    }

    result["status"] = status

    result["status_title"] = titles.get(
        status,
        "Неизвестный статус"
    )

    result["message"] = message

    result["request_id"] = request_id

    return result


def validate_automatic_policy(
    file_object,
    policy_id
):
    """Повторная проверка автоматического правила."""

    validate_identifier(
        policy_id,
        "правило хранения"
    )

    policy = db.session.get(
        RetentionPolicy,
        policy_id
    )

    if policy is None:
        raise LifecycleAutomationError(
            "Правило хранения больше не существует."
        )

    if not policy.is_active:
        raise LifecycleAutomationError(
            "Правило хранения отключено."
        )

    if not policy.automatic_archive:
        raise LifecycleAutomationError(
            "Автоматическое архивирование "
            "отключено."
        )

    if policy.expiration_action != (
        RetentionAction.ARCHIVE.value
    ):
        raise LifecycleAutomationError(
            "Правило не предусматривает "
            "архивирование."
        )

    expiration = evaluate_file_expiration(
        file_object=file_object,
        policy=policy,
        reference_time=utc_now(),
        warning_days=0
    )

    if not expiration.get("is_eligible"):
        raise LifecycleAutomationError(
            "Файл больше не подходит "
            "для обработки."
        )

    if not expiration.get("is_expired"):
        raise LifecycleAutomationError(
            "Срок хранения файла не истёк."
        )

    if not expiration.get("archive_candidate"):
        raise LifecycleAutomationError(
            "Файл не является кандидатом "
            "на архивирование."
        )

    if not expiration.get("automatic_archive"):
        raise LifecycleAutomationError(
            "Автоматическое архивирование "
            "больше не разрешено."
        )

    return policy


def process_automatic_candidate(
    user_id,
    candidate,
    dry_run=False
):
    """Обработка отдельного кандидата."""

    result = build_candidate_result(
        candidate
    )

    file_object_id = candidate.get(
        "file_object_id"
    )

    policy_id = candidate.get(
        "policy_id"
    )

    try:

        user = get_lifecycle_user(
            user_id
        )

        require_automation_permission(
            user
        )

        file_object = get_request_file(
            user=user,
            file_object_id=file_object_id
        )

        # Проверяем наличие активного запроса.

        existing = get_active_request(
            file_object.id
        )

        if existing is not None:

            return set_candidate_status(
                result=result,

                status="existing",

                message=(
                    f"Для файла уже существует "
                    f"активный запрос №{existing.id}."
                ),

                request_id=existing.id
            )

        # Проверяем актуальность правила.

        policy = validate_automatic_policy(
            file_object=file_object,
            policy_id=policy_id
        )

        # Проверяем защищённые экземпляры
        # дубликатов и актуальные версии.

        recommendation = get_current_recommendation(
            file_object
        )

        try:

            ensure_file_not_protected(
                recommendation
            )

        except LifecycleConflictError as error:

            return set_candidate_status(
                result=result,

                status="protected",

                message=str(error)
            )

        # Предварительный просмотр:
        # запросы не создаются.

        if dry_run:

            return set_candidate_status(
                result=result,

                status="ready",

                message=(
                    "Файл соответствует условиям "
                    "автоматического архивирования."
                )
            )

        # Повторно проверяем автоматическое
        # правило перед созданием запроса.

        validate_automatic_policy(
            file_object=file_object,
            policy_id=policy.id
        )

        lifecycle_request = (
            create_retention_request(
                user_id=user_id,

                file_object_id=file_object.id,

                policy_id=policy.id
            )
        )

        result["size_bytes"] = (
            lifecycle_request.size_bytes
        )

        return set_candidate_status(
            result=result,

            status="created",

            message=(
                f"Создан запрос "
                f"№{lifecycle_request.id}. "
                f"Ожидается подтверждение."
            ),

            request_id=lifecycle_request.id
        )

    except LifecyclePermissionError:

        db.session.rollback()

        raise

    except LifecycleConflictError as error:

        db.session.rollback()

        existing = get_active_request(
            file_object_id
        )

        if existing is not None:

            return set_candidate_status(
                result=result,

                status="existing",

                message=(
                    f"Активный запрос "
                    f"№{existing.id} уже существует."
                ),

                request_id=existing.id
            )

        return set_candidate_status(
            result=result,

            status="invalid",

            message=str(error)
        )

    except LifecycleAutomationError as error:

        db.session.rollback()

        return set_candidate_status(
            result=result,

            status="invalid",

            message=str(error)
        )

    except LifecycleRequestError as error:

        db.session.rollback()

        return set_candidate_status(
            result=result,

            status="failed",

            message=str(error)
        )

    except SQLAlchemyError:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка базы данных при обработке "
            "кандидата %s.",
            file_object_id
        )

        return set_candidate_status(
            result=result,

            status="failed",

            message=(
                "Не удалось обработать файл "
                "из-за ошибки базы данных."
            )
        )


def update_automation_statistics(
    automation_result,
    candidate_result
):
    """Обновление итоговой статистики запуска."""

    automation_result[
        "processed_candidates"
    ] += 1

    automation_result["results"].append(
        candidate_result
    )

    status = candidate_result["status"]

    size_bytes = candidate_result.get(
        "size_bytes",
        0
    ) or 0

    if status == "created":

        automation_result[
            "created_requests"
        ] += 1

        automation_result[
            "created_request_size_bytes"
        ] += size_bytes

        automation_result[
            "created_request_ids"
        ].append(
            candidate_result["request_id"]
        )

    elif status == "ready":

        automation_result[
            "ready_candidates"
        ] += 1

        automation_result[
            "ready_size_bytes"
        ] += size_bytes

    elif status == "existing":

        automation_result[
            "existing_requests"
        ] += 1

        automation_result[
            "skipped_candidates"
        ] += 1

    elif status == "protected":

        automation_result[
            "protected_candidates"
        ] += 1

        automation_result[
            "skipped_candidates"
        ] += 1

    elif status == "invalid":

        automation_result[
            "invalid_candidates"
        ] += 1

        automation_result[
            "skipped_candidates"
        ] += 1

    elif status == "failed":

        automation_result[
            "failed_candidates"
        ] += 1


def finalize_automation_result(
    result,
    started_at,
    interrupted=False
):
    """Завершение формирования результата."""

    finished_at = utc_now()

    result["finished_at"] = (
        finished_at.isoformat()
    )

    result["duration_seconds"] = round(
        (
            finished_at - started_at
        ).total_seconds(),
        6
    )

    result["remaining_candidates"] = max(
        0,

        result["total_candidates"]
        - result["processed_candidates"]
    )

    if interrupted:

        result["status"] = "interrupted"

    elif result["failed_candidates"] > 0:

        result["status"] = (
            "completed_with_errors"
        )

    elif result["remaining_candidates"] > 0:

        result["status"] = (
            "batch_completed"
        )

    else:

        result["status"] = "completed"

    return result


def add_automation_audit(result):
    """Запись итогов автоматизации в аудит."""

    details = {
        "source_id": result["source_id"],

        "started_at": result["started_at"],

        "finished_at": result["finished_at"],

        "duration_seconds": (
            result["duration_seconds"]
        ),

        "automation_status": result["status"],

        "total_candidates": (
            result["total_candidates"]
        ),

        "processed_candidates": (
            result["processed_candidates"]
        ),

        "remaining_candidates": (
            result["remaining_candidates"]
        ),

        "created_requests": (
            result["created_requests"]
        ),

        "created_request_ids": (
            result["created_request_ids"]
        ),

        "existing_requests": (
            result["existing_requests"]
        ),

        "protected_candidates": (
            result["protected_candidates"]
        ),

        "invalid_candidates": (
            result["invalid_candidates"]
        ),

        "failed_candidates": (
            result["failed_candidates"]
        ),

        "created_request_size_bytes": (
            result["created_request_size_bytes"]
        ),
    }

    audit = AuditLog(
        user_id=result["user_id"],

        action="lifecycle_retention_automation",

        entity_type="retention_automation",

        entity_id=result["source_id"],

        details=json.dumps(
            details,
            ensure_ascii=False,
            default=str
        ),

        status=(
            "failed"

            if result["status"] in (
                "interrupted",
                "completed_with_errors",
            )

            else "success"
        )
    )

    try:

        db.session.add(audit)

        db.session.commit()

        result["audit_saved"] = True

    except SQLAlchemyError:

        db.session.rollback()

        result["audit_saved"] = False

        current_app.logger.exception(
            "Не удалось сохранить итоговую "
            "запись автоматизации."
        )

    return result


def get_retention_automation_overview(
    user_id,
    source_id=None
):
    """Получение сводки автоматизации."""

    user = get_lifecycle_user(
        user_id
    )

    require_automation_permission(
        user
    )

    report = get_expiration_report(
        user_id=user_id,
        source_id=source_id
    )

    candidates = [
        item

        for item in report["results"]

        if (
            item.get("is_eligible")

            and item.get("is_expired")

            and item.get("archive_candidate")

            and item.get("automatic_archive")
        )
    ]

    candidate_ids = [
        item["file_object_id"]

        for item in candidates
    ]

    existing_count = 0

    available_count = 0

    available_bytes = 0

    for candidate in candidates:

        existing = get_active_request(
            candidate["file_object_id"]
        )

        if existing is not None:

            existing_count += 1

        else:

            available_count += 1

            available_bytes += (
                candidate.get(
                    "size_bytes",
                    0
                ) or 0
            )

    active_policies = (
        RetentionPolicy.query
        .filter(
            RetentionPolicy.is_active.is_(True),

            RetentionPolicy
            .automatic_archive.is_(True),

            RetentionPolicy.expiration_action
            == RetentionAction.ARCHIVE.value
        )
        .count()
    )

    return {
        "source_id": source_id,

        "checked_at": utc_now().isoformat(),

        "active_automatic_policies": (
            active_policies
        ),

        "expiration_summary": report["summary"],

        "automatic_candidates": len(
            candidates
        ),

        "candidate_ids": candidate_ids,

        "existing_requests": existing_count,

        "available_candidates": available_count,

        "available_candidate_bytes": (
            available_bytes
        ),

        "default_batch_limit": (
            DEFAULT_BATCH_LIMIT
        ),

        "max_batch_limit": MAX_BATCH_LIMIT,
    }


def run_retention_automation(
    user_id,
    source_id=None,
    dry_run=False,
    batch_limit=DEFAULT_BATCH_LIMIT
):
    """Автоматическое применение правил хранения."""

    user = get_lifecycle_user(
        user_id
    )

    require_automation_permission(
        user
    )

    validate_dry_run(
        dry_run
    )

    validate_batch_limit(
        batch_limit
    )

    if source_id is not None:

        validate_identifier(
            source_id,
            "источник данных"
        )

    started_at = utc_now()

    result = build_automation_result(
        user_id=user_id,

        source_id=source_id,

        dry_run=dry_run,

        batch_limit=batch_limit
    )

    result["audit_saved"] = None

    interrupted = False

    try:

        candidates = (
            get_automatic_archive_candidates(
                user_id=user_id,

                source_id=source_id,

                reference_time=started_at
            )
        )

        # Сначала обрабатываем файлы
        # с наибольшим превышением срока.
        #
        # При одинаковом сроке приоритет
        # получают более крупные файлы.

        candidates = sorted(
            candidates,

            key=lambda item: (
                -(
                    item.get("overdue_days")
                    or 0
                ),

                -(
                    item.get("size_bytes")
                    or 0
                ),

                item["file_object_id"]
            )
        )

        result["total_candidates"] = len(
            candidates
        )

        result["candidate_size_bytes"] = sum(
            item.get("size_bytes", 0) or 0

            for item in candidates
        )

        selected_candidates = []

        # Уже существующие запросы учитываем
        # отдельно, чтобы они не занимали
        # лимит новых кандидатов.

        for candidate in candidates:

            existing = get_active_request(
                candidate["file_object_id"]
            )

            if existing is not None:

                candidate_result = (
                    build_candidate_result(
                        candidate
                    )
                )

                set_candidate_status(
                    result=candidate_result,

                    status="existing",

                    message=(
                        f"Активный запрос "
                        f"№{existing.id} "
                        f"уже существует."
                    ),

                    request_id=existing.id
                )

                update_automation_statistics(
                    automation_result=result,

                    candidate_result=(
                        candidate_result
                    )
                )

                continue

            selected_candidates.append(
                candidate
            )

        result["selected_candidates"] = min(
            len(selected_candidates),

            batch_limit
        )

        attempted_candidates = 0

        for candidate in selected_candidates:

            if attempted_candidates >= batch_limit:
                break

            attempted_candidates += 1

            candidate_result = (
                process_automatic_candidate(
                    user_id=user_id,

                    candidate=candidate,

                    dry_run=dry_run
                )
            )

            update_automation_statistics(
                automation_result=result,

                candidate_result=candidate_result
            )

    except Exception:

        db.session.rollback()

        interrupted = True

        current_app.logger.exception(
            "Автоматическое применение "
            "правил хранения прервано."
        )

    finalize_automation_result(
        result=result,

        started_at=started_at,

        interrupted=interrupted
    )

    # Предварительный просмотр не создаёт
    # запросов и не изменяет журнал аудита.

    if not dry_run:

        add_automation_audit(
            result
        )

    return result


def preview_retention_automation(
    user_id,
    source_id=None,
    batch_limit=DEFAULT_BATCH_LIMIT
):
    """Предварительный просмотр автоматизации."""

    return run_retention_automation(
        user_id=user_id,

        source_id=source_id,

        dry_run=True,

        batch_limit=batch_limit
    )
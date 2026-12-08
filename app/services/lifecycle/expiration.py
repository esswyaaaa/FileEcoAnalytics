from datetime import datetime, timedelta, timezone
from enum import StrEnum

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from app.extensions import db

from app.models.data_source import DataSource
from app.models.file_object import FileObject
from app.models.retention_policy import RetentionPolicy

from app.services.lifecycle.categories import (
    classify_file_object,
    get_category_title,
    is_eligible_for_lifecycle,
)

from app.services.lifecycle.constants import (
    GLOBAL_READ_ROLES,
    RetentionAction,
    RetentionDateBasis,
    MIN_RETENTION_DAYS,
    MAX_RETENTION_DAYS,
)

from app.services.lifecycle.policies import (
    require_policy_view_permission,
    validate_positive_id,
    find_policy_by_category,
    serialize_retention_policy,
)


# ============================================================
# Константы
# ============================================================


DEFAULT_WARNING_DAYS = 30
MIN_WARNING_DAYS = 0
MAX_WARNING_DAYS = 3650


class ExpirationStatus(StrEnum):
    """Состояния срока хранения файла."""

    VALID = "valid"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"
    NO_POLICY = "no_policy"
    UNKNOWN_DATE = "unknown_date"
    INVALID_DATE = "invalid_date"
    INELIGIBLE = "ineligible"


EXPIRATION_STATUS_TITLES = {
    ExpirationStatus.VALID: "Срок не истёк",
    ExpirationStatus.EXPIRING_SOON: "Скоро истекает",
    ExpirationStatus.EXPIRED: "Срок истёк",
    ExpirationStatus.NO_POLICY: "Нет правила хранения",
    ExpirationStatus.UNKNOWN_DATE: "Дата неизвестна",
    ExpirationStatus.INVALID_DATE: "Некорректная дата",
    ExpirationStatus.INELIGIBLE: "Недоступен для обработки",
}


# ============================================================
# Исключения
# ============================================================


class ExpirationError(ValueError):
    """Базовая ошибка проверки сроков хранения."""


class ExpirationValidationError(ExpirationError):
    """Ошибка проверки входных параметров."""


class ExpirationPermissionError(ExpirationError):
    """Недостаточно прав для просмотра данных."""


class ExpirationSourceNotFoundError(ExpirationError):
    """Источник данных не найден."""


class ExpirationDatabaseError(ExpirationError):
    """Ошибка получения данных из базы."""


# ============================================================
# Работа с датами
# ============================================================


def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def normalize_datetime(value):
    """Приведение даты к единому часовому поясу UTC."""

    if not isinstance(value, datetime):
        raise ExpirationValidationError(
            "Некорректное значение даты."
        )

    if value.tzinfo is None:
        return value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    )


def serialize_datetime(value):
    """Преобразование даты в формат ISO 8601."""

    if value is None:
        return None

    return normalize_datetime(
        value
    ).isoformat()


def normalize_reference_time(reference_time=None):
    """Определение момента проверки срока хранения."""

    if reference_time is None:
        return utc_now()

    return normalize_datetime(
        reference_time
    )


def validate_warning_days(warning_days):
    """Проверка периода предварительного предупреждения."""

    if (
        isinstance(warning_days, bool)
        or not isinstance(warning_days, int)
    ):
        raise ExpirationValidationError(
            "Период предупреждения должен быть "
            "целым числом."
        )

    if not (
        MIN_WARNING_DAYS
        <= warning_days
        <= MAX_WARNING_DAYS
    ):
        raise ExpirationValidationError(
            "Период предупреждения должен составлять "
            f"от {MIN_WARNING_DAYS} до "
            f"{MAX_WARNING_DAYS} дней."
        )

    return warning_days


def get_expiration_status_title(status):
    """Получение названия статуса хранения."""

    try:
        status = ExpirationStatus(status)

    except (ValueError, TypeError) as error:
        raise ExpirationValidationError(
            "Неизвестный статус хранения."
        ) from error

    return EXPIRATION_STATUS_TITLES[status]


# ============================================================
# Проверка правил хранения
# ============================================================


def validate_expiration_policy(policy, category):
    """Проверка применимости правила к категории."""

    if not isinstance(policy, RetentionPolicy):
        raise ExpirationValidationError(
            "Некорректное правило хранения."
        )

    if policy.category != category.value:
        raise ExpirationValidationError(
            "Правило хранения не соответствует "
            "категории файла."
        )

    if not policy.is_active:
        raise ExpirationValidationError(
            "Правило хранения отключено."
        )

    if (
        isinstance(policy.retention_days, bool)
        or not isinstance(policy.retention_days, int)
        or not (
            MIN_RETENTION_DAYS
            <= policy.retention_days
            <= MAX_RETENTION_DAYS
        )
    ):
        raise ExpirationValidationError(
            "Правило содержит некорректный "
            "срок хранения."
        )

    try:
        RetentionDateBasis(
            policy.date_basis
        )

        RetentionAction(
            policy.expiration_action
        )

    except (ValueError, TypeError) as error:
        raise ExpirationValidationError(
            "Правило содержит некорректные параметры."
        ) from error

    if (
        policy.automatic_archive
        and policy.expiration_action
        != RetentionAction.ARCHIVE.value
    ):
        raise ExpirationValidationError(
            "Некорректная настройка "
            "автоматического архивирования."
        )

    return policy


def get_file_reference_date(file_object, policy):
    """Получение даты, от которой отсчитывается срок."""

    date_fields = {
        RetentionDateBasis.CREATED_AT.value:
            file_object.created_at,

        RetentionDateBasis.MODIFIED_AT.value:
            file_object.modified_at,

        RetentionDateBasis.ACCESSED_AT.value:
            file_object.accessed_at,
    }

    if policy.date_basis not in date_fields:
        raise ExpirationValidationError(
            "Неизвестное основание срока хранения."
        )

    return date_fields[
        policy.date_basis
    ]


def calculate_expiration_date(
    reference_date,
    retention_days,
):
    """Расчёт даты истечения срока хранения."""

    reference_date = normalize_datetime(
        reference_date
    )

    if (
        isinstance(retention_days, bool)
        or not isinstance(retention_days, int)
        or not (
            MIN_RETENTION_DAYS
            <= retention_days
            <= MAX_RETENTION_DAYS
        )
    ):
        raise ExpirationValidationError(
            "Некорректный срок хранения."
        )

    try:
        return reference_date + timedelta(
            days=retention_days
        )

    except OverflowError as error:
        raise ExpirationValidationError(
            "Дата истечения выходит за "
            "допустимый диапазон."
        ) from error


# ============================================================
# Формирование результата проверки
# ============================================================


def build_base_result(
    file_object,
    category,
    reference_time,
):
    """Формирование общей структуры результата."""

    return {
        "file_object_id": file_object.id,
        "source_id": file_object.source_id,
        "name": file_object.name,
        "relative_path": file_object.relative_path,
        "size_bytes": file_object.size_bytes,
        "checksum": file_object.checksum,

        "category": category.value,

        "category_title": get_category_title(
            category
        ),

        "status": None,
        "status_title": None,
        "reason": None,

        "policy_id": None,
        "policy_name": None,
        "policy": None,

        "retention_days": None,
        "date_basis": None,
        "reference_date": None,
        "expiration_date": None,

        "age_days": None,
        "remaining_days": None,
        "overdue_days": None,

        "expiration_action": None,
        "automatic_archive": False,

        "is_expired": False,
        "is_eligible": False,
        "archive_candidate": False,
        "review_required": False,

        "checked_at": serialize_datetime(
            reference_time
        ),
    }


def set_result_status(
    result,
    status,
    reason=None,
):
    """Установка статуса и его описания."""

    status = ExpirationStatus(
        status
    )

    result["status"] = status.value

    result["status_title"] = (
        get_expiration_status_title(status)
    )

    result["reason"] = reason

    result["is_expired"] = (
        status == ExpirationStatus.EXPIRED
    )

    return result


# ============================================================
# Проверка отдельного файла
# ============================================================


def evaluate_file_expiration(
    file_object,
    policy=None,
    reference_time=None,
    warning_days=DEFAULT_WARNING_DAYS,
    lookup_policy=True,
):
    """Определение состояния срока хранения файла."""

    if not isinstance(file_object, FileObject):
        raise ExpirationValidationError(
            "Ожидается объект модели FileObject."
        )

    if not file_object.is_file:
        raise ExpirationValidationError(
            "Проверка срока хранения доступна "
            "только для файлов."
        )

    if not isinstance(lookup_policy, bool):
        raise ExpirationValidationError(
            "Некорректный режим поиска правила."
        )

    reference_time = normalize_reference_time(
        reference_time
    )

    warning_days = validate_warning_days(
        warning_days
    )

    category = classify_file_object(
        file_object
    )

    result = build_base_result(
        file_object=file_object,
        category=category,
        reference_time=reference_time,
    )

    # Проверяем предварительную пригодность файла.

    if not is_eligible_for_lifecycle(file_object):

        return set_result_status(
            result,
            ExpirationStatus.INELIGIBLE,
            "Файл отсутствует, добавлен вручную, "
            "находится в отключённом источнике "
            "или содержит неполные метаданные.",
        )

    result["is_eligible"] = True

    # Получаем активное правило хранения.

    if policy is None and lookup_policy:

        policy = find_policy_by_category(
            category,
            active_only=True,
        )

    if policy is None:

        return set_result_status(
            result,
            ExpirationStatus.NO_POLICY,
            "Для категории файла не настроено "
            "активное правило хранения.",
        )

    validate_expiration_policy(
        policy,
        category
    )

    result.update({
        "policy_id": policy.id,
        "policy_name": policy.name,

        "policy": serialize_retention_policy(
            policy
        ),

        "retention_days": policy.retention_days,
        "date_basis": policy.date_basis,

        "expiration_action": (
            policy.expiration_action
        ),

        "automatic_archive": bool(
            policy.automatic_archive
        ),
    })

    # Определяем исходную дату.

    reference_date = get_file_reference_date(
        file_object,
        policy,
    )

    if reference_date is None:

        return set_result_status(
            result,
            ExpirationStatus.UNKNOWN_DATE,
            "В метаданных отсутствует дата, "
            "необходимая для расчёта срока хранения.",
        )

    try:

        reference_date = normalize_datetime(
            reference_date
        )

    except (
        ExpirationValidationError,
        OverflowError,
        ValueError,
    ):

        return set_result_status(
            result,
            ExpirationStatus.INVALID_DATE,
            "Не удалось обработать дату файла.",
        )

    result["reference_date"] = (
        serialize_datetime(reference_date)
    )

    # Дата из будущего не используется для обработки.

    if reference_date > reference_time:

        return set_result_status(
            result,
            ExpirationStatus.INVALID_DATE,
            "Исходная дата файла находится в будущем.",
        )

    # Рассчитываем дату истечения.

    try:

        expiration_date = calculate_expiration_date(
            reference_date,
            policy.retention_days,
        )

    except ExpirationValidationError:

        return set_result_status(
            result,
            ExpirationStatus.INVALID_DATE,
            "Не удалось рассчитать дату "
            "истечения срока хранения.",
        )

    result["expiration_date"] = (
        serialize_datetime(expiration_date)
    )

    result["age_days"] = (
        reference_time - reference_date
    ).days

    # Срок хранения истёк.

    if reference_time >= expiration_date:

        result["remaining_days"] = 0

        result["overdue_days"] = (
            reference_time - expiration_date
        ).days

        result["archive_candidate"] = (
            policy.expiration_action
            == RetentionAction.ARCHIVE.value
        )

        result["review_required"] = (
            policy.expiration_action
            == RetentionAction.REVIEW.value
        )

        return set_result_status(
            result,
            ExpirationStatus.EXPIRED,
            "Установленный срок хранения истёк.",
        )

    # Срок хранения ещё не истёк.

    remaining_time = (
        expiration_date - reference_time
    )

    remaining_days = remaining_time.days

    if (
        remaining_time.seconds > 0
        or remaining_time.microseconds > 0
    ):
        remaining_days += 1

    result["remaining_days"] = remaining_days
    result["overdue_days"] = 0

    # Предупреждение о скором истечении.

    if remaining_time <= timedelta(
        days=warning_days
    ):

        return set_result_status(
            result,
            ExpirationStatus.EXPIRING_SOON,
            "Срок хранения скоро истечёт.",
        )

    return set_result_status(
        result,
        ExpirationStatus.VALID,
        "Установленный срок хранения не истёк.",
    )


# ============================================================
# Получение активных правил
# ============================================================


def build_active_policy_index():
    """Получение активных правил одним запросом."""

    policies = RetentionPolicy.query.filter(
        RetentionPolicy.is_active.is_(True)
    ).all()

    return {
        policy.category: policy
        for policy in policies
    }


# ============================================================
# Проверка группы файлов
# ============================================================


def evaluate_files_expiration(
    file_objects,
    reference_time=None,
    warning_days=DEFAULT_WARNING_DAYS,
):
    """Проверка сроков хранения группы файлов."""

    reference_time = normalize_reference_time(
        reference_time
    )

    warning_days = validate_warning_days(
        warning_days
    )

    policy_index = build_active_policy_index()

    results = []
    seen_ids = set()

    for file_object in file_objects:

        if not isinstance(file_object, FileObject):
            raise ExpirationValidationError(
                "Обнаружен некорректный объект."
            )

        if not file_object.is_file:
            continue

        if file_object.id is not None:

            if file_object.id in seen_ids:
                continue

            seen_ids.add(
                file_object.id
            )

        category = classify_file_object(
            file_object
        )

        policy = policy_index.get(
            category.value
        )

        result = evaluate_file_expiration(
            file_object=file_object,
            policy=policy,
            reference_time=reference_time,
            warning_days=warning_days,
            lookup_policy=False,
        )

        results.append(
            result
        )

    status_order = {
        ExpirationStatus.EXPIRED.value: 0,
        ExpirationStatus.EXPIRING_SOON.value: 1,
        ExpirationStatus.INVALID_DATE.value: 2,
        ExpirationStatus.UNKNOWN_DATE.value: 3,
        ExpirationStatus.NO_POLICY.value: 4,
        ExpirationStatus.VALID.value: 5,
        ExpirationStatus.INELIGIBLE.value: 6,
    }

    results.sort(
        key=lambda item: (
            status_order[item["status"]],
            -(item["overdue_days"] or 0),

            (
                item["remaining_days"]
                if item["remaining_days"] is not None
                else float("inf")
            ),

            -(item["size_bytes"] or 0),

            item["name"].casefold(),
            item["file_object_id"] or 0,
        )
    )

    return results


# ============================================================
# Разграничение доступа к источникам
# ============================================================


def get_accessible_expiration_source(
    user_id,
    source_id,
):
    """Получение доступного пользователю источника."""

    user = require_policy_view_permission(
        user_id
    )

    validate_positive_id(
        source_id,
        "источник данных"
    )

    source = db.session.get(
        DataSource,
        source_id
    )

    if source is None:

        raise ExpirationSourceNotFoundError(
            "Источник данных не найден."
        )

    if not user.has_role(
        *GLOBAL_READ_ROLES
    ):

        if source.owner_id != user.id:

            raise ExpirationPermissionError(
                "Недостаточно прав для просмотра "
                "данного источника."
            )

    return source


def get_accessible_file_objects(
    user_id,
    source_id=None,
):
    """Получение файлов с учётом полномочий."""

    user = require_policy_view_permission(
        user_id
    )

    query = (
        FileObject.query
        .join(
            DataSource,
            FileObject.source_id == DataSource.id
        )
        .options(
            joinedload(FileObject.source)
        )
        .filter(
            FileObject.object_type == "file"
        )
    )

    if not user.has_role(
        *GLOBAL_READ_ROLES
    ):

        query = query.filter(
            DataSource.owner_id == user.id
        )

    if source_id is not None:

        source = get_accessible_expiration_source(
            user_id,
            source_id,
        )

        query = query.filter(
            FileObject.source_id == source.id
        )

    return query.order_by(
        FileObject.source_id.asc(),
        FileObject.id.asc(),
    ).all()


# ============================================================
# Сводные показатели
# ============================================================


def build_expiration_summary(results):
    """Расчёт сводных показателей сроков хранения."""

    status_distribution = {
        status.value: {
            "status": status.value,

            "status_title": (
                get_expiration_status_title(status)
            ),

            "files_count": 0,
            "size_bytes": 0,
        }

        for status in ExpirationStatus
    }

    category_distribution = {}

    total_files = 0
    total_size_bytes = 0

    eligible_files = 0
    eligible_size_bytes = 0

    archive_candidates = 0
    archive_candidate_bytes = 0

    automatic_archive_candidates = 0
    automatic_archive_candidate_bytes = 0

    review_candidates = 0
    review_candidate_bytes = 0

    for result in results:

        size_bytes = result["size_bytes"]

        if (
            isinstance(size_bytes, bool)
            or not isinstance(size_bytes, int)
            or size_bytes < 0
        ):

            raise ExpirationValidationError(
                "Некорректный размер файла "
                "в результатах проверки."
            )

        status = result["status"]

        if status not in status_distribution:

            raise ExpirationValidationError(
                "Некорректный статус проверки."
            )

        total_files += 1
        total_size_bytes += size_bytes

        status_distribution[status][
            "files_count"
        ] += 1

        status_distribution[status][
            "size_bytes"
        ] += size_bytes

        if result["is_eligible"]:

            eligible_files += 1
            eligible_size_bytes += size_bytes

        if result["archive_candidate"]:

            archive_candidates += 1
            archive_candidate_bytes += size_bytes

            if result["automatic_archive"]:

                automatic_archive_candidates += 1

                automatic_archive_candidate_bytes += (
                    size_bytes
                )

        if result["review_required"]:

            review_candidates += 1
            review_candidate_bytes += size_bytes

        if result["is_expired"]:

            category = result["category"]

            if category not in category_distribution:

                category_distribution[category] = {
                    "category": category,

                    "category_title": (
                        result["category_title"]
                    ),

                    "files_count": 0,
                    "size_bytes": 0,
                }

            category_distribution[category][
                "files_count"
            ] += 1

            category_distribution[category][
                "size_bytes"
            ] += size_bytes

    expired = status_distribution[
        ExpirationStatus.EXPIRED.value
    ]

    expiring_soon = status_distribution[
        ExpirationStatus.EXPIRING_SOON.value
    ]

    valid = status_distribution[
        ExpirationStatus.VALID.value
    ]

    no_policy = status_distribution[
        ExpirationStatus.NO_POLICY.value
    ]

    unknown_date = status_distribution[
        ExpirationStatus.UNKNOWN_DATE.value
    ]

    invalid_date = status_distribution[
        ExpirationStatus.INVALID_DATE.value
    ]

    ineligible = status_distribution[
        ExpirationStatus.INELIGIBLE.value
    ]

    return {
        "total_files": total_files,
        "total_size_bytes": total_size_bytes,

        "eligible_files": eligible_files,

        "eligible_size_bytes": (
            eligible_size_bytes
        ),

        "expired_files": expired["files_count"],

        "expired_size_bytes": expired["size_bytes"],

        "expiring_soon_files": (
            expiring_soon["files_count"]
        ),

        "expiring_soon_size_bytes": (
            expiring_soon["size_bytes"]
        ),

        "valid_files": valid["files_count"],

        "no_policy_files": no_policy["files_count"],

        "unknown_date_files": (
            unknown_date["files_count"]
        ),

        "invalid_date_files": (
            invalid_date["files_count"]
        ),

        "ineligible_files": (
            ineligible["files_count"]
        ),

        "archive_candidates": archive_candidates,

        "archive_candidate_bytes": (
            archive_candidate_bytes
        ),

        "automatic_archive_candidates": (
            automatic_archive_candidates
        ),

        "automatic_archive_candidate_bytes": (
            automatic_archive_candidate_bytes
        ),

        "review_candidates": review_candidates,

        "review_candidate_bytes": (
            review_candidate_bytes
        ),

        "expired_files_percent": (
            expired["files_count"]
            / eligible_files
            * 100
            if eligible_files
            else 0.0
        ),

        "expired_size_percent": (
            expired["size_bytes"]
            / eligible_size_bytes
            * 100
            if eligible_size_bytes
            else 0.0
        ),

        "status_distribution": list(
            status_distribution.values()
        ),

        "expired_category_distribution": sorted(
            category_distribution.values(),
            key=lambda item: (
                -item["size_bytes"],
                -item["files_count"],
                item["category"],
            ),
        ),
    }


# ============================================================
# Основной сервис проверки
# ============================================================


def get_expiration_report(
    user_id,
    source_id=None,
    warning_days=DEFAULT_WARNING_DAYS,
    reference_time=None,
    status=None,
):
    """Формирование отчёта о сроках хранения."""

    reference_time = normalize_reference_time(
        reference_time
    )

    warning_days = validate_warning_days(
        warning_days
    )

    if status is not None:

        try:
            status = ExpirationStatus(
                status
            ).value

        except (ValueError, TypeError) as error:

            raise ExpirationValidationError(
                "Неизвестный статус фильтрации."
            ) from error

    try:

        file_objects = get_accessible_file_objects(
            user_id=user_id,
            source_id=source_id,
        )

        results = evaluate_files_expiration(
            file_objects=file_objects,
            reference_time=reference_time,
            warning_days=warning_days,
        )

        summary = build_expiration_summary(
            results
        )

        if status is not None:

            filtered_results = [
                result
                for result in results
                if result["status"] == status
            ]

        else:
            filtered_results = results

        return {
            "source_id": source_id,

            "checked_at": serialize_datetime(
                reference_time
            ),

            "warning_days": warning_days,
            "status_filter": status,

            "summary": summary,

            "results_count": len(
                filtered_results
            ),

            "results": filtered_results,
        }

    except SQLAlchemyError as error:

        db.session.rollback()

        raise ExpirationDatabaseError(
            "Не удалось сформировать отчёт "
            "о сроках хранения."
        ) from error


def get_expired_file_candidates(
    user_id,
    source_id=None,
    reference_time=None,
):
    """Получение файлов с истёкшим сроком хранения."""

    report = get_expiration_report(
        user_id=user_id,
        source_id=source_id,
        reference_time=reference_time,
        status=ExpirationStatus.EXPIRED.value,
    )

    return report["results"]


def get_automatic_archive_candidates(
    user_id,
    source_id=None,
    reference_time=None,
):
    """Получение кандидатов на автоархивирование."""

    expired_files = get_expired_file_candidates(
        user_id=user_id,
        source_id=source_id,
        reference_time=reference_time,
    )

    return [
        result
        for result in expired_files

        if (
            result["is_eligible"]
            and result["archive_candidate"]
            and result["automatic_archive"]
        )
    ]
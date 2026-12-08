import json
import re

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.extensions import db

from app.models import (
    AuditLog,
    FileObject,
    LifecycleRequest,
    RetentionPolicy,
    User,
)

from app.services.lifecycle.constants import (
    DataCategory,
    CATEGORY_EXTENSIONS,
    LifecycleAction,
    LifecycleStatus,
    RequestOrigin,
    ACTIVE_REQUEST_STATUSES,
    READ_ROLES,
    GLOBAL_READ_ROLES,
    REQUEST_ROLES,
    MAX_REASON_LENGTH,
)

from app.services.recommendations import (
    AnalyticsError,
    build_analysis_result,
    get_saved_analysis,
)


class LifecycleRequestError(Exception):
    """Ошибка работы с запросами жизненного цикла."""


class LifecyclePermissionError(LifecycleRequestError):
    """Недостаточно прав для выполнения действия."""


class LifecycleConflictError(LifecycleRequestError):
    """Конфликт состояния объекта или запроса."""


class LifecycleNotFoundError(LifecycleRequestError):
    """Запрашиваемый объект не найден."""


def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def normalize_datetime(value):
    """Приведение даты к единому формату UTC."""

    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def validate_identifier(value, title):
    """Проверка числового идентификатора."""

    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
    ):
        raise LifecycleRequestError(
            f"Некорректный идентификатор: {title}."
        )

    return value


def validate_analysis_id(analysis_id):
    """Проверка идентификатора анализа."""

    if (
        not isinstance(analysis_id, str)
        or re.fullmatch(
            r"[0-9a-f]{32}",
            analysis_id
        ) is None
    ):
        raise LifecycleRequestError(
            "Некорректный идентификатор анализа."
        )

    return analysis_id


def normalize_action(action):
    """Проверка действия жизненного цикла."""

    try:
        return LifecycleAction(action).value

    except (ValueError, TypeError) as error:

        raise LifecycleRequestError(
            "Допускается только архивирование "
            "или удаление."
        ) from error


def normalize_reason(reason):
    """Проверка основания создания запроса."""

    if not isinstance(reason, str):
        raise LifecycleRequestError(
            "Необходимо указать основание запроса."
        )

    reason = reason.strip()

    if not reason:
        raise LifecycleRequestError(
            "Основание запроса не может быть пустым."
        )

    if len(reason) > MAX_REASON_LENGTH:
        raise LifecycleRequestError(
            f"Основание запроса должно содержать "
            f"не более {MAX_REASON_LENGTH} символов."
        )

    return reason


def get_lifecycle_user(user_id):
    """Получение активного пользователя."""

    validate_identifier(
        user_id,
        "пользователь"
    )

    user = db.session.get(
        User,
        user_id
    )

    if user is None or not user.is_active:
        raise LifecyclePermissionError(
            "Пользователь не найден или отключён."
        )

    return user


def can_view_requests(user):
    """Проверка права просмотра запросов."""

    return (
        user is not None
        and user.is_active
        and user.has_role(*READ_ROLES)
    )


def can_create_requests(user):
    """Проверка права создания запросов."""

    return (
        user is not None
        and user.is_active
        and user.has_role(*REQUEST_ROLES)
    )


def can_view_all_requests(user):
    """Проверка права просмотра всех запросов."""

    return (
        can_view_requests(user)
        and user.has_role(*GLOBAL_READ_ROLES)
    )


def can_view_request(user, lifecycle_request):
    """Проверка доступа к конкретному запросу."""

    if not can_view_requests(user):
        return False

    if can_view_all_requests(user):
        return True

    if lifecycle_request.source is not None:

        return (
            lifecycle_request.source.owner_id
            == user.id
        )

    return (
        lifecycle_request.source_owner_id
        == user.id
    )


def require_read_permission(user):
    """Обязательная проверка права просмотра."""

    if not can_view_requests(user):
        raise LifecyclePermissionError(
            "Недостаточно прав для просмотра запросов."
        )


def require_create_permission(user):
    """Обязательная проверка права создания."""

    if not can_create_requests(user):
        raise LifecyclePermissionError(
            "Недостаточно прав для создания запросов."
        )


def require_source_permission(user, source):
    """Проверка права управления файлами источника."""

    require_create_permission(user)

    if source is None or not source.is_active:
        raise LifecycleRequestError(
            "Источник данных отсутствует или отключён."
        )

    if user.has_role("admin", "steward"):
        return

    if (
        user.has_role("owner")
        and source.owner_id == user.id
    ):
        return

    raise LifecyclePermissionError(
        "Нет доступа к указанному источнику данных."
    )


def get_request_file(user, file_object_id):
    """Получение объекта для создания запроса."""

    validate_identifier(
        file_object_id,
        "файл"
    )

    file_object = db.session.get(
        FileObject,
        file_object_id
    )

    if file_object is None:
        raise LifecycleNotFoundError(
            "Объект файловой системы не найден."
        )

    require_source_permission(
        user,
        file_object.source
    )

    if not file_object.is_file:
        raise LifecycleRequestError(
            "Запросы создаются только для файлов."
        )

    if not file_object.is_automatic:
        raise LifecycleRequestError(
            "Ручные записи не могут быть "
            "архивированы или удалены."
        )

    if not file_object.is_present:
        raise LifecycleRequestError(
            "Файл отсутствует в источнике данных."
        )

    if file_object.scanned_at is None:
        raise LifecycleRequestError(
            "Необходимо выполнить инвентаризацию."
        )

    if (
        not isinstance(file_object.checksum, str)
        or re.fullmatch(
            r"[0-9a-fA-F]{64}",
            file_object.checksum
        ) is None
    ):
        raise LifecycleRequestError(
            "Контрольная сумма файла отсутствует "
            "или имеет некорректный формат."
        )

    if file_object.size_bytes < 0:
        raise LifecycleRequestError(
            "Некорректный размер файла."
        )

    return file_object


def get_file_category(file_object):
    """Определение категории по расширению файла."""

    filename = file_object.name.casefold()

    matches = []

    for category, extensions in (
        CATEGORY_EXTENSIONS.items()
    ):

        for extension in extensions:

            if filename.endswith(extension):

                matches.append(
                    (len(extension), category.value)
                )

    if not matches:
        return DataCategory.OTHER.value

    matches.sort(
        key=lambda item: item[0],
        reverse=True
    )

    return matches[0][1]


def get_active_request(file_object_id):
    """Получение активного запроса для файла."""

    return (
        LifecycleRequest.query
        .filter(
            LifecycleRequest.file_object_id
            == file_object_id,

            LifecycleRequest.status.in_(
                ACTIVE_REQUEST_STATUSES
            )
        )
        .first()
    )


def ensure_no_active_request(file_object_id):
    """Предотвращение повторных активных запросов."""

    existing = get_active_request(
        file_object_id
    )

    if existing is not None:
        raise LifecycleConflictError(
            f"Для файла уже существует "
            f"активный запрос №{existing.id}."
        )


def find_file_recommendation(
    recommendations,
    file_object_id
):
    """Поиск рекомендации для конкретного файла."""

    for recommendation in recommendations:

        if recommendation.get("id") == file_object_id:
            return recommendation

    return None


def get_current_recommendation(
    file_object,
    inactivity_days=None
):
    """Повторное вычисление актуальной рекомендации."""

    try:

        parameters = {
            "source_id": file_object.source_id,
        }

        if inactivity_days is not None:

            parameters["inactivity_days"] = (
                inactivity_days
            )

        result = build_analysis_result(
            **parameters
        )

    except AnalyticsError as error:

        raise LifecycleRequestError(
            "Не удалось проверить актуальность "
            "аналитических рекомендаций."
        ) from error

    return find_file_recommendation(
        result["recommendations"],
        file_object.id
    )


def ensure_file_not_protected(recommendation):
    """Защита рекомендуемых к сохранению файлов."""

    if recommendation is None:
        return

    if (
        recommendation.get("is_protected")
        or recommendation.get("action") == "keep"
    ):

        raise LifecycleConflictError(
            "Файл защищён аналитикой: "
            "он является рекомендуемым экземпляром "
            "дубликата или последней версией."
        )


def validate_saved_recommendation(
    file_object,
    user,
    analysis_id
):
    """Проверка сохранённой рекомендации MongoDB."""

    validate_analysis_id(
        analysis_id
    )

    try:

        analysis = get_saved_analysis(
            source_id=file_object.source_id,
            analysis_id=analysis_id,
            user_id=user.id
        )

    except AnalyticsError as error:

        raise LifecycleRequestError(
            "Не удалось получить "
            "сохранённый результат анализа."
        ) from error

    if not analysis.get("recommendations_saved"):
        raise LifecycleRequestError(
            "Рекомендации анализа сохранены "
            "не полностью."
        )

    recommendation = find_file_recommendation(
        analysis.get("recommendations", []),
        file_object.id
    )

    if recommendation is None:
        raise LifecycleNotFoundError(
            "Рекомендация для файла не найдена."
        )

    ensure_file_not_protected(
        recommendation
    )

    action = normalize_action(
        recommendation.get("action")
    )

    # Сравнение сохранённых метаданных
    # с текущими данными инвентаризации.

    if (
        recommendation.get("relative_path")
        != file_object.relative_path

        or recommendation.get("size_bytes")
        != file_object.size_bytes

        or recommendation.get("checksum")
        != file_object.checksum
    ):

        raise LifecycleConflictError(
            "Метаданные файла изменились "
            "после выполнения анализа. "
            "Выполните повторный анализ."
        )

    current = get_current_recommendation(
        file_object=file_object,
        inactivity_days=analysis.get(
            "inactivity_days"
        )
    )

    ensure_file_not_protected(
        current
    )

    if (
        current is None
        or current.get("action") != action
    ):

        raise LifecycleConflictError(
            "Рекомендация больше не актуальна. "
            "Выполните повторный анализ."
        )

    if action == LifecycleAction.DELETE:

        if (
            current.get("duplicate_status")
            != "confirmed"

            or current.get(
                "duplicate_group_signature"
            )
            != recommendation.get(
                "duplicate_group_signature"
            )
        ):

            raise LifecycleConflictError(
                "Подтверждение группы дубликатов "
                "изменилось или отсутствует."
            )

    return current


def build_policy_snapshot(policy):
    """Сохранение параметров правила хранения."""

    return json.dumps(
        {
            "id": policy.id,
            "name": policy.name,
            "category": policy.category,
            "retention_days": policy.retention_days,
            "date_basis": policy.date_basis,
            "expiration_action": (
                policy.expiration_action
            ),
            "automatic_archive": (
                policy.automatic_archive
            ),
            "is_active": policy.is_active,
            "updated_at": (
                policy.updated_at.isoformat()
                if policy.updated_at is not None
                else None
            ),
        },
        ensure_ascii=False
    )


def validate_retention_policy(
    file_object,
    policy_id
):
    """Проверка применимости правила хранения."""

    validate_identifier(
        policy_id,
        "правило хранения"
    )

    policy = db.session.get(
        RetentionPolicy,
        policy_id
    )

    if policy is None or not policy.is_active:
        raise LifecycleRequestError(
            "Правило хранения отсутствует "
            "или отключено."
        )

    category = get_file_category(
        file_object
    )

    if policy.category != category:
        raise LifecycleRequestError(
            "Правило хранения не соответствует "
            "категории файла."
        )

    if policy.expiration_action != "archive":
        raise LifecycleRequestError(
            "Правило предусматривает ручное "
            "рассмотрение, а не архивирование."
        )

    if policy.date_basis not in (
        "created_at",
        "modified_at",
        "accessed_at"
    ):

        raise LifecycleRequestError(
            "Некорректная дата отсчёта "
            "срока хранения."
        )

    reference_date = normalize_datetime(
        getattr(
            file_object,
            policy.date_basis,
            None
        )
    )

    if reference_date is None:
        raise LifecycleRequestError(
            "Неизвестна дата для расчёта "
            "срока хранения."
        )

    now = utc_now()

    if reference_date > now:
        raise LifecycleRequestError(
            "Дата файла находится в будущем."
        )

    elapsed_days = (
        now - reference_date
    ).total_seconds() / 86400

    if elapsed_days < policy.retention_days:
        raise LifecycleConflictError(
            "Срок хранения файла ещё не истёк."
        )

    return policy


def build_lifecycle_request(
    file_object,
    user,
    action,
    origin,
    reason,
    analysis_id=None,
    policy=None
):
    """Формирование запроса и снимка метаданных."""

    return LifecycleRequest(
        file_object_id=file_object.id,

        source_id=file_object.source_id,

        policy_id=(
            policy.id
            if policy is not None
            else None
        ),

        source_name=file_object.source.name,

        source_relative_path=(
            file_object.source.relative_path
        ),

        source_owner_id=(
            file_object.source.owner_id
        ),

        file_name=file_object.name,

        relative_path=file_object.relative_path,

        category=get_file_category(
            file_object
        ),

        size_bytes=file_object.size_bytes,

        checksum=file_object.checksum.lower(),

        file_modified_at=file_object.modified_at,

        action=action,

        origin=origin,

        status=LifecycleStatus.PENDING.value,

        reason=reason,

        analysis_id=analysis_id,

        policy_snapshot=(
            build_policy_snapshot(policy)
            if policy is not None
            else None
        ),

        requested_by_id=user.id,

        requested_at=utc_now()
    )


def add_request_audit(
    lifecycle_request,
    user_id,
    action="lifecycle_request_create",
    status="success",
    extra_details=None
):
    """Добавление записи в журнал аудита."""

    details = {
        "request_id": lifecycle_request.id,

        "file_object_id": (
            lifecycle_request.file_object_id
        ),

        "source_id": lifecycle_request.source_id,

        "file_name": lifecycle_request.file_name,

        "relative_path": (
            lifecycle_request.relative_path
        ),

        "action": lifecycle_request.action,

        "origin": lifecycle_request.origin,

        "request_status": lifecycle_request.status,

        "size_bytes": lifecycle_request.size_bytes,

        "checksum": lifecycle_request.checksum,

        "reason": lifecycle_request.reason,

        "analysis_id": lifecycle_request.analysis_id,

        "policy_id": lifecycle_request.policy_id,
    }

    if extra_details is not None:

        details["additional"] = extra_details

    audit = AuditLog(
        user_id=user_id,

        action=action,

        entity_type="lifecycle_request",

        entity_id=lifecycle_request.id,

        details=json.dumps(
            details,
            ensure_ascii=False,
            default=str
        ),

        status=status
    )

    db.session.add(audit)

    return audit


def save_lifecycle_request(
    lifecycle_request,
    user_id
):
    """Атомарное сохранение запроса и аудита."""

    try:

        db.session.add(
            lifecycle_request
        )

        db.session.flush()

        add_request_audit(
            lifecycle_request=lifecycle_request,
            user_id=user_id
        )

        db.session.commit()

    except IntegrityError as error:

        db.session.rollback()

        raise LifecycleConflictError(
            "Не удалось создать запрос: "
            "возможен конфликт с существующим "
            "активным запросом."
        ) from error

    except SQLAlchemyError as error:

        db.session.rollback()

        raise LifecycleRequestError(
            "Не удалось сохранить запрос "
            "в базе данных."
        ) from error

    return lifecycle_request


def create_manual_request(
    user_id,
    file_object_id,
    action,
    reason
):
    """Создание ручного запроса."""

    user = get_lifecycle_user(
        user_id
    )

    require_create_permission(
        user
    )

    action = normalize_action(
        action
    )

    reason = normalize_reason(
        reason
    )

    file_object = get_request_file(
        user=user,
        file_object_id=file_object_id
    )

    ensure_no_active_request(
        file_object.id
    )

    recommendation = get_current_recommendation(
        file_object
    )

    ensure_file_not_protected(
        recommendation
    )

    lifecycle_request = build_lifecycle_request(
        file_object=file_object,

        user=user,

        action=action,

        origin=RequestOrigin.MANUAL.value,

        reason=reason
    )

    return save_lifecycle_request(
        lifecycle_request=lifecycle_request,
        user_id=user.id
    )


def create_recommendation_request(
    user_id,
    file_object_id,
    analysis_id
):
    """Создание запроса из рекомендаций аналитики."""

    user = get_lifecycle_user(
        user_id
    )

    require_create_permission(
        user
    )

    file_object = get_request_file(
        user=user,
        file_object_id=file_object_id
    )

    ensure_no_active_request(
        file_object.id
    )

    recommendation = validate_saved_recommendation(
        file_object=file_object,
        user=user,
        analysis_id=analysis_id
    )

    action = normalize_action(
        recommendation["action"]
    )

    reason_titles = recommendation.get(
        "reason_titles",
        []
    )

    reason = (
        "Рекомендация комплексного анализа: "
        + "; ".join(reason_titles)
    )

    reason = normalize_reason(
        reason
    )

    lifecycle_request = build_lifecycle_request(
        file_object=file_object,

        user=user,

        action=action,

        origin=RequestOrigin.RECOMMENDATION.value,

        reason=reason,

        analysis_id=analysis_id
    )

    return save_lifecycle_request(
        lifecycle_request=lifecycle_request,
        user_id=user.id
    )


def create_retention_request(
    user_id,
    file_object_id,
    policy_id
):
    """Создание запроса по правилу хранения."""

    user = get_lifecycle_user(
        user_id
    )

    require_create_permission(
        user
    )

    file_object = get_request_file(
        user=user,
        file_object_id=file_object_id
    )

    ensure_no_active_request(
        file_object.id
    )

    policy = validate_retention_policy(
        file_object=file_object,
        policy_id=policy_id
    )

    recommendation = get_current_recommendation(
        file_object
    )

    ensure_file_not_protected(
        recommendation
    )

    reason = (
        f"Истёк срок хранения файла "
        f"по правилу «{policy.name}». "
        f"Установленный срок: "
        f"{policy.retention_days} дней."
    )

    lifecycle_request = build_lifecycle_request(
        file_object=file_object,

        user=user,

        action=LifecycleAction.ARCHIVE.value,

        origin=RequestOrigin.RETENTION.value,

        reason=normalize_reason(reason),

        policy=policy
    )

    return save_lifecycle_request(
        lifecycle_request=lifecycle_request,
        user_id=user.id
    )


def get_lifecycle_request(
    user_id,
    request_id
):
    """Получение запроса с проверкой доступа."""

    user = get_lifecycle_user(
        user_id
    )

    require_read_permission(
        user
    )

    validate_identifier(
        request_id,
        "запрос"
    )

    lifecycle_request = db.session.get(
        LifecycleRequest,
        request_id
    )

    if lifecycle_request is None:
        raise LifecycleNotFoundError(
            "Запрос жизненного цикла не найден."
        )

    if not can_view_request(
        user,
        lifecycle_request
    ):

        raise LifecyclePermissionError(
            "Нет доступа к указанному запросу."
        )

    return lifecycle_request


def build_accessible_requests_query(user):
    """Формирование выборки доступных запросов."""

    require_read_permission(
        user
    )

    query = LifecycleRequest.query

    if not can_view_all_requests(user):

        query = query.filter(
            db.or_(
                LifecycleRequest.source.has(
                    owner_id=user.id
                ),

                db.and_(
                    ~LifecycleRequest.source.has(),

                    LifecycleRequest.source_owner_id
                    == user.id
                )
            )
        )

    return query


def get_lifecycle_requests(
    user_id,
    status=None,
    action=None,
    origin=None,
    source_id=None,
    page=1,
    per_page=20
):
    """Получение списка запросов с фильтрацией."""

    user = get_lifecycle_user(
        user_id
    )

    query = build_accessible_requests_query(
        user
    )

    validate_identifier(
        page,
        "страница"
    )

    if (
        isinstance(per_page, bool)
        or not isinstance(per_page, int)
        or not 1 <= per_page <= 100
    ):

        raise LifecycleRequestError(
            "На странице допускается "
            "от 1 до 100 запросов."
        )

    if status not in (None, "", "all"):

        try:

            status = LifecycleStatus(
                status
            ).value

        except (ValueError, TypeError) as error:

            raise LifecycleRequestError(
                "Некорректный статус запроса."
            ) from error

        query = query.filter(
            LifecycleRequest.status == status
        )

    if action not in (None, "", "all"):

        query = query.filter(
            LifecycleRequest.action
            == normalize_action(action)
        )

    if origin not in (None, "", "all"):

        try:

            origin = RequestOrigin(
                origin
            ).value

        except (ValueError, TypeError) as error:

            raise LifecycleRequestError(
                "Некорректный источник запроса."
            ) from error

        query = query.filter(
            LifecycleRequest.origin == origin
        )

    if source_id is not None:

        validate_identifier(
            source_id,
            "источник данных"
        )

        query = query.filter(
            LifecycleRequest.source_id
            == source_id
        )

    pagination = (
        query
        .order_by(
            LifecycleRequest.requested_at.desc(),
            LifecycleRequest.id.desc()
        )
        .paginate(
            page=page,
            per_page=per_page,
            error_out=False
        )
    )

    return pagination


def get_lifecycle_request_statistics(user_id):
    """Сводные показатели жизненного цикла."""

    user = get_lifecycle_user(
        user_id
    )

    query = build_accessible_requests_query(
        user
    )

    rows = (
        query
        .with_entities(
            LifecycleRequest.status,

            db.func.count(
                LifecycleRequest.id
            ),

            db.func.coalesce(
                db.func.sum(
                    LifecycleRequest.size_bytes
                ),
                0
            )
        )
        .group_by(
            LifecycleRequest.status
        )
        .all()
    )

    status_counts = {
        status.value: 0

        for status in LifecycleStatus
    }

    status_sizes = {
        status.value: 0

        for status in LifecycleStatus
    }

    for status, count, size_bytes in rows:

        status_counts[status] = int(count)

        status_sizes[status] = int(size_bytes)

    active_requests_count = sum(
        status_counts[status.value]

        for status in ACTIVE_REQUEST_STATUSES
    )

    potential_released_bytes = sum(
        status_sizes[status.value]

        for status in (
            LifecycleStatus.PENDING,
            LifecycleStatus.APPROVED,
        )
    )

    completed_archive_bytes = (
        query
        .filter(
            LifecycleRequest.status
            == LifecycleStatus.COMPLETED.value,

            LifecycleRequest.action
            == LifecycleAction.ARCHIVE.value
        )
        .with_entities(
            db.func.coalesce(
                db.func.sum(
                    LifecycleRequest.size_bytes
                ),
                0
            )
        )
        .scalar()
    )

    completed_delete_bytes = (
        query
        .filter(
            LifecycleRequest.status
            == LifecycleStatus.COMPLETED.value,

            LifecycleRequest.action
            == LifecycleAction.DELETE.value
        )
        .with_entities(
            db.func.coalesce(
                db.func.sum(
                    LifecycleRequest.size_bytes
                ),
                0
            )
        )
        .scalar()
    )

    return {
        "total_requests": sum(
            status_counts.values()
        ),

        "active_requests": active_requests_count,

        "pending_requests": (
            status_counts["pending"]
        ),

        "approved_requests": (
            status_counts["approved"]
        ),

        "rejected_requests": (
            status_counts["rejected"]
        ),

        "cancelled_requests": (
            status_counts["cancelled"]
        ),

        "executing_requests": (
            status_counts["executing"]
        ),

        "completed_requests": (
            status_counts["completed"]
        ),

        "failed_requests": (
            status_counts["failed"]
        ),

        "reconciliation_required_requests": (
            status_counts[
                "reconciliation_required"
            ]
        ),

        "potential_released_bytes": (
            potential_released_bytes
        ),

        "completed_archive_bytes": int(
            completed_archive_bytes or 0
        ),

        "completed_delete_bytes": int(
            completed_delete_bytes or 0
        ),

        "status_counts": status_counts,

        "status_sizes": status_sizes,
    }
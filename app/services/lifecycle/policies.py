import json

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.extensions import db

from app.models.user import User
from app.models.audit_log import AuditLog
from app.models.retention_policy import RetentionPolicy

from app.services.lifecycle.categories import (
    CategoryError,
    normalize_category,
    get_category_title,
    classify_file_object,
)

from app.services.lifecycle.constants import (
    RetentionAction,
    RetentionDateBasis,
    READ_ROLES,
    POLICY_MANAGEMENT_ROLES,
    MIN_RETENTION_DAYS,
    MAX_RETENTION_DAYS,
    MAX_POLICY_NAME_LENGTH,
    MAX_DESCRIPTION_LENGTH,
)


# ============================================================
# Исключения модуля
# ============================================================


class RetentionPolicyError(ValueError):
    """Базовая ошибка управления правилами хранения."""


class RetentionPolicyValidationError(RetentionPolicyError):
    """Ошибка проверки параметров правила."""


class RetentionPolicyPermissionError(RetentionPolicyError):
    """Недостаточно прав для выполнения операции."""


class RetentionPolicyNotFoundError(RetentionPolicyError):
    """Правило хранения не найдено."""


class RetentionPolicyConflictError(RetentionPolicyError):
    """Конфликт существующих правил хранения."""


class RetentionPolicyDatabaseError(RetentionPolicyError):
    """Ошибка сохранения или получения данных."""


# ============================================================
# Вспомогательные функции
# ============================================================


def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def validate_positive_id(value, field_title):
    """Проверка идентификатора."""

    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
    ):
        raise RetentionPolicyValidationError(
            f"Некорректный идентификатор: {field_title}."
        )

    return value


def normalize_required_text(value, field_title, max_length):
    """Проверка обязательного текстового поля."""

    if not isinstance(value, str):
        raise RetentionPolicyValidationError(
            f"Поле «{field_title}» должно быть строкой."
        )

    value = value.strip()

    if not value:
        raise RetentionPolicyValidationError(
            f"Поле «{field_title}» обязательно."
        )

    if len(value) > max_length:
        raise RetentionPolicyValidationError(
            f"Поле «{field_title}» не должно превышать "
            f"{max_length} символов."
        )

    return value


def normalize_optional_text(value, field_title, max_length):
    """Проверка необязательного текстового поля."""

    if value is None:
        return None

    if not isinstance(value, str):
        raise RetentionPolicyValidationError(
            f"Поле «{field_title}» должно быть строкой."
        )

    value = value.strip()

    if not value:
        return None

    if len(value) > max_length:
        raise RetentionPolicyValidationError(
            f"Поле «{field_title}» не должно превышать "
            f"{max_length} символов."
        )

    return value


def normalize_boolean(value, field_title):
    """Строгая проверка логического значения."""

    if not isinstance(value, bool):
        raise RetentionPolicyValidationError(
            f"Некорректное значение поля «{field_title}»."
        )

    return value


def normalize_policy_category(category):
    """Проверка категории правила хранения."""

    try:
        return normalize_category(category).value

    except CategoryError as error:
        raise RetentionPolicyValidationError(
            str(error)
        ) from error


def normalize_retention_days(retention_days):
    """Проверка срока хранения."""

    if (
        isinstance(retention_days, bool)
        or not isinstance(retention_days, int)
    ):
        raise RetentionPolicyValidationError(
            "Срок хранения должен быть целым числом."
        )

    if not (
        MIN_RETENTION_DAYS
        <= retention_days
        <= MAX_RETENTION_DAYS
    ):
        raise RetentionPolicyValidationError(
            "Срок хранения должен составлять от "
            f"{MIN_RETENTION_DAYS} до "
            f"{MAX_RETENTION_DAYS} дней."
        )

    return retention_days


def normalize_date_basis(date_basis):
    """Проверка основания для расчёта срока хранения."""

    if not isinstance(date_basis, str):
        raise RetentionPolicyValidationError(
            "Некорректное основание срока хранения."
        )

    try:
        return RetentionDateBasis(
            date_basis.strip().casefold()
        ).value

    except ValueError as error:
        raise RetentionPolicyValidationError(
            "Неизвестное основание срока хранения."
        ) from error


def normalize_expiration_action(expiration_action):
    """Проверка действия после истечения срока."""

    if not isinstance(expiration_action, str):
        raise RetentionPolicyValidationError(
            "Некорректное действие после истечения срока."
        )

    try:
        return RetentionAction(
            expiration_action.strip().casefold()
        ).value

    except ValueError as error:
        raise RetentionPolicyValidationError(
            "Неизвестное действие после истечения срока."
        ) from error


# ============================================================
# Проверка полномочий
# ============================================================


def get_policy_user(user_id):
    """Получение активного пользователя системы."""

    validate_positive_id(
        user_id,
        "пользователь"
    )

    user = db.session.get(
        User,
        user_id
    )

    if user is None or not user.is_active:
        raise RetentionPolicyPermissionError(
            "Пользователь не найден или отключён."
        )

    return user


def can_view_retention_policies(user):
    """Проверка права просмотра правил."""

    return (
        isinstance(user, User)
        and user.is_active
        and user.has_role(*READ_ROLES)
    )


def can_manage_retention_policies(user):
    """Проверка права управления правилами."""

    return (
        isinstance(user, User)
        and user.is_active
        and user.has_role(
            *POLICY_MANAGEMENT_ROLES
        )
    )


def require_policy_view_permission(user_id):
    """Обязательная проверка права просмотра."""

    user = get_policy_user(user_id)

    if not can_view_retention_policies(user):
        raise RetentionPolicyPermissionError(
            "Недостаточно прав для просмотра "
            "правил хранения."
        )

    return user


def require_policy_management_permission(user_id):
    """Обязательная проверка права управления."""

    user = get_policy_user(user_id)

    if not can_manage_retention_policies(user):
        raise RetentionPolicyPermissionError(
            "Управление правилами хранения "
            "доступно только дата-стюарду."
        )

    return user


# ============================================================
# Проверка параметров правила
# ============================================================


def validate_policy_data(
    name,
    category,
    retention_days,
    description=None,
    date_basis="modified_at",
    expiration_action="review",
    automatic_archive=False,
    is_active=True,
):
    """Комплексная проверка параметров правила."""

    name = normalize_required_text(
        name,
        "Название правила",
        MAX_POLICY_NAME_LENGTH
    )

    category = normalize_policy_category(
        category
    )

    description = normalize_optional_text(
        description,
        "Описание",
        MAX_DESCRIPTION_LENGTH
    )

    retention_days = normalize_retention_days(
        retention_days
    )

    date_basis = normalize_date_basis(
        date_basis
    )

    expiration_action = normalize_expiration_action(
        expiration_action
    )

    automatic_archive = normalize_boolean(
        automatic_archive,
        "Автоматическое архивирование"
    )

    is_active = normalize_boolean(
        is_active,
        "Активность правила"
    )

    if (
        automatic_archive
        and expiration_action
        != RetentionAction.ARCHIVE.value
    ):
        raise RetentionPolicyValidationError(
            "Автоматическое архивирование доступно "
            "только для действия «Архивирование»."
        )

    return {
        "name": name,
        "category": category,
        "description": description,
        "retention_days": retention_days,
        "date_basis": date_basis,
        "expiration_action": expiration_action,
        "automatic_archive": automatic_archive,
        "is_active": is_active,
    }


# ============================================================
# Получение и представление данных
# ============================================================


def serialize_datetime(value):
    """Преобразование даты в строку ISO 8601."""

    if value is None:
        return None

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    ).isoformat()


def serialize_retention_policy(policy):
    """Преобразование правила в словарь."""

    if not isinstance(policy, RetentionPolicy):
        raise RetentionPolicyValidationError(
            "Некорректный объект правила хранения."
        )

    return {
        "id": policy.id,
        "name": policy.name,
        "category": policy.category,
        "category_title": get_category_title(
            policy.category
        ),
        "description": policy.description,
        "retention_days": policy.retention_days,
        "date_basis": policy.date_basis,
        "date_basis_title": policy.date_basis_title,
        "expiration_action": policy.expiration_action,
        "expiration_action_title": (
            policy.expiration_action_title
        ),
        "automatic_archive": policy.automatic_archive,
        "is_active": policy.is_active,
        "status_title": policy.status_title,
        "created_by_id": policy.created_by_id,
        "updated_by_id": policy.updated_by_id,
        "created_at": serialize_datetime(
            policy.created_at
        ),
        "updated_at": serialize_datetime(
            policy.updated_at
        ),
    }


def get_policy_or_raise(policy_id):
    """Внутреннее получение правила по идентификатору."""

    validate_positive_id(
        policy_id,
        "правило хранения"
    )

    policy = db.session.get(
        RetentionPolicy,
        policy_id
    )

    if policy is None:
        raise RetentionPolicyNotFoundError(
            "Правило хранения не найдено."
        )

    return policy


def get_retention_policy(user_id, policy_id):
    """Получение правила с проверкой полномочий."""

    require_policy_view_permission(
        user_id
    )

    return get_policy_or_raise(
        policy_id
    )


def get_retention_policies(
    user_id,
    category=None,
    is_active=None,
):
    """Получение списка правил хранения."""

    require_policy_view_permission(
        user_id
    )

    query = RetentionPolicy.query

    if category is not None:

        category = normalize_policy_category(
            category
        )

        query = query.filter(
            RetentionPolicy.category == category
        )

    if is_active is not None:

        is_active = normalize_boolean(
            is_active,
            "Активность правила"
        )

        query = query.filter(
            RetentionPolicy.is_active == is_active
        )

    return query.order_by(
        RetentionPolicy.is_active.desc(),
        RetentionPolicy.category.asc(),
        RetentionPolicy.name.asc(),
        RetentionPolicy.id.asc(),
    ).all()


def find_policy_by_category(
    category,
    active_only=False,
):
    """Внутренний поиск правила по категории."""

    category = normalize_policy_category(
        category
    )

    active_only = normalize_boolean(
        active_only,
        "Только активные правила"
    )

    query = RetentionPolicy.query.filter(
        RetentionPolicy.category == category
    )

    if active_only:

        query = query.filter(
            RetentionPolicy.is_active.is_(True)
        )

    return query.one_or_none()


def get_policy_for_file_object(file_object):
    """Внутренний подбор активного правила для файла."""

    try:
        category = classify_file_object(
            file_object
        )

    except CategoryError as error:
        raise RetentionPolicyValidationError(
            str(error)
        ) from error

    return find_policy_by_category(
        category,
        active_only=True
    )


# ============================================================
# Предотвращение конфликтов
# ============================================================


def ensure_unique_policy_category(
    category,
    exclude_policy_id=None,
):
    """Проверка уникальности категории правила."""

    category = normalize_policy_category(
        category
    )

    query = RetentionPolicy.query.filter(
        RetentionPolicy.category == category
    )

    if exclude_policy_id is not None:

        validate_positive_id(
            exclude_policy_id,
            "правило хранения"
        )

        query = query.filter(
            RetentionPolicy.id != exclude_policy_id
        )

    existing_policy = query.first()

    if existing_policy is not None:

        category_title = get_category_title(
            category
        )

        raise RetentionPolicyConflictError(
            f"Для категории «{category_title}» "
            "уже существует правило хранения. "
            "Измените существующее правило."
        )


# ============================================================
# Журналирование
# ============================================================


def add_policy_audit(
    user_id,
    action,
    policy_id,
    details=None,
):
    """Добавление записи в журнал аудита."""

    audit_log = AuditLog(
        user_id=user_id,
        action=action,
        entity_type="retention_policy",
        entity_id=policy_id,
        details=json.dumps(
            details or {},
            ensure_ascii=False
        ),
        status="success",
        created_at=utc_now(),
    )

    db.session.add(
        audit_log
    )

    return audit_log


# ============================================================
# Создание правила
# ============================================================


def create_retention_policy(
    user_id,
    name,
    category,
    retention_days,
    description=None,
    date_basis="modified_at",
    expiration_action="review",
    automatic_archive=False,
    is_active=True,
):
    """Создание нового правила хранения."""

    user = require_policy_management_permission(
        user_id
    )

    data = validate_policy_data(
        name=name,
        category=category,
        retention_days=retention_days,
        description=description,
        date_basis=date_basis,
        expiration_action=expiration_action,
        automatic_archive=automatic_archive,
        is_active=is_active,
    )

    ensure_unique_policy_category(
        data["category"]
    )

    now = utc_now()

    policy = RetentionPolicy(
        **data,
        created_by_id=user.id,
        created_at=now,
        updated_at=now,
    )

    try:

        db.session.add(
            policy
        )

        db.session.flush()

        add_policy_audit(
            user_id=user.id,
            action="retention_policy_create",
            policy_id=policy.id,
            details={
                "policy": serialize_retention_policy(
                    policy
                ),
            },
        )

        db.session.commit()

        return policy

    except IntegrityError as error:

        db.session.rollback()

        raise RetentionPolicyConflictError(
            "Не удалось создать правило: "
            "нарушено ограничение целостности данных."
        ) from error

    except SQLAlchemyError as error:

        db.session.rollback()

        raise RetentionPolicyDatabaseError(
            "Не удалось сохранить правило хранения."
        ) from error


# ============================================================
# Редактирование правила
# ============================================================


def update_retention_policy(
    user_id,
    policy_id,
    name,
    category,
    retention_days,
    description=None,
    date_basis="modified_at",
    expiration_action="review",
    automatic_archive=False,
    is_active=True,
):
    """Изменение существующего правила хранения."""

    user = require_policy_management_permission(
        user_id
    )

    policy = get_policy_or_raise(
        policy_id
    )

    data = validate_policy_data(
        name=name,
        category=category,
        retention_days=retention_days,
        description=description,
        date_basis=date_basis,
        expiration_action=expiration_action,
        automatic_archive=automatic_archive,
        is_active=is_active,
    )

    ensure_unique_policy_category(
        data["category"],
        exclude_policy_id=policy.id
    )

    previous_data = serialize_retention_policy(
        policy
    )

    changes = {}

    for field, new_value in data.items():

        old_value = getattr(
            policy,
            field
        )

        if old_value != new_value:

            changes[field] = {
                "old": old_value,
                "new": new_value,
            }

    if not changes:
        return policy

    try:

        for field, value in data.items():

            setattr(
                policy,
                field,
                value
            )

        policy.updated_by_id = user.id
        policy.updated_at = utc_now()

        db.session.flush()

        add_policy_audit(
            user_id=user.id,
            action="retention_policy_update",
            policy_id=policy.id,
            details={
                "previous": previous_data,
                "current": serialize_retention_policy(
                    policy
                ),
                "changes": changes,
            },
        )

        db.session.commit()

        return policy

    except IntegrityError as error:

        db.session.rollback()

        raise RetentionPolicyConflictError(
            "Не удалось изменить правило: "
            "нарушено ограничение целостности данных."
        ) from error

    except SQLAlchemyError as error:

        db.session.rollback()

        raise RetentionPolicyDatabaseError(
            "Не удалось обновить правило хранения."
        ) from error


# ============================================================
# Активация и деактивация
# ============================================================


def set_retention_policy_active(
    user_id,
    policy_id,
    is_active,
):
    """Изменение активности правила хранения."""

    user = require_policy_management_permission(
        user_id
    )

    policy = get_policy_or_raise(
        policy_id
    )

    is_active = normalize_boolean(
        is_active,
        "Активность правила"
    )

    if policy.is_active == is_active:
        return policy

    previous_status = policy.is_active

    action = (
        "retention_policy_activate"
        if is_active
        else "retention_policy_deactivate"
    )

    try:

        policy.is_active = is_active
        policy.updated_by_id = user.id
        policy.updated_at = utc_now()

        db.session.flush()

        add_policy_audit(
            user_id=user.id,
            action=action,
            policy_id=policy.id,
            details={
                "category": policy.category,
                "name": policy.name,
                "previous_status": previous_status,
                "current_status": is_active,
            },
        )

        db.session.commit()

        return policy

    except SQLAlchemyError as error:

        db.session.rollback()

        raise RetentionPolicyDatabaseError(
            "Не удалось изменить активность "
            "правила хранения."
        ) from error


def activate_retention_policy(
    user_id,
    policy_id,
):
    """Активация правила."""

    return set_retention_policy_active(
        user_id=user_id,
        policy_id=policy_id,
        is_active=True,
    )


def deactivate_retention_policy(
    user_id,
    policy_id,
):
    """Деактивация правила."""

    return set_retention_policy_active(
        user_id=user_id,
        policy_id=policy_id,
        is_active=False,
    )


# ============================================================
# Сводные показатели
# ============================================================


def get_retention_policy_overview(user_id):
    """Получение сводной статистики правил хранения."""

    policies = get_retention_policies(
        user_id
    )

    active_policies = [
        policy
        for policy in policies
        if policy.is_active
    ]

    archive_policies = [
        policy
        for policy in active_policies
        if policy.expiration_action
        == RetentionAction.ARCHIVE.value
    ]

    review_policies = [
        policy
        for policy in active_policies
        if policy.expiration_action
        == RetentionAction.REVIEW.value
    ]

    automatic_archive_policies = [
        policy
        for policy in archive_policies
        if policy.automatic_archive
    ]

    return {
        "total_policies": len(policies),

        "active_policies": len(
            active_policies
        ),

        "inactive_policies": (
            len(policies)
            - len(active_policies)
        ),

        "archive_policies": len(
            archive_policies
        ),

        "review_policies": len(
            review_policies
        ),

        "automatic_archive_policies": len(
            automatic_archive_policies
        ),

        "covered_categories": len({
            policy.category
            for policy in active_policies
        }),

        "min_retention_days": min(
            (
                policy.retention_days
                for policy in active_policies
            ),
            default=None,
        ),

        "max_retention_days": max(
            (
                policy.retention_days
                for policy in active_policies
            ),
            default=None,
        ),
    }
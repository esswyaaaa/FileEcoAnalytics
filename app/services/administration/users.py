import json

from email_validator import (
    validate_email,
    EmailNotValidError,
)

from sqlalchemy import (
    select,
    func,
    or_,
    text,
)

from sqlalchemy.exc import (
    IntegrityError,
    SQLAlchemyError,
)

from app.extensions import db

from app.models import (
    User,
    Role,
    AuditLog,
)

from app.services.administration.constants import (
    AVAILABLE_ROLES,
    ADMINISTRATION_ROLES,
    AUDIT_READ_ROLES,
    MIN_PASSWORD_LENGTH,
    MAX_PASSWORD_LENGTH,
)

from app.services.administration.exceptions import (
    AdministrationError,
    AdministrationPermissionError,
    AdministrationNotFoundError,
    AdministrationValidationError,
    AdministrationConflictError,
    AdministrationDatabaseError,
)


def require_user(user_id, roles):

    user = db.session.get(
        User,
        user_id,
        populate_existing=True,
    )

    if (
        user is None
        or not user.is_active
        or not user.has_role(*roles)
    ):
        raise AdministrationPermissionError(
            "Недостаточно прав доступа."
        )

    return user


def require_administrator(user_id):

    return require_user(
        user_id,
        ADMINISTRATION_ROLES,
    )


def require_audit_reader(user_id):

    return require_user(
        user_id,
        AUDIT_READ_ROLES,
    )


def get_user_record(user_id):

    user = db.session.get(
        User,
        user_id,
    )

    if user is None:

        raise AdministrationNotFoundError(
            "Пользователь не найден."
        )

    return user


def get_role_record(role_id):

    role = db.session.get(
        Role,
        role_id,
    )

    if (
        role is None
        or role.name not in AVAILABLE_ROLES
    ):

        raise AdministrationValidationError(
            "Выбрана недопустимая роль."
        )

    return role


def add_user_audit(
    actor_id,
    action,
    target_id,
    details=None,
):

    record = AuditLog(
        user_id=actor_id,
        action=action,
        entity_type="user",
        entity_id=target_id,
        details=json.dumps(
            details or {},
            ensure_ascii=False,
            default=str,
        ),
        status="success",
    )

    db.session.add(record)

    return record


def begin_user_write():

    """
    Сериализация операций изменения пользователей
    в используемой проектом базе SQLite.

    Сервис должен вызываться как самостоятельная
    операция, без незавершённых внешних изменений.
    """

    if (
        db.session.new
        or db.session.dirty
        or db.session.deleted
    ):

        raise AdministrationConflictError(
            "Обнаружена незавершённая операция."
        )

    db.session.rollback()

    if db.engine.dialect.name != "sqlite":

        raise AdministrationDatabaseError(
            "Данный механизм блокировки "
            "предназначен для SQLite."
        )

    db.session.execute(
        text("BEGIN IMMEDIATE")
    )


def validate_username(value):

    if not isinstance(value, str):

        raise AdministrationValidationError(
            "Некорректный логин."
        )

    value = value.strip().lower()

    if not 3 <= len(value) <= 80:

        raise AdministrationValidationError(
            "Логин должен содержать "
            "от 3 до 80 символов."
        )

    if not all(
        char.isalnum() or char in "_-."
        for char in value
    ):

        raise AdministrationValidationError(
            "Логин содержит недопустимые символы."
        )

    return value


def validate_full_name(value):

    if not isinstance(value, str):

        raise AdministrationValidationError(
            "Некорректное имя пользователя."
        )

    value = value.strip()

    if not 1 <= len(value) <= 150:

        raise AdministrationValidationError(
            "Имя должно содержать "
            "от 1 до 150 символов."
        )

    return value


def validate_user_email(value):

    if not isinstance(value, str):

        raise AdministrationValidationError(
            "Некорректный email."
        )

    try:

        normalized = validate_email(
            value.strip(),
            check_deliverability=False,
        ).normalized.lower()

    except EmailNotValidError as error:

        raise AdministrationValidationError(
            "Введите корректный email."
        ) from error

    if len(normalized) > 254:

        raise AdministrationValidationError(
            "Email слишком длинный."
        )

    return normalized


def validate_password(password):

    if (
        not isinstance(password, str)
        or not MIN_PASSWORD_LENGTH
        <= len(password)
        <= MAX_PASSWORD_LENGTH
    ):

        raise AdministrationValidationError(
            "Пароль должен содержать "
            "от 12 до 128 символов."
        )

    return password


def ensure_unique_user(
    username,
    email,
    exclude_id=None,
):

    statement = select(User).where(
        or_(
            User.username == username,
            User.email == email,
        )
    )

    if exclude_id is not None:

        statement = statement.where(
            User.id != exclude_id
        )

    existing = db.session.scalar(
        statement.limit(1)
    )

    if existing is not None:

        raise AdministrationConflictError(
            "Логин или email уже используется."
        )


def count_active_administrators():

    return db.session.scalar(
        select(func.count(User.id))
        .join(Role)
        .where(
            Role.name == "admin",
            User.is_active.is_(True),
        )
    ) or 0


def ensure_administrator_protected(
    actor,
    target,
    new_role_name,
    new_active_status,
):

    if actor.id == target.id:

        if (
            new_role_name != target.role.name
            or not new_active_status
        ):

            raise AdministrationConflictError(
                "Нельзя изменить собственную роль "
                "или заблокировать свой аккаунт."
            )

    removes_active_admin = (
        target.is_active
        and target.has_role("admin")
        and (
            new_role_name != "admin"
            or not new_active_status
        )
    )

    if (
        removes_active_admin
        and count_active_administrators() <= 1
    ):

        raise AdministrationConflictError(
            "Нельзя отключить последнего "
            "активного администратора."
        )


def create_user(
    actor_id,
    username,
    email,
    full_name,
    password,
    role_id,
):

    try:

        begin_user_write()

        require_administrator(actor_id)

        username = validate_username(username)

        email = validate_user_email(email)

        full_name = validate_full_name(full_name)

        password = validate_password(password)

        role = get_role_record(role_id)

        ensure_unique_user(
            username,
            email,
        )

        user = User(
            username=username,
            email=email,
            full_name=full_name,
            role=role,
            is_active=True,
        )

        user.set_password(password)

        db.session.add(user)

        db.session.flush()

        add_user_audit(
            actor_id=actor_id,
            action="user_create",
            target_id=user.id,
            details={
                "username": user.username,
                "role": role.name,
                "is_active": True,
            },
        )

        db.session.commit()

        return user

    except AdministrationError:

        db.session.rollback()

        raise

    except IntegrityError as error:

        db.session.rollback()

        raise AdministrationConflictError(
            "Пользователь с таким логином "
            "или email уже существует."
        ) from error

    except SQLAlchemyError as error:

        db.session.rollback()

        raise AdministrationDatabaseError(
            "Не удалось создать пользователя."
        ) from error

    except Exception:

        db.session.rollback()

        raise


def update_user(
    actor_id,
    target_id,
    username,
    email,
    full_name,
    role_id,
):

    try:

        begin_user_write()

        actor = require_administrator(actor_id)

        target = get_user_record(target_id)

        role = get_role_record(role_id)

        username = validate_username(username)

        email = validate_user_email(email)

        full_name = validate_full_name(full_name)

        ensure_unique_user(
            username,
            email,
            exclude_id=target.id,
        )

        ensure_administrator_protected(
            actor=actor,
            target=target,
            new_role_name=role.name,
            new_active_status=target.is_active,
        )

        changes = {}

        for field, value in {
            "username": username,
            "email": email,
            "full_name": full_name,
        }.items():

            previous = getattr(target, field)

            if previous != value:

                changes[field] = {
                    "before": previous,
                    "after": value,
                }

                setattr(target, field, value)

        previous_role = target.role.name

        if previous_role != role.name:

            target.role = role

            add_user_audit(
                actor_id,
                "user_role_change",
                target.id,
                {
                    "before": previous_role,
                    "after": role.name,
                },
            )

        if changes:

            add_user_audit(
                actor_id,
                "user_update",
                target.id,
                changes,
            )

        db.session.commit()

        return target

    except AdministrationError:

        db.session.rollback()

        raise

    except IntegrityError as error:

        db.session.rollback()

        raise AdministrationConflictError(
            "Логин или email уже используется."
        ) from error

    except SQLAlchemyError as error:

        db.session.rollback()

        raise AdministrationDatabaseError(
            "Не удалось сохранить изменения."
        ) from error

    except Exception:

        db.session.rollback()

        raise


def set_user_active(
    actor_id,
    target_id,
    is_active,
):

    try:

        begin_user_write()

        actor = require_administrator(actor_id)

        target = get_user_record(target_id)

        if not isinstance(is_active, bool):

            raise AdministrationValidationError(
                "Некорректный статус пользователя."
            )

        ensure_administrator_protected(
            actor=actor,
            target=target,
            new_role_name=target.role.name,
            new_active_status=is_active,
        )

        previous = target.is_active

        if previous != is_active:

            target.is_active = is_active

            action = (
                "user_activate"
                if is_active
                else "user_deactivate"
            )

            add_user_audit(
                actor_id,
                action,
                target.id,
                {
                    "before": previous,
                    "after": is_active,
                    "username": target.username,
                },
            )

        db.session.commit()

        return target

    except AdministrationError:

        db.session.rollback()

        raise

    except SQLAlchemyError as error:

        db.session.rollback()

        raise AdministrationDatabaseError(
            "Не удалось изменить статус пользователя."
        ) from error

    except Exception:

        db.session.rollback()

        raise


def reset_user_password(
    actor_id,
    target_id,
    password,
    administrator_password,
):

    try:

        begin_user_write()

        actor = require_administrator(actor_id)

        target = get_user_record(target_id)

        if (
            not isinstance(
                administrator_password,
                str,
            )
            or not 1 <= len(
                administrator_password
            ) <= MAX_PASSWORD_LENGTH
            or not actor.check_password(
                administrator_password
            )
        ):

            raise AdministrationPermissionError(
                "Не удалось подтвердить "
                "полномочия администратора."
            )

        password = validate_password(password)

        target.set_password(password)

        add_user_audit(
            actor_id,
            "user_password_reset",
            target.id,
            {
                "username": target.username,
                "password_changed": True,
            },
        )

        db.session.commit()

        return target

    except AdministrationError:

        db.session.rollback()

        raise

    except SQLAlchemyError as error:

        db.session.rollback()

        raise AdministrationDatabaseError(
            "Не удалось изменить пароль."
        ) from error

    except Exception:

        db.session.rollback()

        raise


def get_users(
    actor_id,
    search="",
    role_id=None,
    status="",
    sort="newest",
):

    require_administrator(actor_id)

    statement = select(User)

    search = (search or "").strip()[:150]

    if search:

        statement = statement.where(
            or_(
                User.username.contains(
                    search,
                    autoescape=True,
                ),
                User.email.contains(
                    search,
                    autoescape=True,
                ),
                User.full_name.contains(
                    search,
                    autoescape=True,
                ),
            )
        )

    if role_id:

        statement = statement.where(
            User.role_id == role_id
        )

    if status == "active":

        statement = statement.where(
            User.is_active.is_(True)
        )

    elif status == "inactive":

        statement = statement.where(
            User.is_active.is_(False)
        )

    ordering = {
        "newest": User.created_at.desc(),
        "oldest": User.created_at.asc(),
        "username": User.username.asc(),
        "name": User.full_name.asc(),
        "last_login": User.last_login_at.desc(),
    }

    return statement.order_by(
        ordering.get(
            sort,
            User.created_at.desc(),
        ),
        User.id.desc(),
    )


def get_user_detail(
    actor_id,
    target_id,
):

    require_administrator(actor_id)

    return get_user_record(target_id)


def get_roles(actor_id):

    require_administrator(actor_id)

    return db.session.scalars(
        select(Role)
        .where(
            Role.name.in_(AVAILABLE_ROLES)
        )
        .order_by(Role.id)
    ).all()


def get_administration_overview(actor_id):

    require_administrator(actor_id)

    total = db.session.scalar(
        select(func.count(User.id))
    ) or 0

    active = db.session.scalar(
        select(func.count(User.id))
        .where(User.is_active.is_(True))
    ) or 0

    role_rows = db.session.execute(
        select(
            Role.name,
            Role.title,
            func.count(User.id),
        )
        .outerjoin(
            User,
            User.role_id == Role.id,
        )
        .group_by(
            Role.id,
            Role.name,
            Role.title,
        )
        .order_by(Role.id)
    ).all()

    latest_users = db.session.scalars(
        select(User)
        .order_by(
            User.created_at.desc(),
            User.id.desc(),
        )
        .limit(5)
    ).all()

    return {
        "total_users": total,
        "active_users": active,
        "inactive_users": total - active,
        "active_administrators":
            count_active_administrators(),
        "roles": [
            {
                "name": name,
                "title": title,
                "count": count,
            }
            for name, title, count in role_rows
        ],
        "latest_users": latest_users,
    }
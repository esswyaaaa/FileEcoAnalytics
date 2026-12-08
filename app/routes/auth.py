
from datetime import datetime, timezone

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    current_app,
    session,
    abort
)

from flask_login import (
    current_user,
    login_user,
    logout_user,
    login_required
)
from app.services.login_security import (
    check_login_attempt,
    clear_login_attempts,
)

from email_validator import (
    validate_email,
    EmailNotValidError
)

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.extensions import db
from app.models import User, Role, AuditLog
from app.forms.auth import (
    RegistrationForm,
    LoginForm,
    LogoutForm
)


auth_bp = Blueprint("auth", __name__)


def add_auth_audit(
    action,
    user_id=None,
    details=None,
    status="success"
):
    """Добавление события авторизации в журнал аудита."""

    event = AuditLog(
        user_id=user_id,
        action=action,
        entity_type="user",
        entity_id=user_id,
        details=details,
        status=status
    )

    db.session.add(event)

    return event


def record_auth_event(
    action,
    user_id=None,
    details=None,
    status="success"
):
    """Сохранение независимого события безопасности."""

    try:
        add_auth_audit(
            action=action,
            user_id=user_id,
            details=details,
            status=status
        )

        db.session.commit()

        return True

    except SQLAlchemyError:
        db.session.rollback()

        current_app.logger.error(
            "Не удалось сохранить событие авторизации: %s",
            action
        )

        return False


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Регистрация нового пользователя."""

    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = RegistrationForm()

    if form.validate_on_submit():

        username = form.username.data
        full_name = form.full_name.data

        try:
            email = validate_email(
                form.email.data,
                check_deliverability=False
            ).normalized.lower()

        except EmailNotValidError:
            form.email.errors.append(
                "Введите корректный email."
            )

            return render_template(
                "auth/register.html",
                form=form
            )

        if len(email) > 254:
            form.email.errors.append(
                "Слишком длинный email."
            )

            return render_template(
                "auth/register.html",
                form=form
            )

        try:
            existing_username = db.session.scalar(
                select(User).where(
                    User.username == username
                )
            )

            existing_email = db.session.scalar(
                select(User).where(
                    User.email == email
                )
            )

            if existing_username is not None:
                form.username.errors.append(
                    "Этот логин уже используется."
                )

            if existing_email is not None:
                form.email.errors.append(
                    "Этот email уже используется."
                )

            if (
                existing_username is not None
                or existing_email is not None
            ):
                return render_template(
                    "auth/register.html",
                    form=form
                )

            owner_role = db.session.scalar(
                select(Role).where(
                    Role.name == "owner"
                )
            )

            if owner_role is None:
                current_app.logger.error(
                    "Системная роль owner отсутствует."
                )

                flash(
                    "Регистрация временно недоступна. "
                    "Обратитесь к администратору.",
                    "danger"
                )

                return render_template(
                    "auth/register.html",
                    form=form
                )

            user = User(
                username=username,
                email=email,
                full_name=full_name,
                role=owner_role,
                is_active=True
            )

            user.set_password(form.password.data)

            db.session.add(user)
            db.session.flush()

            add_auth_audit(
                action="auth_register",
                user_id=user.id,
                details=(
                    "Самостоятельная регистрация "
                    "пользователя с ролью владельца данных."
                )
            )

            db.session.commit()

        except IntegrityError:
            db.session.rollback()

            flash(
                "Пользователь с таким логином "
                "или email уже существует.",
                "danger"
            )

            return render_template(
                "auth/register.html",
                form=form
            )

        except SQLAlchemyError:
            db.session.rollback()

            current_app.logger.error(
                "Ошибка базы данных при регистрации."
            )

            flash(
                "Не удалось выполнить регистрацию. "
                "Попробуйте позднее.",
                "danger"
            )

            return render_template(
                "auth/register.html",
                form=form
            )

        flash(
            "Регистрация успешно завершена. "
            "Теперь вы можете войти в систему.",
            "success"
        )

        return redirect(url_for("auth.login"))

    return render_template(
        "auth/register.html",
        form=form
    )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Вход пользователя в систему."""

    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = LoginForm()

    if form.validate_on_submit():

        retry_after, login_attempt = (
            check_login_attempt(
                form.username.data
            )
        )

        if retry_after > 0:

            flash(
                "Слишком много попыток входа. "
                "Попробуйте позднее.",
                "warning"
            )

            return (
                render_template(
                    "auth/login.html",
                    form=form
                ),
                429,
                {
                    "Retry-After": str(retry_after)
                }
            )

        try:
            user = db.session.scalar(
                select(User).where(
                    User.username == form.username.data
                )
            )

            if (
                user is None
                or not user.check_password(form.password.data)
                or not user.is_active
            ):

                if user is None:
                    details = (
                        "Попытка входа в неизвестную "
                        "учётную запись."
                    )

                elif not user.is_active:
                    details = (
                        "Попытка входа в заблокированную "
                        "учётную запись."
                    )

                else:
                    details = (
                        "Введён неверный пароль."
                    )

                record_auth_event(
                    action="auth_login_failed",
                    user_id=None,
                    details=(
                        f"{details} "
                        f"Логин: {form.username.data!r}"
                    ),
                    status="failed"
                )

                flash(
                    "Неверный логин или пароль, "
                    "либо учётная запись недоступна.",
                    "danger"
                )

                return render_template(
                    "auth/login.html",
                    form=form
                )

            user.last_login_at = datetime.now(
                timezone.utc
            )

            add_auth_audit(
                action="auth_login",
                user_id=user.id,
                details=(
                    "Успешная авторизация пользователя."
                )
            )

            db.session.commit()

        except SQLAlchemyError:
            db.session.rollback()

            current_app.logger.error(
                "Ошибка базы данных при входе."
            )

            flash(
                "Не удалось выполнить вход. "
                "Попробуйте позднее.",
                "danger"
            )

            return render_template(
                "auth/login.html",
                form=form
            )

        clear_login_attempts(
            form.username.data,
            login_attempt,
        )

        session.clear()

        login_user(user, remember=False)

        flash(
            "Вы успешно авторизованы.",
            "success"
        )

        return redirect(url_for("main.index"))

    return render_template(
        "auth/login.html",
        form=form
    )


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Завершение пользовательского сеанса."""

    form = LogoutForm()

    if not form.validate_on_submit():
        abort(400)

    user_id = current_user.id

    record_auth_event(
        action="auth_logout",
        user_id=user_id,
        details=(
            "Пользователь завершил сеанс работы."
        )
    )

    logout_user()
    session.clear()

    flash(
        "Вы вышли из системы.",
        "success"
    )

    return redirect(url_for("auth.login"))

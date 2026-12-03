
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

from email_validator import (
    validate_email,
    EmailNotValidError
)

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.extensions import db
from app.models import User, Role
from app.forms.auth import (
    RegistrationForm,
    LoginForm,
    LogoutForm
)


auth_bp = Blueprint("auth", __name__)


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

        session.clear()

        login_user(user, remember=False)

        flash(
            "Вы успешно вошли в систему.",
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

    logout_user()
    session.clear()

    flash(
        "Вы вышли из системы.",
        "success"
    )

    return redirect(url_for("auth.login"))

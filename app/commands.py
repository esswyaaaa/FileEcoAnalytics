
import click

from email_validator import (
    validate_email,
    EmailNotValidError
)
from flask.cli import with_appcontext
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Role, User


DEFAULT_ROLES = [
    {
        "name": "owner",
        "title": "Владелец данных",
        "description": (
            "Управление собственными данными "
            "и проведение экспериментов."
        )
    },
    {
        "name": "steward",
        "title": "Дата-стюард",
        "description": (
            "Контроль качества данных, "
            "анализ и каталогизация."
        )
    },
    {
        "name": "admin",
        "title": "Администратор",
        "description": (
            "Управление пользователями, ролями "
            "и настройками системы."
        )
    },
    {
        "name": "auditor",
        "title": "Аудитор",
        "description": (
            "Просмотр журналов, отчётов "
            "и результатов исследований."
        )
    }
]


@click.command("init-roles")
@with_appcontext
def init_roles():
    """Создание начальных ролей системы."""

    created = 0

    for role_data in DEFAULT_ROLES:

        existing_role = db.session.scalar(
            select(Role).where(
                Role.name == role_data["name"]
            )
        )

        if existing_role is None:
            role = Role(**role_data)

            db.session.add(role)

            created += 1

            click.echo(
                f"Создана роль: {role_data['name']}"
            )
        else:
            click.echo(
                f"Роль уже существует: "
                f"{role_data['name']}"
            )

    try:
        db.session.commit()

    except IntegrityError:
        db.session.rollback()

        raise click.ClickException(
            "Не удалось сохранить роли."
        )

    click.echo(f"Создано новых ролей: {created}")


@click.command("create-admin")
@with_appcontext
def create_admin():
    """Безопасное создание администратора."""

    admin_role = db.session.scalar(
        select(Role).where(Role.name == "admin")
    )

    if admin_role is None:
        raise click.ClickException(
            "Сначала выполните команду init-roles."
        )

    username = click.prompt(
        "Логин администратора"
    ).strip().lower()

    if not 3 <= len(username) <= 80:
        raise click.ClickException(
            "Логин должен содержать "
            "от 3 до 80 символов."
        )

    if not all(
        char.isalnum() or char in "_-."
        for char in username
    ):
        raise click.ClickException(
            "Логин содержит недопустимые символы."
        )

    email = click.prompt(
        "Электронная почта"
    ).strip()

    try:
        email = validate_email(
            email,
            check_deliverability=False
        ).normalized.lower()

    except EmailNotValidError as error:
        raise click.ClickException(str(error))

    full_name = click.prompt(
        "Полное имя"
    ).strip()

    if not 1 <= len(full_name) <= 150:
        raise click.ClickException(
            "Некорректная длина имени."
        )

    existing_user = db.session.scalar(
        select(User).where(
            (User.username == username)
            | (User.email == email)
        )
    )

    if existing_user is not None:
        raise click.ClickException(
            "Пользователь с таким логином "
            "или email уже существует."
        )

    password = click.prompt(
        "Пароль",
        hide_input=True,
        confirmation_prompt=True
    )

    if not 12 <= len(password) <= 128:
        raise click.ClickException(
            "Пароль должен содержать "
            "от 12 до 128 символов."
        )

    user = User(
        username=username,
        email=email,
        full_name=full_name,
        role=admin_role,
        is_active=True
    )

    user.set_password(password)

    db.session.add(user)

    try:
        db.session.commit()

    except IntegrityError:
        db.session.rollback()

        raise click.ClickException(
            "Не удалось создать администратора."
        )

    click.echo(
        "Администратор успешно создан."
    )


def register_commands(app):
    """Регистрация CLI-команд приложения."""

    app.cli.add_command(init_roles)
    app.cli.add_command(create_admin)

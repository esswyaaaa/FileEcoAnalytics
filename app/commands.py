
import os

import click

from email_validator import (
    validate_email,
    EmailNotValidError
)

from flask import current_app
from flask.cli import with_appcontext

from sqlalchemy import select
from sqlalchemy.exc import (
    IntegrityError,
    SQLAlchemyError,
)

from app.extensions import db
from app.models import Role, User


# ==========================================================
# Начальные роли системы
# ==========================================================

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


# ==========================================================
# Инициализация ролей
# ==========================================================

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


# ==========================================================
# Создание администратора
# ==========================================================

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


# ==========================================================
# Форматирование размеров данных
# ==========================================================

def format_cli_bytes(value):
    """Форматирование объёма данных для терминала."""

    if value is None:

        return "—"

    sign = "-" if value < 0 else ""

    size = abs(value)

    units = (
        "Б",
        "КиБ",
        "МиБ",
        "ГиБ",
        "ТиБ",
    )

    unit_index = 0

    while (
        size >= 1024
        and unit_index < len(units) - 1
    ):

        size /= 1024

        unit_index += 1

    if unit_index == 0:

        return f"{sign}{int(size)} Б"

    return (
        f"{sign}{size:.2f} "
        f"{units[unit_index]}"
    )


# ==========================================================
# Проверка администратора
# ==========================================================

def get_cli_administrator(username):
    """Получение действующего администратора."""

    username = username.strip().lower()

    if not username:

        raise click.ClickException(
            "Не указано имя администратора."
        )

    try:

        user = db.session.scalar(
            select(User).where(
                User.username == username
            )
        )

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка получения пользователя CLI."
        )

        raise click.ClickException(
            "Не удалось проверить пользователя."
        ) from error

    if (
        user is None
        or not user.is_active
        or not user.has_role("admin")
    ):

        raise click.ClickException(
            "Действующий администратор не найден."
        )

    return user


def authenticate_cli_administrator(user):
    """Подтверждение полномочий паролем."""

    password = click.prompt(
        "Пароль администратора",
        hide_input=True,
    )

    if not user.check_password(password):

        raise click.ClickException(
            "Не удалось подтвердить полномочия."
        )


# ==========================================================
# Проверка учётной записи Windows
# ==========================================================

def get_windows_account_sid():
    """Получение SID пользователя текущего процесса."""

    if os.name != "nt":

        raise click.ClickException(
            "Периодический режим настроен "
            "для операционной системы Windows."
        )

    try:

        import win32api
        import win32con
        import win32security

        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(),
            win32con.TOKEN_QUERY,
        )

        try:

            sid, _ = win32security.GetTokenInformation(
                token,
                win32security.TokenUser,
            )

            return win32security.ConvertSidToStringSid(
                sid
            )

        finally:

            token.Close()

    except Exception as error:

        current_app.logger.exception(
            "Не удалось определить SID процесса."
        )

        raise click.ClickException(
            "Не удалось проверить учётную "
            "запись Windows."
        ) from error


# ==========================================================
# Авторизация периодического запуска
# ==========================================================

def authorize_scheduled_archiving(user):
    """Проверка разрешения на запуск по расписанию."""

    enabled = os.environ.get(
        "AUTO_ARCHIVE_SCHEDULED_ENABLED",
        "false",
    ).strip().lower()

    if enabled not in {"true", "1"}:

        raise click.ClickException(
            "Периодическое архивирование отключено."
        )

    allowed_username = os.environ.get(
        "AUTO_ARCHIVE_ADMIN_USERNAME",
        "",
    ).strip().lower()

    allowed_sid = os.environ.get(
        "AUTO_ARCHIVE_WINDOWS_SID",
        "",
    ).strip()

    if not allowed_username or not allowed_sid:

        raise click.ClickException(
            "Не настроены параметры доверенной "
            "учётной записи."
        )

    if user.username != allowed_username:

        raise click.ClickException(
            "Этот администратор не назначен "
            "для периодического архивирования."
        )

    actual_sid = get_windows_account_sid()

    if actual_sid != allowed_sid:

        raise click.ClickException(
            "Запуск из данной учётной записи "
            "Windows не разрешён."
        )


# ==========================================================
# Вывод результатов автоматического архивирования
# ==========================================================

def print_automatic_archiving_result(result):
    """Вывод статистики пакетной обработки."""

    status_titles = {
        "running": "Выполняется",
        "completed": "Завершено",
        "completed_with_errors": "Завершено с ошибками",
        "batch_completed": "Пакет обработан",
        "interrupted": "Обработка прервана",
    }

    candidate_titles = {
        "ready": "Готов к архивированию",
        "completed": "Архивирован",
        "skipped": "Пропущен",
        "failed": "Ошибка",
        "reconciliation_required": "Требуется сверка",
    }

    candidate_colors = {
        "ready": "cyan",
        "completed": "green",
        "skipped": "yellow",
        "failed": "red",
        "reconciliation_required": "red",
    }

    click.echo()

    click.echo("=" * 65)

    click.secho(
        "РЕЗУЛЬТАТЫ АВТОМАТИЧЕСКОГО АРХИВИРОВАНИЯ",
        fg="cyan",
        bold=True,
    )

    click.echo("=" * 65)

    mode = (
        "Предварительная проверка"
        if result["dry_run"]
        else "Физическое архивирование"
    )

    click.echo(f"Режим: {mode}")

    click.echo(
        "Состояние: "
        + status_titles.get(
            result["status"],
            result["status"],
        )
    )

    click.echo(
        f"Всего кандидатов: "
        f"{result['total_candidates']}"
    )

    click.echo(
        f"Выбрано в пакет: "
        f"{result['selected_candidates']}"
    )

    click.echo(
        f"Обработано: "
        f"{result['processed_candidates']}"
    )

    click.echo(
        f"Не обработано в текущем пакете: "
        f"{result['remaining_candidates']}"
    )

    click.echo("-" * 65)

    click.secho(
        f"Готово к архивированию: "
        f"{result['ready_candidates']}",
        fg="cyan",
    )

    click.secho(
        f"Архивировано: "
        f"{result['completed_archives']}",
        fg="green",
    )

    click.secho(
        f"Пропущено: "
        f"{result['skipped_candidates']}",
        fg="yellow",
    )

    click.secho(
        f"Ошибок: "
        f"{result['failed_candidates']}",
        fg=(
            "red"
            if result["failed_candidates"]
            else "green"
        ),
    )

    click.secho(
        f"Требуют сверки: "
        f"{result['reconciliation_required']}",
        fg=(
            "red"
            if result["reconciliation_required"]
            else "green"
        ),
    )

    click.echo("-" * 65)

    if result["dry_run"]:

        click.echo(
            "Объём готовых к архивированию файлов: "
            + format_cli_bytes(
                result["ready_size_bytes"]
            )
        )

    else:

        click.echo(
            "Исходный объём: "
            + format_cli_bytes(
                result["original_size_bytes"]
            )
        )

        click.echo(
            "Архивный объём: "
            + format_cli_bytes(
                result["archive_size_bytes"]
            )
        )

        click.echo(
            "Разница логических объёмов: "
            + format_cli_bytes(
                result["size_difference_bytes"]
            )
        )

        original_size = result["original_size_bytes"]

        if original_size > 0:

            compression_percent = (
                result["size_difference_bytes"]
                / original_size
                * 100
            )

            click.echo(
                "Изменение объёма: "
                f"{compression_percent:.2f}%"
            )

    click.echo(
        f"Продолжительность: "
        f"{result['duration_seconds']:.3f} с"
    )

    if result.get("message"):

        click.secho(
            result["message"],
            fg="yellow",
        )

    click.echo("=" * 65)

    if result["results"]:

        click.echo()

        click.secho(
            "Результаты по запросам:",
            bold=True,
        )

        for item in result["results"]:

            status = item["status"]

            request_id = item["request_id"]

            file_name = item.get(
                "file_name",
                "Файл недоступен",
            )

            click.secho(
                f"#{request_id} | "
                f"{file_name} | "
                f"{candidate_titles.get(status, status)}",
                fg=candidate_colors.get(
                    status,
                    "white",
                ),
            )

            if item.get("message"):

                click.echo(
                    f"    {item['message']}"
                )

    click.echo()


# ==========================================================
# Команда автоматического архивирования
# ==========================================================

@click.command("automatic-archive")

@click.option(
    "--username",
    required=True,
    type=str,
    help="Логин администратора приложения.",
)

@click.option(
    "--source-id",
    default=None,
    type=click.IntRange(min=1),
    help="Идентификатор источника данных.",
)

@click.option(
    "--batch-limit",
    default=100,
    show_default=True,
    type=click.IntRange(
        min=1,
        max=1000,
    ),
    help="Максимальное количество запросов.",
)

@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Предварительная проверка без архивирования.",
)

@click.option(
    "--execute",
    is_flag=True,
    default=False,
    help="Выполнить физическое архивирование.",
)

@click.option(
    "--scheduled",
    is_flag=True,
    default=False,
    help="Запуск из доверенной задачи Windows.",
)

@with_appcontext
def automatic_archive(
    username,
    source_id,
    batch_limit,
    dry_run,
    execute,
    scheduled,
):
    """Автоматическое исполнение согласованных архивов."""

    if dry_run and execute:

        raise click.ClickException(
            "Параметры --dry-run и --execute "
            "нельзя использовать одновременно."
        )

    # По умолчанию используется предварительная проверка.

    preview_mode = not execute

    user = get_cli_administrator(username)

    user_id = user.id

    if scheduled:

        authorize_scheduled_archiving(user)

    else:

        authenticate_cli_administrator(user)

    # Отложенный импорт сохраняет доступность
    # существующих CLI-команд при ошибках нового модуля.

    from app.services.lifecycle.automatic_archiving import (
        run_automatic_archiving,
    )

    from app.services.lifecycle.requests import (
        LifecycleRequestError,
    )

    click.echo()

    click.secho(
        "FileEco Analytics",
        fg="green",
        bold=True,
    )

    click.echo(
        "Модуль автоматического архивирования"
    )

    click.echo("-" * 65)

    click.echo(
        f"Администратор: {user.username}"
    )

    click.echo(
        f"Источник данных: "
        f"{source_id if source_id else 'Все источники'}"
    )

    click.echo(
        f"Размер пакета: {batch_limit}"
    )

    click.echo(
        "Способ запуска: "
        + (
            "Периодический"
            if scheduled
            else "Интерактивный"
        )
    )

    if preview_mode:

        click.secho(
            "Предварительная проверка. "
            "Физические операции не выполняются.",
            fg="cyan",
        )

    else:

        click.secho(
            "ВНИМАНИЕ: будет выполнено "
            "физическое архивирование "
            "подтверждённых запросов.",
            fg="yellow",
            bold=True,
        )

        if not scheduled:

            click.confirm(
                "Продолжить архивирование?",
                default=False,
                abort=True,
            )

    try:

        result = run_automatic_archiving(
            user_id=user_id,
            source_id=source_id,
            dry_run=preview_mode,
            batch_limit=batch_limit,
        )

    except LifecycleRequestError as error:

        db.session.rollback()

        raise click.ClickException(
            str(error)
        ) from error

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка базы данных при автоматическом "
            "архивировании."
        )

        raise click.ClickException(
            "Ошибка базы данных. "
            "Проверьте журнал операций."
        ) from error

    except Exception as error:

        db.session.rollback()

        current_app.logger.exception(
            "Непредвиденная ошибка автоматического "
            "архивирования."
        )

        raise click.ClickException(
            "Не удалось завершить обработку. "
            "Проверьте журнал и состояние запросов."
        ) from error

    print_automatic_archiving_result(result)

    if (
        result["status"] in {
            "interrupted",
            "completed_with_errors",
        }
        or result["failed_candidates"] > 0
        or result["reconciliation_required"] > 0
    ):

        raise click.ClickException(
            "Обработка завершена с проблемами. "
            "Требуется проверка администратора."
        )

    click.secho(
        "Обработка успешно завершена.",
        fg="green",
        bold=True,
    )


# ==========================================================
# Регистрация CLI-команд
# ==========================================================

def register_commands(app):
    """Регистрация CLI-команд приложения."""

    app.cli.add_command(init_roles)

    app.cli.add_command(create_admin)

    app.cli.add_command(automatic_archive)

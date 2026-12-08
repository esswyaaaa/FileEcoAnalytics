import csv
import io
import json

from datetime import (
    datetime,
    date,
    time,
    timedelta,
    timezone,
)

from sqlalchemy import (
    select,
    func,
    or_,
)

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import (
    User,
    AuditLog,
)

from app.services.administration.users import (
    require_audit_reader,
)

from app.services.administration.constants import (
    MAX_EXPORT_ROWS,
    ACTION_TITLES,
    STATUS_TITLES,
    ENTITY_TITLES,
)

from app.services.administration.exceptions import (
    AdministrationNotFoundError,
    AdministrationValidationError,
    AdministrationDatabaseError,
)


MOSCOW_TZ = timezone(
    timedelta(hours=3)
)


def action_title(value):

    return ACTION_TITLES.get(
        value,
        value or "—",
    )


def status_title(value):

    return STATUS_TITLES.get(
        value,
        value or "—",
    )


def entity_title(value):

    return ENTITY_TITLES.get(
        value,
        value or "—",
    )


def format_audit_details(value):

    if not value:

        return "Дополнительные сведения отсутствуют."

    try:

        parsed = json.loads(value)

        return json.dumps(
            parsed,
            ensure_ascii=False,
            indent=2,
        )

    except (ValueError, TypeError):

        return str(value)


def parse_filter_date(value):

    if not value:

        return None

    if isinstance(value, datetime):

        return value.date()

    if isinstance(value, date):

        return value

    try:

        return date.fromisoformat(value)

    except (ValueError, TypeError):

        raise AdministrationValidationError(
            "Некорректная дата."
        )


def date_to_utc(value):

    if value == date.min:
        raise AdministrationValidationError(
            "Дата выходит за допустимый диапазон."
        )

    return datetime.combine(
        value,
        time.min,
        tzinfo=MOSCOW_TZ,
    ).astimezone(
        timezone.utc
    ).replace(
        tzinfo=None
    )


def get_audit_logs(
    actor_id,
    search="",
    user_id=None,
    action="",
    status="",
    entity_type="",
    date_from=None,
    date_to=None,
    sort="newest",
):

    require_audit_reader(actor_id)

    statement = select(AuditLog)

    search = (search or "").strip()[:150]

    if search:

        statement = statement.outerjoin(
            User,
            AuditLog.user_id == User.id,
        ).where(
            or_(
                AuditLog.action.contains(
                    search,
                    autoescape=True,
                ),
                AuditLog.details.contains(
                    search,
                    autoescape=True,
                ),
                User.username.contains(
                    search,
                    autoescape=True,
                ),
                AuditLog.entity_type.contains(
                    search,
                    autoescape=True,
                ),
            )
        )

    if user_id:

        statement = statement.where(
            AuditLog.user_id == user_id
        )

    if action:

        statement = statement.where(
            AuditLog.action == action
        )

    if status:

        statement = statement.where(
            AuditLog.status == status
        )

    if entity_type:

        statement = statement.where(
            AuditLog.entity_type == entity_type
        )

    start = parse_filter_date(date_from)

    end = parse_filter_date(date_to)

    if start and end and start > end:

        raise AdministrationValidationError(
            "Начальная дата не может быть "
            "позднее конечной."
        )

    if start:

        statement = statement.where(
            AuditLog.created_at >= date_to_utc(start)
        )

    if end:

        if end == date.max:

            raise AdministrationValidationError(
                "Конечная дата выходит "
                "за допустимый диапазон."
            )

        statement = statement.where(
            AuditLog.created_at < date_to_utc(
                end + timedelta(days=1)
            )
        )

    if sort == "oldest":

        return statement.order_by(
            AuditLog.created_at.asc(),
            AuditLog.id.asc(),
        )

    return statement.order_by(
        AuditLog.created_at.desc(),
        AuditLog.id.desc(),
    )


def get_audit_detail(
    actor_id,
    log_id,
):

    require_audit_reader(actor_id)

    record = db.session.get(
        AuditLog,
        log_id,
    )

    if record is None:

        raise AdministrationNotFoundError(
            "Запись журнала не найдена."
        )

    return record


def get_audit_choices(actor_id):

    require_audit_reader(actor_id)

    actions = db.session.scalars(
        select(AuditLog.action)
        .distinct()
        .order_by(AuditLog.action)
    ).all()

    statuses = db.session.scalars(
        select(AuditLog.status)
        .distinct()
        .order_by(AuditLog.status)
    ).all()

    entities = db.session.scalars(
        select(AuditLog.entity_type)
        .where(
            AuditLog.entity_type.is_not(None)
        )
        .distinct()
        .order_by(AuditLog.entity_type)
    ).all()

    users = db.session.execute(
        select(
            User.id,
            User.username,
        )
        .join(
            AuditLog,
            AuditLog.user_id == User.id,
        )
        .distinct()
        .order_by(User.username)
    ).all()

    return {
        "actions": actions,
        "statuses": statuses,
        "entities": entities,
        "users": users,
    }


def get_audit_overview(actor_id):

    require_audit_reader(actor_id)

    total = db.session.scalar(
        select(func.count(AuditLog.id))
    ) or 0

    successful = db.session.scalar(
        select(func.count(AuditLog.id))
        .where(AuditLog.status == "success")
    ) or 0

    failed = db.session.scalar(
        select(func.count(AuditLog.id))
        .where(
            AuditLog.status.in_(
                (
                    "failed",
                    "failure",
                    "error",
                    "denied",
                )
            )
        )
    ) or 0

    today = datetime.now(
        MOSCOW_TZ
    ).date()

    today_count = db.session.scalar(
        select(func.count(AuditLog.id))
        .where(
            AuditLog.created_at
            >= date_to_utc(today),
            AuditLog.created_at
            < date_to_utc(
                today + timedelta(days=1)
            ),
        )
    ) or 0

    return {
        "total": total,
        "successful": successful,
        "failed": failed,
        "today": today_count,
    }


def safe_csv_cell(value):

    if value is None:

        return ""

    result = str(value)

    stripped = result.lstrip()

    if (
        stripped.startswith(
            ("=", "+", "-", "@")
        )
        or result.startswith(
            ("\t", "\r", "\n")
        )
    ):

        return "'" + result

    return result


def export_audit_csv(
    actor_id,
    **filters,
):

    statement = get_audit_logs(
        actor_id,
        **filters,
    )

    records = db.session.scalars(
        statement.limit(MAX_EXPORT_ROWS + 1)
    ).all()

    if len(records) > MAX_EXPORT_ROWS:

        raise AdministrationValidationError(
            "Слишком много записей для выгрузки. "
            "Уточните параметры фильтрации."
        )

    output = io.StringIO(
        newline=""
    )

    writer = csv.writer(
        output,
        delimiter=";",
    )

    writer.writerow([
        "ID",
        "Дата и время (МСК)",
        "Пользователь",
        "Операция",
        "Код операции",
        "Тип объекта",
        "ID объекта",
        "Статус",
        "Подробности",
    ])

    for record in records:

        timestamp = record.created_at

        if timestamp.tzinfo is None:

            timestamp = timestamp.replace(
                tzinfo=timezone.utc
            )

        timestamp = timestamp.astimezone(
            MOSCOW_TZ
        )

        values = [
            record.id,
            timestamp.strftime(
                "%d.%m.%Y %H:%M:%S"
            ),
            (
                record.user.username
                if record.user
                else (
                    "Не авторизован"
                    if record.action == "auth_login_failed"
                    else "Система"
                )
            ),
            action_title(record.action),
            record.action,
            entity_title(record.entity_type),
            record.entity_id,
            status_title(record.status),
            record.details,
        ]

        writer.writerow([
            safe_csv_cell(value)
            for value in values
        ])

    result = output.getvalue().encode(
        "utf-8-sig"
    )

    try:

        db.session.add(
            AuditLog(
                user_id=actor_id,
                action="audit_export",
                entity_type="audit_log",
                details=json.dumps(
                    {
                        "exported_records": len(records),
                        "format": "csv",
                    },
                    ensure_ascii=False,
                ),
                status="success",
            )
        )

        db.session.commit()

    except SQLAlchemyError as error:

        db.session.rollback()

        raise AdministrationDatabaseError(
            "Не удалось зарегистрировать "
            "операцию экспорта."
        ) from error

    return result
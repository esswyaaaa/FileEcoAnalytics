from datetime import datetime, timedelta, timezone


MOSCOW_TZ = timezone(
    timedelta(hours=3),
    name="MSK",
)


def to_moscow_time(value):
    """
    Преобразование даты и времени
    в московское время (UTC+3).
    """

    if value is None:
        return None

    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    if not isinstance(value, datetime):
        return None

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(MOSCOW_TZ)


def moscow_to_utc(value):
    """
    Преобразование московского времени в UTC
    перед сохранением в базе данных.
    """

    if value is None:
        return None

    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    if not isinstance(value, datetime):
        return None

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=MOSCOW_TZ
        )

    return value.astimezone(timezone.utc)


def format_moscow_datetime(
    value,
    date_format="%d.%m.%Y %H:%M:%S",
):
    """
    Форматирование даты и времени
    для отображения в веб-интерфейсе.
    """

    local_datetime = to_moscow_time(value)

    if local_datetime is None:
        return "—"

    return local_datetime.strftime(date_format)


def register_datetime_filters(app):
    """
    Регистрация фильтров даты и времени
    в шаблонизаторе Jinja2.
    """

    app.add_template_filter(
        format_moscow_datetime,
        "moscow_datetime",
    )
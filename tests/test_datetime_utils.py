from datetime import datetime, timezone

import pytest

from app.utils.datetime_utils import (
    MOSCOW_TZ,
    to_moscow_time,
    moscow_to_utc,
    format_moscow_datetime
)


def test_utc_to_moscow():
    """Преобразование UTC в московское время."""

    value = datetime(
        2026, 12, 3, 19, 13, 46,
        tzinfo=timezone.utc
    )

    result = to_moscow_time(value)

    assert result == datetime(
        2026, 12, 3, 22, 13, 46,
        tzinfo=MOSCOW_TZ
    )

    assert result.hour == 22
    assert result.tzinfo == MOSCOW_TZ


def test_naive_utc_to_moscow():
    """Преобразование даты SQLite без часового пояса."""

    value = datetime(
        2026, 12, 3, 19, 13, 46
    )

    result = to_moscow_time(value)

    assert result.hour == 22
    assert result.tzinfo == MOSCOW_TZ


def test_iso_datetime_to_moscow():
    """Преобразование даты в формате ISO."""

    result = to_moscow_time(
        "2026-12-03T19:13:46+00:00"
    )

    assert result.hour == 22
    assert result.minute == 13


def test_iso_datetime_with_z():
    """Обработка обозначения UTC через Z."""

    result = to_moscow_time(
        "2026-12-03T19:13:46Z"
    )

    assert result.hour == 22


def test_moscow_to_utc():
    """Преобразование пользовательского ввода в UTC."""

    value = datetime(
        2026, 12, 3, 22, 13, 46
    )

    result = moscow_to_utc(value)

    assert result == datetime(
        2026, 12, 3, 19, 13, 46,
        tzinfo=timezone.utc
    )


def test_moscow_aware_to_utc():
    """Преобразование даты с указанным поясом МСК."""

    value = datetime(
        2026, 12, 3, 22, 13, 46,
        tzinfo=MOSCOW_TZ
    )

    result = moscow_to_utc(value)

    assert result.hour == 19
    assert result.tzinfo == timezone.utc


def test_utc_to_moscow_next_day():
    """Переход на следующие календарные сутки."""

    value = datetime(
        2026, 12, 3, 22, 30,
        tzinfo=timezone.utc
    )

    result = to_moscow_time(value)

    assert result.day == 4
    assert result.hour == 1
    assert result.minute == 30


def test_moscow_to_utc_previous_day():
    """Переход на предыдущие календарные сутки."""

    value = datetime(
        2026, 12, 4, 1, 30
    )

    result = moscow_to_utc(value)

    assert result.day == 3
    assert result.hour == 22
    assert result.minute == 30


def test_datetime_round_trip():
    """Обратимость преобразования часовых поясов."""

    original = datetime(
        2026, 12, 3, 19, 13, 46, 123456,
        tzinfo=timezone.utc
    )

    local_value = to_moscow_time(original)

    restored = moscow_to_utc(local_value)

    assert restored == original
    assert restored.microsecond == 123456


def test_format_moscow_datetime():
    """Форматирование даты для веб-интерфейса."""

    value = datetime(
        2026, 12, 3, 19, 13, 46
    )

    result = format_moscow_datetime(value)

    assert result == "03.12.2026 22:13:46"


def test_custom_datetime_format():
    """Форматирование даты без секунд."""

    value = datetime(
        2026, 12, 3, 19, 13, 46
    )

    result = format_moscow_datetime(
        value,
        "%d.%m.%Y %H:%M"
    )

    assert result == "03.12.2026 22:13"


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "invalid-date",
        123
    ]
)
def test_invalid_datetime(value):
    """Безопасная обработка отсутствующих и неверных дат."""

    assert to_moscow_time(value) is None

    assert moscow_to_utc(value) is None

    assert format_moscow_datetime(value) == "—"


def test_registered_template_filter(app):
    """Проверка регистрации фильтра в Flask."""

    assert "moscow_datetime" in app.jinja_env.filters

    template = app.jinja_env.from_string(
        "{{ value|moscow_datetime }}"
    )

    result = template.render(
        value=datetime(
            2026, 12, 3, 19, 13, 46
        )
    )

    assert result == "03.12.2026 22:13:46"
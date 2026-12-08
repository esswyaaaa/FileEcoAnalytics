import pytest

from app.services.dashboard_performance import (
    valid_duration,
    build_operation_series,
)

from app.services.dashboard_extended import (
    format_decimal,
    get_extended_ecology,
    get_lifecycle_statistics,
)

from app.extensions import db

from app.models import User


@pytest.mark.parametrize(
    "value",
    [
        0,
        1,
        0.0001,
        100.5,
    ],
)
def test_valid_duration(value):

    assert valid_duration(value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        -1,
        "1",
        float("nan"),
        float("inf"),
        float("-inf"),
    ],
)
def test_invalid_duration(value):

    assert not valid_duration(value)


def make_row(
    operation="search",
    count=10,
    mean=1.0,
    median=0.9,
):

    return {
        "operation": operation,
        "file_count": count,
        "mean_time_ms": mean,
        "median_time_ms": median,
    }


def test_empty_statistics():

    assert build_operation_series({}) == []


def test_series_sorted_by_count():

    result = build_operation_series({
        "rows": [
            make_row(count=100, mean=5),
            make_row(count=10, mean=1),
        ]
    })

    assert len(result) == 1

    assert result[0]["operation"] == "search"

    assert result[0]["points"][0]["file_count"] == 10

    assert result[0]["points"][1]["file_count"] == 100

    assert result[0]["factor"] == 5


def test_separate_operations():

    result = build_operation_series({
        "rows": [
            make_row(operation="search"),
            make_row(operation="list"),
            make_row(operation="read"),
        ]
    })

    assert len(result) == 3


def test_unknown_operation_ignored():

    result = build_operation_series({
        "rows": [
            make_row(operation="unknown"),
        ]
    })

    assert result == []


@pytest.mark.parametrize(
    "count",
    [0, -1, True, None, "100"],
)
def test_invalid_file_count(count):

    result = build_operation_series({
        "rows": [
            make_row(count=count),
        ]
    })

    assert result == []


def test_invalid_mean_ignored():

    result = build_operation_series({
        "rows": [
            make_row(mean=float("nan")),
        ]
    })

    assert result == []


def test_invalid_median_ignored():

    result = build_operation_series({
        "rows": [
            make_row(median=-1),
        ]
    })

    assert result == []


def test_zero_baseline():

    result = build_operation_series({
        "rows": [
            make_row(count=10, mean=0),
            make_row(count=100, mean=5),
        ]
    })

    assert result[0]["factor"] is None


def test_duplicate_points():

    result = build_operation_series({
        "rows": [
            make_row(count=10),
            make_row(count=10),
        ]
    })

    assert len(result[0]["points"]) == 1


@pytest.mark.parametrize(
    "value, expected",
    [
        ("0", "0"),
        ("3.000000", "3"),
        ("0.187500", "0,1875"),
        ("0.001250", "0,00125"),
        ("0.023437500", "0,0234375"),
        ("1000", "1000"),
        (None, "—"),
        ("NaN", "—"),
        ("Infinity", "—"),
        ("invalid", "—"),
    ],
)
def test_decimal_format(value, expected):

    assert format_decimal(value) == expected


def test_owner_cannot_read_ecology(app, owner_id):

    with app.app_context():

        user = db.session.get(User, owner_id)

        assert get_extended_ecology(user) is None


def test_steward_cannot_read_ecology(app, steward_id):

    with app.app_context():

        user = db.session.get(User, steward_id)

        assert get_extended_ecology(user) is None


def test_admin_empty_ecology(app, admin_id):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_extended_ecology(user)

        assert result["available"] is False


def test_auditor_empty_ecology(app, auditor_id):

    with app.app_context():

        user = db.session.get(User, auditor_id)

        result = get_extended_ecology(user)

        assert result["available"] is False


def test_empty_lifecycle(app, admin_id):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_lifecycle_statistics(user)

        assert result["total_requests"] == 0

        assert result["archived_count"] == 0

        assert result["statuses"] == {}
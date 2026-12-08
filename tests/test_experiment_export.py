
"""Тесты экспорта результатов FileEco Analytics."""

import csv
import io
import json

import pytest

from app.models import AuditLog

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.repository import (
    ExperimentNotFoundError,
    get_experiment
)

from app.services.experiments.service import (
    ExperimentPermissionError,
    register_experiment
)

from app.services.experiments.export import (
    EXPORT_FORMATS,
    EXPORT_SCHEMA_VERSION,
    ExperimentExportError,
    ExperimentExportFile,
    MEASUREMENT_COLUMNS,
    STATISTICS_COLUMNS,
    format_csv_value,
    export_experiment
)


BASE_URL = "/experiments"


# ==================================================
# Вспомогательные функции
# ==================================================

def parse_csv(content):
    """Читает CSV с поддержкой UTF-8 BOM."""

    text = content.decode("utf-8-sig")

    return list(
        csv.reader(
            io.StringIO(text),
            delimiter=";"
        )
    )


def get_export(
    user_id,
    experiment,
    export_format
):

    return export_experiment(
        user_id=user_id,
        experiment_id=experiment["experiment_id"],
        export_format=export_format
    )


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def measurements_export(
    app_context,
    saved_experiment,
    owner_id
):

    return get_export(
        owner_id,
        saved_experiment,
        "measurements"
    )


@pytest.fixture
def statistics_export(
    app_context,
    saved_experiment,
    owner_id
):

    return get_export(
        owner_id,
        saved_experiment,
        "statistics"
    )


@pytest.fixture
def json_export(
    app_context,
    saved_experiment,
    owner_id
):

    return get_export(
        owner_id,
        saved_experiment,
        "json"
    )


@pytest.fixture
def pending_export_experiment(
    app_context,
    experiment_mongo,
    owner_id,
    experiment_parameters
):

    return register_experiment(
        user_id=owner_id,
        parameters=experiment_parameters,
        title="Незавершённое исследование"
    )


@pytest.fixture
def export_client(
    client,
    login_as,
    owner_id,
    experiment_mongo
):

    login_as(owner_id)

    return client


# ==================================================
# Поддерживаемые форматы
# ==================================================

def test_supported_export_formats():

    assert set(EXPORT_FORMATS) == {
        "measurements",
        "statistics",
        "json"
    }


def test_export_schema_version():

    assert EXPORT_SCHEMA_VERSION == "1.0"


# ==================================================
# Форматирование значений CSV
# ==================================================

def test_csv_null_value():

    assert format_csv_value(None) == ""


def test_csv_integer_value():

    assert format_csv_value(42) == "42"


def test_csv_zero_value():

    assert format_csv_value(0) == "0"


def test_csv_decimal_separator():

    assert format_csv_value(1.25) == "1,25"


def test_csv_negative_numeric_value():

    assert format_csv_value(-12) == "-12"


def test_csv_russian_text():

    assert format_csv_value(
        "Исследование"
    ) == "Исследование"


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+1+1",
        "-1+1",
        "@SUM(A1:A2)"
    ]
)
def test_csv_formula_injection_protection(
    value
):

    formatted = format_csv_value(value)

    assert formatted.startswith("'")


# ==================================================
# Экспорт исходных измерений
# ==================================================

def test_measurements_export_type(
    measurements_export
):

    assert isinstance(
        measurements_export,
        ExperimentExportFile
    )


def test_measurements_export_filename(
    measurements_export,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    assert measurements_export.filename == (
        f"fileeco-{experiment_id}-measurements.csv"
    )


def test_measurements_export_format(
    measurements_export
):

    assert measurements_export.export_format == (
        "measurements"
    )


def test_measurements_export_mimetype(
    measurements_export
):

    assert measurements_export.mimetype.startswith(
        "text/csv"
    )


def test_measurements_export_binary_content(
    measurements_export
):

    assert isinstance(
        measurements_export.content,
        bytes
    )

    assert measurements_export.content


def test_measurements_export_size(
    measurements_export
):

    assert measurements_export.size_bytes == len(
        measurements_export.content
    )


def test_measurements_csv_has_utf8_bom(
    measurements_export
):

    assert measurements_export.content.startswith(
        b"\xef\xbb\xbf"
    )


def test_measurements_csv_row_count(
    measurements_export
):

    rows = parse_csv(
        measurements_export.content
    )

    # 42 измерения и одна строка заголовков.
    assert len(rows) == 43


def test_measurements_csv_column_count(
    measurements_export
):

    rows = parse_csv(
        measurements_export.content
    )

    expected_count = len(
        MEASUREMENT_COLUMNS
    )

    assert all(
        len(row) == expected_count
        for row in rows
    )


def test_measurements_csv_headers(
    measurements_export
):

    rows = parse_csv(
        measurements_export.content
    )

    assert all(
        header.strip()
        for header in rows[0]
    )


def test_measurements_csv_sequence(
    measurements_export
):

    rows = parse_csv(
        measurements_export.content
    )

    sequence_numbers = [
        int(row[0])
        for row in rows[1:]
    ]

    assert sequence_numbers == list(
        range(1, 43)
    )


# ==================================================
# Экспорт сводной статистики
# ==================================================

def test_statistics_export_type(
    statistics_export
):

    assert isinstance(
        statistics_export,
        ExperimentExportFile
    )


def test_statistics_export_filename(
    statistics_export,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    assert statistics_export.filename == (
        f"fileeco-{experiment_id}-statistics.csv"
    )


def test_statistics_export_format(
    statistics_export
):

    assert statistics_export.export_format == (
        "statistics"
    )


def test_statistics_export_mimetype(
    statistics_export
):

    assert statistics_export.mimetype.startswith(
        "text/csv"
    )


def test_statistics_csv_has_utf8_bom(
    statistics_export
):

    assert statistics_export.content.startswith(
        b"\xef\xbb\xbf"
    )


def test_statistics_csv_row_count(
    statistics_export
):

    rows = parse_csv(
        statistics_export.content
    )

    # 7 операций × 2 набора + заголовки.
    assert len(rows) == 15


def test_statistics_csv_column_count(
    statistics_export
):

    rows = parse_csv(
        statistics_export.content
    )

    assert all(
        len(row) == len(STATISTICS_COLUMNS)
        for row in rows
    )


def test_statistics_csv_headers(
    statistics_export
):

    rows = parse_csv(
        statistics_export.content
    )

    assert all(
        header.strip()
        for header in rows[0]
    )


# ==================================================
# Экспорт полного отчёта JSON
# ==================================================

def test_json_export_type(
    json_export
):

    assert isinstance(
        json_export,
        ExperimentExportFile
    )


def test_json_export_filename(
    json_export,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    assert json_export.filename == (
        f"fileeco-{experiment_id}-report.json"
    )


def test_json_export_format(
    json_export
):

    assert json_export.export_format == "json"


def test_json_export_mimetype(
    json_export
):

    assert json_export.mimetype.startswith(
        "application/json"
    )


def test_json_export_valid_json(
    json_export
):

    data = json.loads(
        json_export.content.decode("utf-8")
    )

    assert isinstance(data, dict)


def test_json_export_structure(
    json_export
):

    data = json.loads(
        json_export.content
    )

    expected_fields = {
        "application",
        "export_schema_version",
        "exported_at",
        "report_type",
        "experiment",
        "parameters",
        "environment",
        "statistics",
        "measurements",
        "methodology_notes"
    }

    assert expected_fields.issubset(
        data.keys()
    )


def test_json_export_schema_version(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert data["export_schema_version"] == (
        EXPORT_SCHEMA_VERSION
    )


def test_json_export_experiment_identifier(
    json_export,
    saved_experiment
):

    data = json.loads(
        json_export.content
    )

    assert data["experiment"][
        "experiment_id"
    ] == saved_experiment[
        "experiment_id"
    ]


def test_json_export_experiment_status(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert data["experiment"][
        "status"
    ] == "completed"


def test_json_export_parameters(
    json_export
):

    data = json.loads(
        json_export.content
    )

    parameters = data["parameters"]

    assert parameters["file_counts"] == [
        10, 20
    ]

    assert parameters["file_size_bytes"] == 1024

    assert parameters["repetitions"] == 3

    assert parameters["seed"] == 2026

    assert parameters["total_measurements"] == 42


def test_json_export_environment(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert data["environment"][
        "timer"
    ] == "perf_counter_ns"

    assert data["environment"][
        "cache_policy"
    ] == "uncontrolled_os_cache"


def test_json_export_measurements_count(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert len(
        data["measurements"]
    ) == 42


def test_json_export_statistics_count(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert len(
        data["statistics"]["operation_statistics"]
    ) == 14


def test_json_export_measurement_sequence(
    json_export
):

    data = json.loads(
        json_export.content
    )

    sequence_numbers = [
        item["sequence_number"]
        for item in data["measurements"]
    ]

    assert sequence_numbers == list(
        range(1, 43)
    )


def test_json_export_measurement_durations(
    json_export
):

    data = json.loads(
        json_export.content
    )

    for item in data["measurements"]:

        assert item["duration_ns"] >= 0

        assert item["duration_ms"] == pytest.approx(
            item["duration_ns"] / 1_000_000
        )


def test_json_export_statistics_integrity(
    json_export
):

    data = json.loads(
        json_export.content
    )

    expected = sum(
        item["duration_ns"]
        for item in data["measurements"]
    ) / 1_000_000

    actual = data["statistics"]["summary"][
        "total_measured_time_ms"
    ]

    assert actual == pytest.approx(
        expected
    )


def test_json_export_methodology_notes(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert data["methodology_notes"]


def test_json_export_no_mongodb_identifiers(
    json_export
):

    data = json.loads(
        json_export.content
    )

    assert "_id" not in data["experiment"]

    assert all(
        "_id" not in item
        for item in data["measurements"]
    )


def test_json_export_no_nonstandard_numbers(
    json_export
):

    def reject_constant(value):

        raise ValueError(
            f"Недопустимое число: {value}"
        )

    data = json.loads(
        json_export.content,
        parse_constant=reject_constant
    )

    assert data["measurements"]


# ==================================================
# Права доступа к экспорту
# ==================================================

@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_allowed_roles_can_export(
    app_context,
    saved_experiment,
    request,
    role_fixture
):

    user_id = request.getfixturevalue(
        role_fixture
    )

    result = get_export(
        user_id,
        saved_experiment,
        "json"
    )

    assert result.content


@pytest.mark.parametrize(
    "export_format",
    EXPORT_FORMATS
)
def test_foreign_owner_export_denied(
    app_context,
    saved_experiment,
    another_owner_id,
    export_format
):

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        get_export(
            another_owner_id,
            saved_experiment,
            export_format
        )


def test_inactive_user_export_denied(
    app_context,
    saved_experiment,
    inactive_user_id
):

    with pytest.raises(BenchmarkError):

        get_export(
            inactive_user_id,
            saved_experiment,
            "json"
        )


@pytest.mark.parametrize(
    "export_format",
    EXPORT_FORMATS
)
def test_pending_experiment_export_denied(
    app_context,
    pending_export_experiment,
    owner_id,
    export_format
):

    with pytest.raises(BenchmarkError):

        get_export(
            owner_id,
            pending_export_experiment,
            export_format
        )


@pytest.mark.parametrize(
    "export_format",
    [
        "",
        "xml",
        "pdf",
        "../outside"
    ]
)
def test_invalid_export_format(
    app_context,
    saved_experiment,
    owner_id,
    export_format
):

    with pytest.raises(ExperimentExportError):

        get_export(
            owner_id,
            saved_experiment,
            export_format
        )


# ==================================================
# Экспорт не изменяет результаты эксперимента
# ==================================================

@pytest.mark.parametrize(
    "export_format",
    EXPORT_FORMATS
)
def test_export_preserves_experiment(
    app_context,
    saved_experiment,
    owner_id,
    export_format
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    before = get_experiment(
        experiment_id
    )

    get_export(
        owner_id,
        saved_experiment,
        export_format
    )

    after = get_experiment(
        experiment_id
    )

    assert before == after


# ==================================================
# Журналирование экспорта
# ==================================================

@pytest.mark.parametrize(
    "export_format",
    EXPORT_FORMATS
)
def test_export_creates_audit_record(
    app_context,
    saved_experiment,
    owner_id,
    export_format
):

    get_export(
        owner_id,
        saved_experiment,
        export_format
    )

    records = AuditLog.query.filter_by(
        user_id=owner_id,
        entity_type="experiment"
    ).all()

    matching_records = []

    for record in records:

        if "export" not in record.action:
            continue

        if not record.details:
            continue

        details = json.loads(
            record.details
        )

        if details.get(
            "experiment_id"
        ) == saved_experiment[
            "experiment_id"
        ]:

            matching_records.append(
                record
            )

    assert matching_records

    assert any(
        record.status == "success"
        for record in matching_records
    )


# ==================================================
# HTTP-маршруты скачивания
# ==================================================

@pytest.mark.parametrize(
    "export_format",
    EXPORT_FORMATS
)
def test_download_export(
    export_client,
    saved_experiment,
    export_format
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}"
        f"/export/{export_format}"
    )

    assert response.status_code == 200

    assert response.data

    assert "attachment" in (
        response.headers.get(
            "Content-Disposition",
            ""
        )
    )


@pytest.mark.parametrize(
    "export_format,filename_suffix",
    [
        ("measurements", "-measurements.csv"),
        ("statistics", "-statistics.csv"),
        ("json", "-report.json")
    ]
)
def test_download_filename(
    export_client,
    saved_experiment,
    export_format,
    filename_suffix
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}"
        f"/export/{export_format}"
    )

    assert response.status_code == 200

    disposition = response.headers[
        "Content-Disposition"
    ]

    assert filename_suffix in disposition

    assert experiment_id in disposition


def test_download_csv_content(
    export_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}"
        "/export/measurements"
    )

    assert response.status_code == 200

    assert response.mimetype == "text/csv"

    rows = parse_csv(response.data)

    assert len(rows) == 43


def test_download_json_content(
    export_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code == 200

    assert response.mimetype == "application/json"

    data = json.loads(
        response.data
    )

    assert len(
        data["measurements"]
    ) == 42


def test_download_cache_disabled(
    export_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert "no-store" in (
        response.headers.get(
            "Cache-Control",
            ""
        )
    )


def test_download_invalid_format(
    export_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}/export/xml"
    )

    assert response.status_code == 404


def test_download_pending_experiment(
    export_client,
    pending_export_experiment
):

    experiment_id = pending_export_experiment[
        "experiment_id"
    ]

    response = export_client.get(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code == 302


def test_download_requires_login(
    client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = client.get(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code == 302

    assert "login" in response.headers[
        "Location"
    ]


def test_foreign_owner_download_denied(
    client,
    login_as,
    another_owner_id,
    saved_experiment
):

    login_as(another_owner_id)

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = client.get(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code in (403, 404)


def test_auditor_can_download(
    client,
    login_as,
    auditor_id,
    saved_experiment
):

    login_as(auditor_id)

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = client.get(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code == 200


def test_export_head_method_rejected(
    export_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.head(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code == 405


def test_export_post_method_rejected(
    export_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = export_client.post(
        f"{BASE_URL}/{experiment_id}/export/json"
    )

    assert response.status_code == 405

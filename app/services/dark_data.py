
from datetime import datetime, timedelta, timezone

from app.services.analytics import (
    AnalyticsError,
    get_analysis_source,
    get_analysis_files,
    normalize_datetime,
    serialize_analysis_file
)


DEFAULT_INACTIVITY_DAYS = 90

MIN_INACTIVITY_DAYS = 1

MAX_INACTIVITY_DAYS = 3650


def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def validate_inactivity_days(days):
    """Проверка периода неактивности."""

    if isinstance(days, bool):

        raise AnalyticsError(
            "Период неактивности должен "
            "быть целым числом."
        )

    if isinstance(days, str):

        days = days.strip()

        if not days.isascii() or not days.isdecimal():

            raise AnalyticsError(
                "Период неактивности должен "
                "быть целым числом."
            )

        try:

            days = int(days)

        except ValueError as error:

            raise AnalyticsError(
                "Указан недопустимый период "
                "неактивности."
            ) from error

    if not isinstance(days, int):

        raise AnalyticsError(
            "Период неактивности должен "
            "быть целым числом."
        )

    if not (
        MIN_INACTIVITY_DAYS
        <= days
        <= MAX_INACTIVITY_DAYS
    ):

        raise AnalyticsError(
            f"Период неактивности должен "
            f"составлять от {MIN_INACTIVITY_DAYS} "
            f"до {MAX_INACTIVITY_DAYS} дней."
        )

    return days


def calculate_inactivity_days(
    accessed_at,
    reference_time=None
):
    """Расчёт количества полных дней неактивности."""

    if accessed_at is None:

        return None

    reference_time = normalize_datetime(
        reference_time
    ) or utc_now()

    accessed_at = normalize_datetime(
        accessed_at
    )

    if accessed_at > reference_time:

        return None

    difference = reference_time - accessed_at

    return difference.days


def classify_file_activity(
    file_object,
    inactivity_days=DEFAULT_INACTIVITY_DAYS,
    reference_time=None
):
    """Определение актуальности отдельного файла."""

    inactivity_days = validate_inactivity_days(
        inactivity_days
    )

    reference_time = normalize_datetime(
        reference_time
    ) or utc_now()

    accessed_at = normalize_datetime(
        file_object.accessed_at
    )

    cutoff_date = (
        reference_time
        - timedelta(days=inactivity_days)
    )

    file_data = serialize_analysis_file(
        file_object
    )

    file_data["inactivity_days"] = None

    file_data["is_dark_data"] = False

    file_data["recommendation"] = "none"

    if accessed_at is None:

        file_data["activity_status"] = "unknown"

        file_data["activity_status_title"] = (
            "Дата обращения неизвестна"
        )

        return file_data

    if accessed_at > reference_time:

        file_data["activity_status"] = "invalid"

        file_data["activity_status_title"] = (
            "Некорректная дата обращения"
        )

        return file_data

    file_data["inactivity_days"] = (
        calculate_inactivity_days(
            accessed_at=accessed_at,
            reference_time=reference_time
        )
    )

    if accessed_at <= cutoff_date:

        file_data["is_dark_data"] = True

        file_data["activity_status"] = "dark"

        file_data["activity_status_title"] = (
            "Тёмные данные"
        )

        file_data["recommendation"] = "archive"

    else:

        file_data["activity_status"] = "active"

        file_data["activity_status_title"] = (
            "Порог неактивности не достигнут"
        )

    return file_data


def calculate_percentage(value, total):
    """Безопасный расчёт процентного показателя."""

    if total <= 0:

        return 0.0

    return round(
        value / total * 100,
        2
    )


def calculate_dark_data_statistics(
    classified_files
):
    """Расчёт статистики актуальности данных."""

    dark_files = []

    active_files = []

    unknown_files = []

    invalid_files = []

    inactivity_values = []

    for file_data in classified_files:

        status = file_data["activity_status"]

        if status == "dark":

            dark_files.append(file_data)

        elif status == "active":

            active_files.append(file_data)

        elif status == "unknown":

            unknown_files.append(file_data)

        elif status == "invalid":

            invalid_files.append(file_data)

        inactivity_days = file_data[
            "inactivity_days"
        ]

        if inactivity_days is not None:

            inactivity_values.append(
                inactivity_days
            )

    total_files_count = len(
        classified_files
    )

    total_size_bytes = sum(
        file_data["size_bytes"]

        for file_data in classified_files
    )

    dark_size_bytes = sum(
        file_data["size_bytes"]

        for file_data in dark_files
    )

    active_size_bytes = sum(
        file_data["size_bytes"]

        for file_data in active_files
    )

    unknown_size_bytes = sum(
        file_data["size_bytes"]

        for file_data in unknown_files
    )

    invalid_size_bytes = sum(
        file_data["size_bytes"]

        for file_data in invalid_files
    )

    valid_files_count = (
        len(dark_files)
        + len(active_files)
    )

    valid_size_bytes = (
        dark_size_bytes
        + active_size_bytes
    )

    average_inactivity_days = (
        round(
            sum(inactivity_values)
            / len(inactivity_values),
            2
        )

        if inactivity_values
        else None
    )

    maximum_inactivity_days = (
        max(inactivity_values)

        if inactivity_values
        else None
    )

    minimum_inactivity_days = (
        min(inactivity_values)

        if inactivity_values
        else None
    )

    return {
        "total_files_count": (
            total_files_count
        ),

        "total_size_bytes": (
            total_size_bytes
        ),

        "dark_files_count": (
            len(dark_files)
        ),

        "dark_size_bytes": (
            dark_size_bytes
        ),

        "active_files_count": (
            len(active_files)
        ),

        "active_size_bytes": (
            active_size_bytes
        ),

        "unknown_files_count": (
            len(unknown_files)
        ),

        "unknown_size_bytes": (
            unknown_size_bytes
        ),

        "invalid_files_count": (
            len(invalid_files)
        ),

        "invalid_size_bytes": (
            invalid_size_bytes
        ),

        "valid_files_count": (
            valid_files_count
        ),

        "valid_size_bytes": (
            valid_size_bytes
        ),

        "dark_files_percent": (
            calculate_percentage(
                len(dark_files),
                total_files_count
            )
        ),

        "dark_size_percent": (
            calculate_percentage(
                dark_size_bytes,
                total_size_bytes
            )
        ),

        "active_files_percent": (
            calculate_percentage(
                len(active_files),
                total_files_count
            )
        ),

        "active_size_percent": (
            calculate_percentage(
                active_size_bytes,
                total_size_bytes
            )
        ),

        "unknown_files_percent": (
            calculate_percentage(
                len(unknown_files),
                total_files_count
            )
        ),

        "invalid_files_percent": (
            calculate_percentage(
                len(invalid_files),
                total_files_count
            )
        ),

        "valid_access_dates_percent": (
            calculate_percentage(
                valid_files_count,
                total_files_count
            )
        ),

        "dark_files_among_valid_percent": (
            calculate_percentage(
                len(dark_files),
                valid_files_count
            )

            if valid_files_count > 0
            else None
        ),

        "dark_size_among_valid_percent": (
            calculate_percentage(
                dark_size_bytes,
                valid_size_bytes
            )

            if valid_size_bytes > 0
            else None
        ),

        "average_inactivity_days": (
            average_inactivity_days
        ),

        "maximum_inactivity_days": (
            maximum_inactivity_days
        ),

        "minimum_inactivity_days": (
            minimum_inactivity_days
        ),
    }


def calculate_inactivity_distribution(
    classified_files
):
    """Распределение файлов по сроку неактивности."""

    intervals = [
        {
            "label": "0–29 дней",
            "minimum": 0,
            "maximum": 29,
            "files_count": 0,
            "size_bytes": 0,
        },
        {
            "label": "30–89 дней",
            "minimum": 30,
            "maximum": 89,
            "files_count": 0,
            "size_bytes": 0,
        },
        {
            "label": "90–179 дней",
            "minimum": 90,
            "maximum": 179,
            "files_count": 0,
            "size_bytes": 0,
        },
        {
            "label": "180–364 дня",
            "minimum": 180,
            "maximum": 364,
            "files_count": 0,
            "size_bytes": 0,
        },
        {
            "label": "365 дней и более",
            "minimum": 365,
            "maximum": None,
            "files_count": 0,
            "size_bytes": 0,
        },
    ]

    for file_data in classified_files:

        inactivity_days = file_data[
            "inactivity_days"
        ]

        if inactivity_days is None:

            continue

        for interval in intervals:

            minimum = interval["minimum"]

            maximum = interval["maximum"]

            if inactivity_days < minimum:

                continue

            if (
                maximum is not None
                and inactivity_days > maximum
            ):

                continue

            interval["files_count"] += 1

            interval["size_bytes"] += (
                file_data["size_bytes"]
            )

            break

    return intervals


def analyze_dark_data(
    source_id,
    inactivity_days=DEFAULT_INACTIVITY_DAYS,
    files=None,
    reference_time=None
):
    """Комплексный анализ тёмных данных."""

    inactivity_days = validate_inactivity_days(
        inactivity_days
    )

    source = get_analysis_source(
        source_id
    )

    reference_time = normalize_datetime(
        reference_time
    ) or utc_now()

    cutoff_date = (
        reference_time
        - timedelta(days=inactivity_days)
    )

    if files is None:

        files = get_analysis_files(
            source_id
        )

    classified_files = []

    for file_object in files:

        if file_object.source_id != source_id:

            continue

        if not file_object.is_file:

            continue

        if not file_object.is_automatic:

            continue

        if not file_object.is_present:

            continue

        file_data = classify_file_activity(
            file_object=file_object,

            inactivity_days=inactivity_days,

            reference_time=reference_time
        )

        classified_files.append(
            file_data
        )

    dark_files = [
        file_data

        for file_data in classified_files

        if file_data["is_dark_data"]
    ]

    dark_files.sort(
        key=lambda file_data: (
            -file_data["size_bytes"],

            -file_data["inactivity_days"],

            file_data["relative_path"].casefold(),

            file_data["id"]
        )
    )

    unknown_files = [
        file_data

        for file_data in classified_files

        if file_data["activity_status"]
        == "unknown"
    ]

    invalid_files = [
        file_data

        for file_data in classified_files

        if file_data["activity_status"]
        == "invalid"
    ]

    statistics = calculate_dark_data_statistics(
        classified_files
    )

    distribution = (
        calculate_inactivity_distribution(
            classified_files
        )
    )

    last_scan_at = normalize_datetime(
        source.last_scan_at
    )

    return {
        "source_id": source_id,

        "analyzed_at": (
            reference_time.isoformat()
        ),

        "last_scan_at": (
            last_scan_at.isoformat()

            if last_scan_at is not None
            else None
        ),

        "inactivity_days": (
            inactivity_days
        ),

        "cutoff_date": (
            cutoff_date.isoformat()
        ),

        "statistics": statistics,

        "distribution": distribution,

        "dark_files": dark_files,

        "unknown_files": unknown_files,

        "invalid_files": invalid_files,

        "classified_files": classified_files,
    }

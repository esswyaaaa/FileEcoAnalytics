from math import isfinite

from flask import current_app

from app.services.experiments.constants import ExperimentStatus

from app.services.experiments.service import (
    can_view_experiments,
    get_accessible_experiment,
    get_accessible_experiment_history,
)

from app.services.experiments.workspace import BenchmarkError


OPERATION_NAMES = {
    "create": "Создание",
    "read": "Чтение",
    "write": "Запись",
    "search": "Поиск",
    "metadata": "Получение метаданных",
    "list": "Перечисление объектов",
    "delete": "Удаление",
}


def get_latest_completed_experiment(user):

    if not can_view_experiments(user):
        return None

    history = get_accessible_experiment_history(
        user_id=user.id,
        status=ExperimentStatus.COMPLETED.value,
        page=1,
        per_page=1,
    )

    items = history.get("items") or []

    if not items:
        return None

    return get_accessible_experiment(
        user_id=user.id,
        experiment_id=items[0]["experiment_id"],
    )


def valid_duration(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and value >= 0
    )


def find_statistics_rows(value):
    """Извлечение групп статистики из сохранённого отчёта."""

    if isinstance(value, dict):

        if {
            "operation",
            "file_count",
            "mean_time_ms",
            "median_time_ms",
        }.issubset(value):

            yield value

        else:

            for child in value.values():
                yield from find_statistics_rows(child)

    elif isinstance(value, list):

        for child in value:
            yield from find_statistics_rows(child)


def build_operation_series(statistics):

    groups = {
        operation: {}
        for operation in OPERATION_NAMES
    }

    for row in find_statistics_rows(statistics):

        operation = row["operation"]

        count = row["file_count"]

        mean = row["mean_time_ms"]

        median = row["median_time_ms"]

        if operation not in groups:
            continue

        if type(count) is not int or count <= 0:
            continue

        if not valid_duration(mean):
            continue

        if not valid_duration(median):
            continue

        groups[operation][count] = {
            "file_count": count,
            "mean": mean,
            "median": median,
        }

    result = []

    for operation, title in OPERATION_NAMES.items():

        points = sorted(
            groups[operation].values(),
            key=lambda item: item["file_count"],
        )

        if not points:
            continue

        first = points[0]["mean"]

        last = points[-1]["mean"]

        factor = (
            last / first
            if first > 0 and len(points) > 1
            else None
        )

        result.append({
            "operation": operation,
            "title": title,
            "points": points,
            "factor": factor,
        })

    return result


def get_performance_statistics(user):

    if not can_view_experiments(user):
        return None

    try:

        experiment = get_latest_completed_experiment(user)

    except BenchmarkError:

        current_app.logger.exception(
            "Не удалось получить результаты эксперимента."
        )

        return {
            "available": False,
            "storage_error": True,
        }

    if experiment is None:

        return {
            "available": False,
            "storage_error": False,
        }

    statistics = experiment.get("statistics") or {}

    series = build_operation_series(statistics)

    summary = statistics.get("summary") or {}

    return {
        "available": bool(series),
        "storage_error": False,
        "experiment_id": experiment["experiment_id"],
        "title": experiment.get("title"),
        "series": series,
        "summary": summary,
        "default_operation": (
            "list"
            if any(
                item["operation"] == "list"
                for item in series
            )
            else series[0]["operation"] if series else None
        ),
    }
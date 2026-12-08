
"""
FileEco Analytics.

Экспорт результатов исследования
производительности файловой системы.

Поддерживаемые форматы:
- CSV с исходными измерениями;
- CSV со сводной статистикой;
- JSON с полным отчётом.
"""

import csv
import json
import math

from dataclasses import dataclass
from datetime import datetime, timezone
from io import StringIO
from decimal import Decimal
from enum import Enum

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.service import (
    get_experiment_export_data,
    register_experiment_export
)


# ==================================================
# Константы
# ==================================================

EXPORT_SCHEMA_VERSION = "1.0"

EXPORT_FORMATS = (
    "measurements",
    "statistics",
    "json"
)

CSV_MIMETYPE = "text/csv"

JSON_MIMETYPE = "application/json"


# ==================================================
# Исключения
# ==================================================

class ExperimentExportError(BenchmarkError):
    """Ошибка экспорта результатов эксперимента."""


# ==================================================
# Модель экспортируемого файла
# ==================================================

@dataclass(frozen=True)
class ExperimentExportFile:

    filename: str

    mimetype: str

    content: bytes

    export_format: str

    @property
    def size_bytes(self):

        return len(self.content)


# ==================================================
# Структура исходных измерений
# ==================================================

MEASUREMENT_COLUMNS = (

    (
        "sequence_number",
        "Номер измерения"
    ),

    (
        "operation",
        "Код операции"
    ),

    (
        "operation_title",
        "Файловая операция"
    ),

    (
        "file_count",
        "Количество файлов"
    ),

    (
        "repetition",
        "Номер повторения"
    ),

    (
        "target_file_number",
        "Номер целевого файла"
    ),

    (
        "duration_ns",
        "Длительность, нс"
    ),

    (
        "duration_ms",
        "Длительность, мс"
    ),

    (
        "operations_count",
        "Количество операций"
    ),

    (
        "processed_bytes",
        "Обработано байт"
    ),

    (
        "examined_objects",
        "Просмотрено объектов"
    ),

    (
        "operations_per_second",
        "Операций в секунду"
    ),

    (
        "throughput_mib_per_second",
        "Скорость, МиБ/с"
    )

)


# ==================================================
# Структура сводной статистики
# ==================================================

STATISTICS_COLUMNS = (

    (
        "operation",
        "Код операции"
    ),

    (
        "operation_title",
        "Файловая операция"
    ),

    (
        "file_count",
        "Количество файлов"
    ),

    (
        "sample_count",
        "Количество измерений"
    ),

    (
        "operations_count",
        "Количество операций"
    ),

    (
        "total_time_ms",
        "Общее время, мс"
    ),

    (
        "mean_time_ms",
        "Среднее время, мс"
    ),

    (
        "median_time_ms",
        "Медианное время, мс"
    ),

    (
        "min_time_ms",
        "Минимальное время, мс"
    ),

    (
        "max_time_ms",
        "Максимальное время, мс"
    ),

    (
        "std_dev_ms",
        "Стандартное отклонение, мс"
    ),

    (
        "coefficient_of_variation_percent",
        "Коэффициент вариации, %"
    ),

    (
        "operations_per_second",
        "Операций в секунду"
    ),

    (
        "throughput_mib_per_second",
        "Скорость, МиБ/с"
    ),

    (
        "processed_bytes",
        "Обработано байт"
    ),

    (
        "mean_examined_objects",
        "Среднее число просмотренных объектов"
    ),

    (
        "baseline_file_count",
        "Количество файлов в базовом наборе"
    ),

    (
        "baseline_mean_time_ms",
        "Базовое среднее время, мс"
    ),

    (
        "time_difference_ms",
        "Разница среднего времени, мс"
    ),

    (
        "time_change_percent",
        "Изменение среднего времени, %"
    ),

    (
        "slowdown_factor",
        "Коэффициент замедления"
    ),

    (
        "file_count_factor",
        "Коэффициент роста количества файлов"
    )

)


# ==================================================
# Подготовка значений
# ==================================================

def utc_now():
    """Возвращает текущее время UTC."""

    return datetime.now(timezone.utc)


def format_datetime(value):
    """Преобразует дату в ISO 8601."""

    if value.tzinfo is None:

        value = value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    ).isoformat()


def format_csv_value(value):
    """
    Подготавливает значение для CSV.

    Отсутствующие значения остаются пустыми.
    Числа сохраняются без принудительного округления.
    Строковые значения защищаются от CSV-инъекций.
    """

    if value is None:

        return ""


    if isinstance(value, Enum):

        return format_csv_value(
            value.value
        )


    if isinstance(value, bool):

        return "Да" if value else "Нет"


    if isinstance(value, int):

        return str(value)


    if isinstance(value, float):

        if not math.isfinite(value):

            raise ExperimentExportError(
                "Обнаружено некорректное "
                "числовое значение."
            )

        return str(value).replace(
            ".",
            ","
        )


    if isinstance(value, Decimal):

        if not value.is_finite():

            raise ExperimentExportError(
                "Обнаружено некорректное "
                "десятичное значение."
            )

        return format(
            value,
            "f"
        ).replace(".", ",")


    if isinstance(value, datetime):

        return format_datetime(value)


    if isinstance(value, str):

        # Защита от выполнения формул
        # при открытии CSV в Excel.

        stripped = value.lstrip()

        if (
            stripped.startswith(
                ("=", "+", "-", "@")
            )

            or value.startswith(
                ("\t", "\r", "\n")
            )
        ):

            return "'" + value

        return value


    raise ExperimentExportError(
        "Неподдерживаемый тип данных "
        "при формировании CSV."
    )


# ==================================================
# Подготовка JSON
# ==================================================

def normalize_json_value(value):
    """
    Преобразует значения в JSON-совместимый вид.

    Даты сохраняются в UTC.
    Внутренние идентификаторы MongoDB исключаются.
    """

    if value is None:

        return None


    if isinstance(value, Enum):

        return normalize_json_value(
            value.value
        )


    if isinstance(value, datetime):

        return format_datetime(value)


    if isinstance(value, (str, bool, int)):

        return value


    if isinstance(value, float):

        if not math.isfinite(value):

            raise ExperimentExportError(
                "Некорректное числовое значение "
                "в JSON-отчёте."
            )

        return value


    if isinstance(value, Decimal):

        if not value.is_finite():

            raise ExperimentExportError(
                "Некорректное десятичное значение "
                "в JSON-отчёте."
            )

        return str(value)


    if isinstance(value, dict):

        return {

            str(key): normalize_json_value(item)

            for key, item in value.items()

            if key != "_id"

        }


    if isinstance(value, (list, tuple)):

        return [

            normalize_json_value(item)

            for item in value

        ]


    raise ExperimentExportError(
        "Неподдерживаемый тип данных "
        "при формировании JSON."
    )


# ==================================================
# Формирование CSV
# ==================================================

def build_csv_content(columns, rows):
    """
    Формирует CSV-файл.

    Используется UTF-8 BOM для корректного
    отображения русского текста в Excel.
    """

    output = StringIO(newline="")

    writer = csv.writer(

        output,

        delimiter=";",

        quoting=csv.QUOTE_MINIMAL,

        lineterminator="\r\n"

    )


    # Заголовки столбцов.

    writer.writerow([

        title

        for _, title in columns

    ])


    # Строки результатов.

    for row in rows:

        if not isinstance(row, dict):

            raise ExperimentExportError(
                "Некорректная структура "
                "экспортируемых данных."
            )

        writer.writerow([

            format_csv_value(
                row.get(key)
            )

            for key, _ in columns

        ])


    return output.getvalue().encode(
        "utf-8-sig"
    )


# ==================================================
# Проверка данных
# ==================================================

def validate_export_data(data):
    """Проверяет структуру данных эксперимента."""

    if not isinstance(data, dict):

        raise ExperimentExportError(
            "Некорректные данные эксперимента."
        )


    experiment = data.get(
        "experiment"
    )

    measurements = data.get(
        "measurements"
    )


    if not isinstance(experiment, dict):

        raise ExperimentExportError(
            "Эксперимент не найден."
        )


    if experiment.get("status") != "completed":

        raise ExperimentExportError(
            "Экспорт доступен только "
            "для завершённых экспериментов."
        )


    if not experiment.get(
        "measurements_saved"
    ):

        raise ExperimentExportError(
            "Измерения эксперимента "
            "не были сохранены."
        )


    if not isinstance(
        measurements,
        (list, tuple)
    ):

        raise ExperimentExportError(
            "Исходные измерения недоступны."
        )


    if not measurements:

        raise ExperimentExportError(
            "Эксперимент не содержит измерений."
        )


    if len(measurements) != experiment.get(
        "measurements_count"
    ):

        raise ExperimentExportError(
            "Количество сохранённых измерений "
            "не соответствует результатам эксперимента."
        )


    statistics = experiment.get(
        "statistics"
    )


    if not isinstance(statistics, dict):

        raise ExperimentExportError(
            "Статистические результаты недоступны."
        )


    operation_statistics = statistics.get(
        "operation_statistics"
    )


    if not isinstance(
        operation_statistics,
        (list, tuple)
    ) or not operation_statistics:

        raise ExperimentExportError(
            "Сводная статистика отсутствует."
        )


    comparisons = statistics.get(
        "comparisons"
    )


    if not isinstance(
        comparisons,
        (list, tuple)
    ):

        raise ExperimentExportError(
            "Сравнительные результаты недоступны."
        )


    return experiment, measurements


# ==================================================
# Экспорт исходных измерений
# ==================================================

def build_measurements_export(
    experiment,
    measurements
):
    """Формирует CSV с исходными измерениями."""

    ordered_measurements = sorted(

        measurements,

        key=lambda item: item[
            "sequence_number"
        ]

    )


    content = build_csv_content(

        MEASUREMENT_COLUMNS,

        ordered_measurements

    )


    experiment_id = experiment[
        "experiment_id"
    ]


    return ExperimentExportFile(

        filename=(
            f"fileeco-{experiment_id}"
            "-measurements.csv"
        ),

        mimetype=CSV_MIMETYPE,

        content=content,

        export_format="measurements"

    )


# ==================================================
# Объединение статистики и сравнений
# ==================================================

def build_statistics_rows(statistics):
    """
    Объединяет статистические показатели
    и результаты сравнения с базовым набором.
    """

    operation_statistics = statistics[
        "operation_statistics"
    ]

    comparisons = statistics[
        "comparisons"
    ]


    comparison_index = {

        (
            item["operation"],
            item["file_count"]
        ): item

        for item in comparisons

    }


    baseline_file_count = statistics.get(
        "baseline_file_count"
    )


    rows = []


    for item in operation_statistics:

        row = dict(item)


        key = (

            item["operation"],

            item["file_count"]

        )


        comparison = comparison_index.get(
            key
        )


        if comparison is not None:

            for field in (

                "baseline_file_count",

                "baseline_mean_time_ms",

                "time_difference_ms",

                "time_change_percent",

                "slowdown_factor",

                "file_count_factor"

            ):

                row[field] = comparison.get(
                    field
                )


        elif item["file_count"] == baseline_file_count:

            mean_time = item[
                "mean_time_ms"
            ]


            row.update({

                "baseline_file_count":
                    baseline_file_count,

                "baseline_mean_time_ms":
                    mean_time,

                "time_difference_ms":
                    0.0,

                "time_change_percent":
                    0.0 if mean_time > 0 else None,

                "slowdown_factor":
                    1.0 if mean_time > 0 else None,

                "file_count_factor":
                    1.0

            })


        rows.append(row)


    return sorted(

        rows,

        key=lambda item: (

            item["operation"],

            item["file_count"]

        )

    )


# ==================================================
# Экспорт сводной статистики
# ==================================================

def build_statistics_export(experiment):
    """Формирует CSV со сводной статистикой."""

    statistics = experiment[
        "statistics"
    ]


    rows = build_statistics_rows(
        statistics
    )


    content = build_csv_content(

        STATISTICS_COLUMNS,

        rows

    )


    experiment_id = experiment[
        "experiment_id"
    ]


    return ExperimentExportFile(

        filename=(
            f"fileeco-{experiment_id}"
            "-statistics.csv"
        ),

        mimetype=CSV_MIMETYPE,

        content=content,

        export_format="statistics"

    )


# ==================================================
# Экспорт полного отчёта
# ==================================================

def build_json_export(
    experiment,
    measurements
):
    """
    Формирует полный структурированный
    JSON-отчёт об эксперименте.
    """

    report = {

        "application": "FileEco Analytics",

        "export_schema_version":
            EXPORT_SCHEMA_VERSION,

        "exported_at":
            utc_now(),

        "report_type":
            "filesystem_performance_experiment",

        "experiment": {

            "experiment_id":
                experiment["experiment_id"],

            "title":
                experiment.get("title"),

            "status":
                experiment.get("status"),

            "methodology_version":
                experiment.get(
                    "methodology_version"
                ),

            "created_at":
                experiment.get("created_at"),

            "started_at":
                experiment.get("started_at"),

            "finished_at":
                experiment.get("finished_at"),

            "duration_ns":
                experiment.get("duration_ns"),

            "duration_seconds":
                experiment.get(
                    "duration_seconds"
                ),

            "measurements_count":
                experiment.get(
                    "measurements_count"
                )

        },

        "parameters":
            experiment["parameters"],

        "environment":
            experiment.get("environment"),

        "statistics":
            experiment["statistics"],

        "measurements": [

            {

                key: item[key]

                for key, _ in MEASUREMENT_COLUMNS

                if key in item

            }

            for item in sorted(

                measurements,

                key=lambda row: row[
                    "sequence_number"
                ]

            )

        ],

        "methodology_notes": [

            (
                "Каждое измерение характеризует "
                "выполнение отдельной файловой операции."
            ),

            (
                "Количество файлов соответствует "
                "размеру экспериментального набора."
            ),

            (
                "Расчётное количество операций в секунду "
                "не является результатом измерения "
                "непрерывной нагрузки."
            ),

            (
                "Наблюдаемые различия средних значений "
                "не подтверждают статистическую "
                "значимость без дополнительных исследований."
            ),

            (
                "Отсутствующие или неприменимые "
                "показатели представлены значением null."
            )

        ]

    }


    normalized_report = normalize_json_value(
        report
    )


    content = json.dumps(

        normalized_report,

        ensure_ascii=False,

        indent=4,

        allow_nan=False

    ).encode("utf-8")


    experiment_id = experiment[
        "experiment_id"
    ]


    return ExperimentExportFile(

        filename=(
            f"fileeco-{experiment_id}"
            "-report.json"
        ),

        mimetype=JSON_MIMETYPE,

        content=content,

        export_format="json"

    )


# ==================================================
# Основная функция экспорта
# ==================================================

def export_experiment(
    user_id,
    experiment_id,
    export_format
):
    """
    Формирует файл результатов эксперимента.

    Проверяет права доступа через сервисный слой.
    Проверяет целостность сохранённых измерений.
    Регистрирует операцию экспорта в журнале аудита.
    """

    if export_format not in EXPORT_FORMATS:

        raise ExperimentExportError(
            "Неподдерживаемый формат экспорта."
        )


    # Получение данных с проверкой прав пользователя.

    data = get_experiment_export_data(

        user_id=user_id,

        experiment_id=experiment_id

    )


    experiment, measurements = (
        validate_export_data(data)
    )


    # Формирование экспортируемого файла.

    try:

        if export_format == "measurements":

            result = build_measurements_export(

                experiment,

                measurements

            )


        elif export_format == "statistics":

            result = build_statistics_export(
                experiment
            )


        else:

            result = build_json_export(

                experiment,

                measurements

            )


    except (
        KeyError,
        TypeError,
        ValueError,
        OverflowError
    ) as error:

        raise ExperimentExportError(
            "Не удалось сформировать "
            "файл результатов эксперимента."
        ) from error


    # Регистрация экспорта.
    # Существующий сервис аудита принимает
    # форматы csv и json.

    audit_format = (

        "json"

        if export_format == "json"

        else "csv"

    )


    register_experiment_export(

        user_id=user_id,

        experiment_id=experiment_id,

        export_format=audit_format

    )


    return result

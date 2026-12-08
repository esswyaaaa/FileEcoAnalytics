from decimal import Decimal, InvalidOperation, ROUND_CEILING
from collections.abc import Mapping


BYTES_PER_GIB = Decimal(1024 ** 3)

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")

MAX_BYTES = 2 ** 63 - 1
MAX_RATE = Decimal("1000000000")
MAX_MONTHS = 1200


class EcologyCalculationError(ValueError):
    """Ошибка расчёта экологических показателей."""


def validate_decimal(
    value,
    name,
    minimum=ZERO,
    maximum=MAX_RATE,
):
    """Проверяет корректность числового значения."""

    if isinstance(value, bool):
        raise EcologyCalculationError(
            f"{name}: необходимо указать число."
        )

    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise EcologyCalculationError(
            f"{name}: некорректное числовое значение."
        )

    if not result.is_finite():
        raise EcologyCalculationError(
            f"{name}: число должно быть конечным."
        )

    if result < minimum:
        raise EcologyCalculationError(
            f"{name}: минимальное значение — {minimum}."
        )

    if result > maximum:
        raise EcologyCalculationError(
            f"{name}: максимальное значение — {maximum}."
        )

    return result


def validate_integer(
    value,
    name,
    minimum=0,
    maximum=MAX_BYTES,
):
    """Проверяет целочисленный параметр."""

    result = validate_decimal(
        value,
        name,
        minimum=Decimal(minimum),
        maximum=Decimal(maximum),
    )

    if result != result.to_integral_value():
        raise EcologyCalculationError(
            f"{name}: необходимо указать целое число."
        )

    return int(result)


def validate_bytes(value, name="Объём данных"):
    """Проверяет объём данных в байтах."""

    return validate_integer(
        value,
        name,
        minimum=0,
        maximum=MAX_BYTES,
    )


def validate_months(value):
    """Проверяет период расчёта в месяцах."""

    return validate_integer(
        value,
        "Период расчёта",
        minimum=1,
        maximum=MAX_MONTHS,
    )


def bytes_to_gib(size_bytes):
    """Переводит байты в гибибайты."""

    size_bytes = validate_bytes(size_bytes)

    return Decimal(size_bytes) / BYTES_PER_GIB


def calculate_percentage(part, total):
    """Вычисляет процентную долю."""

    part = validate_bytes(part, "Часть")
    total = validate_bytes(total, "Общий объём")

    if part > total:
        raise EcologyCalculationError(
            "Часть не может превышать общий объём."
        )

    if total == 0:
        return ZERO

    return Decimal(part) / Decimal(total) * HUNDRED


def validate_coefficients(
    storage_rate,
    energy_rate,
    months=1,
):
    """Проверяет параметры расчётного профиля."""

    return {
        "storage_rate": validate_decimal(
            storage_rate,
            "Удельная стоимость хранения",
        ),
        "energy_rate": validate_decimal(
            energy_rate,
            "Удельное энергопотребление",
        ),
        "months": validate_months(months),
    }


def calculate_storage_metrics(
    size_bytes,
    storage_rate,
    energy_rate,
    months=1,
):
    """
    Рассчитывает стоимость и энергопотребление.

    storage_rate:
        рублей на ГиБ в месяц.

    energy_rate:
        кВт·ч на ГиБ в месяц.

    months:
        продолжительность расчётного периода.
    """

    size_bytes = validate_bytes(size_bytes)

    coefficients = validate_coefficients(
        storage_rate=storage_rate,
        energy_rate=energy_rate,
        months=months,
    )

    storage_rate = coefficients["storage_rate"]
    energy_rate = coefficients["energy_rate"]
    months = coefficients["months"]

    size_gib = bytes_to_gib(size_bytes)

    monthly_cost = size_gib * storage_rate
    monthly_energy = size_gib * energy_rate

    return {
        "size_bytes": size_bytes,
        "size_gib": size_gib,
        "storage_rate": storage_rate,
        "energy_rate": energy_rate,
        "months": months,
        "monthly_cost": monthly_cost,
        "monthly_energy_kwh": monthly_energy,
        "storage_cost": monthly_cost * months,
        "energy_kwh": monthly_energy * months,
    }


def calculate_data_distribution(
    total_bytes,
    redundant_bytes,
    outdated_bytes,
    overlap_bytes=0,
):
    """
    Рассчитывает распределение данных.

    redundant_bytes:
        объём избыточных данных.

    outdated_bytes:
        объём неактуальных данных.

    overlap_bytes:
        объём пересечения категорий.
    """

    total_bytes = validate_bytes(
        total_bytes,
        "Общий объём данных",
    )

    redundant_bytes = validate_bytes(
        redundant_bytes,
        "Избыточные данные",
    )

    outdated_bytes = validate_bytes(
        outdated_bytes,
        "Неактуальные данные",
    )

    overlap_bytes = validate_bytes(
        overlap_bytes,
        "Пересечение категорий",
    )

    if redundant_bytes > total_bytes:
        raise EcologyCalculationError(
            "Объём избыточных данных "
            "превышает общий объём."
        )

    if outdated_bytes > total_bytes:
        raise EcologyCalculationError(
            "Объём неактуальных данных "
            "превышает общий объём."
        )

    if overlap_bytes > min(
        redundant_bytes,
        outdated_bytes,
    ):
        raise EcologyCalculationError(
            "Некорректное пересечение категорий."
        )

    optimization_bytes = (
        redundant_bytes
        + outdated_bytes
        - overlap_bytes
    )

    if optimization_bytes > total_bytes:
        raise EcologyCalculationError(
            "Объём кандидатов на оптимизацию "
            "превышает общий объём."
        )

    remaining_bytes = total_bytes - optimization_bytes

    redundant_only_bytes = (
        redundant_bytes - overlap_bytes
    )

    outdated_only_bytes = (
        outdated_bytes - overlap_bytes
    )

    return {
        "total_bytes": total_bytes,
        "redundant_bytes": redundant_bytes,
        "outdated_bytes": outdated_bytes,
        "overlap_bytes": overlap_bytes,
        "redundant_only_bytes": redundant_only_bytes,
        "outdated_only_bytes": outdated_only_bytes,
        "optimization_bytes": optimization_bytes,
        "remaining_bytes": remaining_bytes,

        "redundant_percent": calculate_percentage(
            redundant_bytes,
            total_bytes,
        ),

        "outdated_percent": calculate_percentage(
            outdated_bytes,
            total_bytes,
        ),

        "overlap_percent": calculate_percentage(
            overlap_bytes,
            total_bytes,
        ),

        "optimization_percent": calculate_percentage(
            optimization_bytes,
            total_bytes,
        ),

        "remaining_percent": calculate_percentage(
            remaining_bytes,
            total_bytes,
        ),
    }


def calculate_file_distribution(
    files,
    redundant_ids,
    outdated_ids,
):
    """
    Рассчитывает распределение по идентификаторам.

    files:
        словарь {file_id: size_bytes}.

    redundant_ids:
        идентификаторы избыточных файлов.

    outdated_ids:
        идентификаторы неактуальных файлов.

    Один файл учитывается только один раз
    в суммарном объёме оптимизации.
    """

    if not isinstance(files, Mapping):
        raise EcologyCalculationError(
            "Некорректный список файлов."
        )

    validated_files = {}

    for file_id, size_bytes in files.items():
        validated_files[file_id] = validate_bytes(
            size_bytes
        )

    try:
        redundant_ids = set(redundant_ids)
        outdated_ids = set(outdated_ids)
    except TypeError as error:
        raise EcologyCalculationError(
            "Некорректные идентификаторы файлов."
        ) from error

    file_ids = set(validated_files)

    unknown_ids = (
        redundant_ids | outdated_ids
    ) - file_ids

    if unknown_ids:
        raise EcologyCalculationError(
            "Категории содержат неизвестные файлы."
        )

    overlap_ids = redundant_ids & outdated_ids

    optimization_ids = redundant_ids | outdated_ids

    remaining_ids = file_ids - optimization_ids

    total_bytes = sum(validated_files.values())

    redundant_bytes = sum(
        validated_files[file_id]
        for file_id in redundant_ids
    )

    outdated_bytes = sum(
        validated_files[file_id]
        for file_id in outdated_ids
    )

    overlap_bytes = sum(
        validated_files[file_id]
        for file_id in overlap_ids
    )

    result = calculate_data_distribution(
        total_bytes=total_bytes,
        redundant_bytes=redundant_bytes,
        outdated_bytes=outdated_bytes,
        overlap_bytes=overlap_bytes,
    )

    result.update({
        "total_files": len(file_ids),
        "redundant_files": len(redundant_ids),
        "outdated_files": len(outdated_ids),
        "overlap_files": len(overlap_ids),
        "optimization_files": len(optimization_ids),
        "remaining_files": len(remaining_ids),

        "redundant_only_files": len(
            redundant_ids - outdated_ids
        ),

        "outdated_only_files": len(
            outdated_ids - redundant_ids
        ),
    })

    return result


def calculate_ecology_report(
    total_bytes,
    redundant_bytes,
    outdated_bytes,
    storage_rate,
    energy_rate,
    months=1,
    overlap_bytes=0,
):
    """
    Формирует полный экологический отчёт.

    Не выполняет удаление или архивирование.
    """

    distribution = calculate_data_distribution(
        total_bytes=total_bytes,
        redundant_bytes=redundant_bytes,
        outdated_bytes=outdated_bytes,
        overlap_bytes=overlap_bytes,
    )

    coefficients = validate_coefficients(
        storage_rate=storage_rate,
        energy_rate=energy_rate,
        months=months,
    )

    categories = {
        "total": distribution["total_bytes"],
        "redundant": distribution["redundant_bytes"],
        "outdated": distribution["outdated_bytes"],
        "overlap": distribution["overlap_bytes"],

        "redundant_only": (
            distribution["redundant_only_bytes"]
        ),

        "outdated_only": (
            distribution["outdated_only_bytes"]
        ),

        "optimization": (
            distribution["optimization_bytes"]
        ),

        "remaining": distribution["remaining_bytes"],
    }

    metrics = {}

    for category, size_bytes in categories.items():

        metrics[category] = calculate_storage_metrics(
            size_bytes=size_bytes,
            **coefficients,
        )

    return {
        "coefficients": coefficients,
        "distribution": distribution,
        "metrics": metrics,
    }


def calculate_optimization_scenario(
    total_bytes,
    delete_bytes,
    archive_bytes,
    archive_ratio,
    storage_rate,
    energy_rate,
    months=1,
):
    """
    Рассчитывает потенциальный эффект оптимизации.

    archive_ratio:
        доля объёма, остающаяся после сжатия.

        0.5 означает, что архив занимает
        50 процентов исходного объёма.

    Удаляемые и архивируемые файлы должны
    принадлежать непересекающимся категориям.

    Функция выполняет только расчёт.
    """

    total_bytes = validate_bytes(
        total_bytes,
        "Общий объём",
    )

    delete_bytes = validate_bytes(
        delete_bytes,
        "Объём удаления",
    )

    archive_bytes = validate_bytes(
        archive_bytes,
        "Объём архивирования",
    )

    archive_ratio = validate_decimal(
        archive_ratio,
        "Доля остаточного объёма архива",
        minimum=Decimal("0.000001"),
        maximum=ONE,
    )

    if delete_bytes + archive_bytes > total_bytes:
        raise EcologyCalculationError(
            "Объём оптимизации превышает "
            "общий объём данных."
        )

    compressed_bytes = int(
        (
            Decimal(archive_bytes) * archive_ratio
        ).to_integral_value(
            rounding=ROUND_CEILING
        )
    )

    archive_saved_bytes = (
        archive_bytes - compressed_bytes
    )

    saved_bytes = delete_bytes + archive_saved_bytes

    remaining_bytes = total_bytes - saved_bytes

    coefficients = validate_coefficients(
        storage_rate=storage_rate,
        energy_rate=energy_rate,
        months=months,
    )

    before = calculate_storage_metrics(
        size_bytes=total_bytes,
        **coefficients,
    )

    after = calculate_storage_metrics(
        size_bytes=remaining_bytes,
        **coefficients,
    )

    savings = calculate_storage_metrics(
        size_bytes=saved_bytes,
        **coefficients,
    )

    return {
        "total_bytes": total_bytes,
        "delete_bytes": delete_bytes,
        "archive_bytes": archive_bytes,
        "archive_ratio": archive_ratio,
        "compressed_bytes": compressed_bytes,
        "archive_saved_bytes": archive_saved_bytes,
        "saved_bytes": saved_bytes,
        "remaining_bytes": remaining_bytes,

        "saved_percent": calculate_percentage(
            saved_bytes,
            total_bytes,
        ),

        "before": before,
        "after": after,
        "savings": savings,

        "saved_storage_cost": savings["storage_cost"],

        "saved_energy_kwh": savings["energy_kwh"],
    }


def serialize_report(value):
    """
    Преобразует Decimal в строки.

    Используется для сохранения отчётов
    в JSON и MongoDB без потери точности.
    """

    if isinstance(value, Decimal):
        return format(value, "f")

    if isinstance(value, dict):
        return {
            key: serialize_report(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            serialize_report(item)
            for item in value
        ]

    return value
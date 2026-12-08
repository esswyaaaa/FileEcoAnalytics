"""Константы исследовательского модуля."""

from enum import StrEnum


# ==================================================
# Единицы измерения
# ==================================================

KIB = 1024
MIB = 1024 ** 2
GIB = 1024 ** 3

NANOSECONDS_PER_MILLISECOND = 1_000_000
NANOSECONDS_PER_SECOND = 1_000_000_000


# ==================================================
# Исследуемые файловые операции
# ==================================================

class OperationType(StrEnum):
    """Типы исследуемых файловых операций."""

    CREATE = "create"
    READ = "read"
    WRITE = "write"
    SEARCH = "search"
    METADATA = "metadata"
    LIST = "list"
    DELETE = "delete"


OPERATION_LABELS = {
    OperationType.CREATE: "Создание",
    OperationType.READ: "Чтение",
    OperationType.WRITE: "Запись",
    OperationType.SEARCH: "Поиск",
    OperationType.METADATA: "Получение метаданных",
    OperationType.LIST: "Перечисление объектов",
    OperationType.DELETE: "Удаление"
}


OPERATION_DESCRIPTIONS = {
    OperationType.CREATE: (
        "Создание новых файлов заданного размера."
    ),

    OperationType.READ: (
        "Чтение содержимого существующих файлов."
    ),

    OperationType.WRITE: (
        "Перезапись содержимого существующих файлов."
    ),

    OperationType.SEARCH: (
        "Поиск файла по имени путём "
        "последовательного перебора каталога."
    ),

    OperationType.METADATA: (
        "Получение метаданных файлов "
        "с помощью системных операций."
    ),

    OperationType.LIST: (
        "Получение полного списка объектов "
        "исследуемого каталога."
    ),

    OperationType.DELETE: (
        "Удаление файлов экспериментального набора."
    )
}


OPERATION_ICONS = {
    OperationType.CREATE: "plus",
    OperationType.READ: "eye",
    OperationType.WRITE: "edit",
    OperationType.SEARCH: "search",
    OperationType.METADATA: "info",
    OperationType.LIST: "folder-tree",
    OperationType.DELETE: "delete"
}


DEFAULT_OPERATIONS = tuple(OperationType)


# ==================================================
# Статусы экспериментов
# ==================================================

class ExperimentStatus(StrEnum):
    """Состояния выполнения эксперимента."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


EXPERIMENT_STATUS_LABELS = {
    ExperimentStatus.PENDING: "Ожидает запуска",
    ExperimentStatus.RUNNING: "Выполняется",
    ExperimentStatus.COMPLETED: "Завершён",
    ExperimentStatus.FAILED: "Ошибка выполнения",
    ExperimentStatus.CANCELLED: "Отменён"
}


# ==================================================
# Этапы проведения эксперимента
# ==================================================

class ExperimentStage(StrEnum):
    """Этапы работы экспериментального движка."""

    PREPARING = "preparing"
    GENERATING = "generating"
    MEASURING = "measuring"
    PROCESSING = "processing"
    SAVING = "saving"
    CLEANING = "cleaning"


EXPERIMENT_STAGE_LABELS = {
    ExperimentStage.PREPARING: (
        "Подготовка экспериментальной среды"
    ),

    ExperimentStage.GENERATING: (
        "Генерация тестовых файлов"
    ),

    ExperimentStage.MEASURING: (
        "Измерение производительности"
    ),

    ExperimentStage.PROCESSING: (
        "Статистическая обработка результатов"
    ),

    ExperimentStage.SAVING: (
        "Сохранение результатов"
    ),

    ExperimentStage.CLEANING: (
        "Очистка экспериментальной среды"
    )
}


# ==================================================
# Статистические показатели
# ==================================================

METRIC_LABELS = {
    "total_time_ms": (
        "Общее время выполнения, мс"
    ),

    "mean_time_ms": (
        "Среднее время операции, мс"
    ),

    "median_time_ms": (
        "Медианное время операции, мс"
    ),

    "min_time_ms": (
        "Минимальное время операции, мс"
    ),

    "max_time_ms": (
        "Максимальное время операции, мс"
    ),

    "std_dev_ms": (
        "Стандартное отклонение, мс"
    ),

    "operations_per_second": (
        "Количество операций в секунду"
    ),

    "throughput_mib_per_second": (
        "Скорость обработки данных, МиБ/с"
    ),

    "time_change_percent": (
        "Изменение времени выполнения, %"
    ),

    "slowdown_factor": (
        "Коэффициент замедления"
    )
}


# ==================================================
# Экспериментальная файловая среда
# ==================================================

BENCHMARK_FILE_PREFIX = "test_file_"

BENCHMARK_FILE_EXTENSION = ".bin"

BENCHMARK_RUN_PREFIX = "experiment_"

BENCHMARK_DATASET_PREFIX = "dataset_"

BENCHMARK_LOCK_FILENAME = ".experiment.lock"

BENCHMARK_MARKER_FILENAME = ".fileeco_workspace"

BENCHMARK_MARKER_CONTENT = (
    "FileEco Analytics benchmark workspace v1"
)
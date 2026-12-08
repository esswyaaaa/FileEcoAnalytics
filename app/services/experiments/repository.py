
"""Хранение результатов файловых экспериментов в MongoDB."""

import re

from datetime import datetime, timezone
from uuid import uuid4

from flask import current_app

from pymongo import ASCENDING, DESCENDING
from pymongo.errors import PyMongoError, DuplicateKeyError

from app.mongo import get_mongo_db

from app.services.experiments.constants import (
    ExperimentStatus,
    ExperimentStage,
    EXPERIMENT_STATUS_LABELS
)

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.runner import (
    ExperimentParameters,
    ExperimentProgress,
    ExperimentResult,
    validate_experiment_parameters
)

from app.services.experiments.statistics import (
    ExperimentStatistics,
    process_experiment_statistics
)


# ==================================================
# Настройки хранилища
# ==================================================

MAX_EXPERIMENT_TITLE_LENGTH = 200

MAX_ERROR_MESSAGE_LENGTH = 1000

MEASUREMENTS_BATCH_SIZE = 500

MAX_HISTORY_PAGE_SIZE = 100


# ==================================================
# Исключения
# ==================================================

class RepositoryError(BenchmarkError):
    """Ошибка хранения результатов эксперимента."""


class ExperimentNotFoundError(RepositoryError):
    """Эксперимент не найден."""


class ExperimentStateError(RepositoryError):
    """Недопустимое состояние эксперимента."""


# ==================================================
# Вспомогательные функции
# ==================================================

def utc_now():
    """Получение текущего времени в UTC."""

    return datetime.now(timezone.utc)


def validate_experiment_id(experiment_id):
    """Проверка идентификатора эксперимента."""

    if (
        not isinstance(experiment_id, str)
        or not re.fullmatch(
            r"[0-9a-f]{32}",
            experiment_id
        )
    ):

        raise RepositoryError(
            "Некорректный идентификатор эксперимента."
        )

    return experiment_id


def validate_user_id(user_id):
    """Проверка идентификатора пользователя."""

    if (
        type(user_id) is not int
        or user_id <= 0
    ):

        raise RepositoryError(
            "Некорректный идентификатор пользователя."
        )

    return user_id


def normalize_experiment_title(title):
    """Проверка названия эксперимента."""

    if title is None:
        title = ""

    if not isinstance(title, str):

        raise RepositoryError(
            "Название эксперимента должно быть строкой."
        )

    title = title.strip()

    if not title:

        title = (
            "Исследование производительности "
            "файловой системы"
        )

    if len(title) > MAX_EXPERIMENT_TITLE_LENGTH:

        raise RepositoryError(
            "Название эксперимента слишком длинное."
        )

    return title


def serialize_document(document):
    """Подготовка документа для использования в приложении."""

    if document is None:
        return None

    result = dict(document)

    result.pop("_id", None)

    status = result.get("status")

    if status is not None:

        try:

            result["status_title"] = (
                EXPERIMENT_STATUS_LABELS[
                    ExperimentStatus(status)
                ]
            )

        except ValueError:

            result["status_title"] = (
                "Неизвестный статус"
            )

    return result


# ==================================================
# Получение коллекций MongoDB
# ==================================================

def get_experiments_collection():
    """Получение коллекции экспериментов."""

    database = get_mongo_db()

    collection_name = current_app.config.get(
        "BENCHMARK_EXPERIMENTS_COLLECTION",
        "experiments"
    )

    return database[collection_name]


def get_measurements_collection():
    """Получение коллекции измерений."""

    database = get_mongo_db()

    collection_name = current_app.config.get(
        "BENCHMARK_MEASUREMENTS_COLLECTION",
        "measurements"
    )

    return database[collection_name]


# ==================================================
# Создание индексов
# ==================================================

def ensure_experiment_indexes():
    """Создание индексов исследовательских коллекций."""

    try:

        experiments = get_experiments_collection()

        measurements = get_measurements_collection()

        experiments.create_index(
            [
                ("experiment_id", ASCENDING)
            ],

            unique=True,

            name="uq_experiment_id"
        )

        experiments.create_index(
            [
                ("user_id", ASCENDING),
                ("created_at", DESCENDING)
            ],

            name="idx_experiment_user_created"
        )

        experiments.create_index(
            [
                ("status", ASCENDING),
                ("created_at", DESCENDING)
            ],

            name="idx_experiment_status_created"
        )

        experiments.create_index(
            [
                ("created_at", DESCENDING),
                ("experiment_id", ASCENDING)
            ],

            name="idx_experiment_history"
        )

        measurements.create_index(
            [
                ("experiment_id", ASCENDING),
                ("sequence_number", ASCENDING)
            ],

            unique=True,

            name="uq_measurement_sequence"
        )

        measurements.create_index(
            [
                ("experiment_id", ASCENDING),
                ("operation", ASCENDING),
                ("file_count", ASCENDING),
                ("repetition", ASCENDING)
            ],

            unique=True,

            name="uq_measurement_group"
        )

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось создать индексы "
            "исследовательского модуля."
        ) from error


# ==================================================
# Регистрация нового эксперимента
# ==================================================

def create_experiment(
    user_id,
    parameters,
    title=None,
    experiment_id=None
):
    """Регистрация нового эксперимента в MongoDB."""

    user_id = validate_user_id(user_id)

    parameters = validate_experiment_parameters(
        parameters
    )

    title = normalize_experiment_title(title)

    if experiment_id is None:

        experiment_id = uuid4().hex

    experiment_id = validate_experiment_id(
        experiment_id
    )

    ensure_experiment_indexes()

    now = utc_now()

    document = {
        "experiment_id": experiment_id,

        "user_id": user_id,

        "title": title,

        "status": ExperimentStatus.PENDING.value,

        "parameters": parameters.to_dict(),

        "methodology_version": (
            current_app.config.get(
                "BENCHMARK_METHODOLOGY_VERSION",
                "1.0"
            )
        ),

        "created_at": now,

        "updated_at": now,

        "started_at": None,

        "finished_at": None,

        "duration_ns": None,

        "duration_seconds": None,

        "environment": None,

        "statistics": None,

        "measurements_count": 0,

        "measurements_saved": False,

        "error_message": None,

        "progress": {
            "stage": ExperimentStage.PREPARING.value,

            "completed_measurements": 0,

            "total_measurements": (
                parameters.total_measurements
            ),

            "percent": 0.0,

            "file_count": None,

            "operation": None,

            "repetition": None,

            "generated_files": None
        }
    }

    try:

        get_experiments_collection().insert_one(
            document
        )

    except DuplicateKeyError as error:

        raise RepositoryError(
            "Эксперимент с таким идентификатором "
            "уже существует."
        ) from error

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось зарегистрировать эксперимент."
        ) from error

    return serialize_document(document)


# ==================================================
# Получение отдельного эксперимента
# ==================================================

def get_experiment(experiment_id, user_id=None):
    """Получение информации об эксперименте."""

    experiment_id = validate_experiment_id(
        experiment_id
    )

    query = {
        "experiment_id": experiment_id
    }

    if user_id is not None:

        query["user_id"] = validate_user_id(
            user_id
        )

    try:

        document = (
            get_experiments_collection().find_one(
                query
            )
        )

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось получить информацию "
            "об эксперименте."
        ) from error

    if document is None:

        raise ExperimentNotFoundError(
            "Эксперимент не найден."
        )

    return serialize_document(document)


# ==================================================
# Начало выполнения эксперимента
# ==================================================

def mark_experiment_running(experiment_id):
    """Перевод эксперимента в состояние выполнения."""

    experiment_id = validate_experiment_id(
        experiment_id
    )

    now = utc_now()

    try:

        result = (
            get_experiments_collection().update_one(
                {
                    "experiment_id": experiment_id,

                    "status": (
                        ExperimentStatus.PENDING.value
                    )
                },

                {
                    "$set": {
                        "status": (
                            ExperimentStatus.RUNNING.value
                        ),

                        "started_at": now,

                        "updated_at": now,

                        "error_message": None
                    }
                }
            )
        )

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось обновить состояние "
            "эксперимента."
        ) from error

    if result.matched_count != 1:

        raise ExperimentStateError(
            "Эксперимент невозможно запустить "
            "в текущем состоянии."
        )

    return get_experiment(experiment_id)


# ==================================================
# Обновление прогресса
# ==================================================

def update_experiment_progress(
    experiment_id,
    progress
):
    """Сохранение текущего прогресса исследования."""

    experiment_id = validate_experiment_id(
        experiment_id
    )

    if not isinstance(
        progress,
        ExperimentProgress
    ):

        raise RepositoryError(
            "Некорректные данные прогресса."
        )

    if (
        type(progress.completed_measurements) is not int

        or type(progress.total_measurements) is not int

        or progress.total_measurements <= 0

        or not 0
        <= progress.completed_measurements
        <= progress.total_measurements
    ):

        raise RepositoryError(
            "Недопустимые значения прогресса."
        )

    try:

        result = (
            get_experiments_collection().update_one(
                {
                    "experiment_id": experiment_id,

                    "status": (
                        ExperimentStatus.RUNNING.value
                    ),

                    "parameters.total_measurements": (
                        progress.total_measurements
                    ),

                    "progress.completed_measurements": {
                        "$lte": (
                            progress.completed_measurements
                        )
                    },

                    "measurements_saved": False,

                    "progress.stage": {
                        "$ne": ExperimentStage.SAVING.value
                    }
                },

                {
                    "$set": {
                        "progress": progress.to_dict(),

                        "updated_at": utc_now()
                    }
                }
            )
        )

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось сохранить прогресс "
            "эксперимента."
        ) from error

    if result.matched_count != 1:

        raise ExperimentStateError(
            "Невозможно обновить прогресс "
            "эксперимента."
        )


# ==================================================
# Подготовка документов измерений
# ==================================================

def build_measurement_documents(result):
    """Подготовка измерений для записи в MongoDB."""

    if not isinstance(
        result,
        ExperimentResult
    ):

        raise RepositoryError(
            "Некорректный результат эксперимента."
        )

    experiment_id = validate_experiment_id(
        result.experiment_id
    )

    documents = []

    for sample in result.measurements:

        document = sample.to_dict()

        document["experiment_id"] = experiment_id

        documents.append(document)

    return documents


# ==================================================
# Пакетное сохранение измерений
# ==================================================

def insert_measurement_documents(documents):
    """Пакетная запись экспериментальных измерений."""

    collection = get_measurements_collection()

    inserted_count = 0

    for start in range(
        0,
        len(documents),
        MEASUREMENTS_BATCH_SIZE
    ):

        batch = documents[
            start:start + MEASUREMENTS_BATCH_SIZE
        ]

        result = collection.insert_many(
            batch,

            ordered=True
        )

        inserted_count += len(
            result.inserted_ids
        )

    return inserted_count


# ==================================================
# Сохранение завершённого эксперимента
# ==================================================

def save_experiment_result(
    result,
    statistics=None
):
    """
    Сохранение измерений и статистического отчёта.

    Статус COMPLETED устанавливается только после
    успешной записи всех экспериментальных данных.
    """

    if not isinstance(
        result,
        ExperimentResult
    ):

        raise RepositoryError(
            "Некорректный результат эксперимента."
        )

    experiment_id = validate_experiment_id(
        result.experiment_id
    )

    if result.status != ExperimentStatus.COMPLETED:

        raise ExperimentStateError(
            "Можно сохранить только завершённый "
            "результат исследования."
        )

    calculated_statistics = (
        process_experiment_statistics(result)
    )

    if statistics is not None:

        if not isinstance(
            statistics,
            ExperimentStatistics
        ):

            raise RepositoryError(
                "Некорректный статистический отчёт."
            )

        if (
            statistics.to_dict()
            != calculated_statistics.to_dict()
        ):

            raise RepositoryError(
                "Статистический отчёт не соответствует "
                "результатам измерений."
            )

    statistics = calculated_statistics

    experiment = get_experiment(experiment_id)

    if experiment["status"] != (
        ExperimentStatus.RUNNING.value
    ):

        raise ExperimentStateError(
            "Эксперимент не находится "
            "в состоянии выполнения."
        )

    if experiment["parameters"] != (
        result.parameters.to_dict()
    ):

        raise RepositoryError(
            "Параметры результата не соответствуют "
            "зарегистрированному эксперименту."
        )

    documents = build_measurement_documents(
        result
    )

    experiments = get_experiments_collection()

    measurements = get_measurements_collection()

    saving_started = False

    try:

        # Резервируем этап сохранения.
        # Повторный параллельный вызов не сможет
        # начать запись того же эксперимента.

        reservation = experiments.update_one(
            {
                "experiment_id": experiment_id,

                "status": ExperimentStatus.RUNNING.value,

                "measurements_saved": False,

                "progress.stage": {
                    "$ne": ExperimentStage.SAVING.value
                }
            },

            {
                "$set": {
                    "progress.stage": (
                        ExperimentStage.SAVING.value
                    ),

                    "progress.stage_title": (
                        "Сохранение результатов"
                    ),

                    "progress.completed_measurements": (
                        result.measurements_count
                    ),

                    "progress.percent": 100.0,

                    "updated_at": utc_now()
                }
            }
        )

        if reservation.matched_count != 1:

            raise ExperimentStateError(
                "Сохранение эксперимента уже начато "
                "или его состояние было изменено."
            )

        saving_started = True

        # Удаляем возможные остатки
        # незавершённой записи.

        measurements.delete_many({
            "experiment_id": experiment_id
        })

        inserted_count = (
            insert_measurement_documents(
                documents
            )
        )

        if inserted_count != result.measurements_count:

            raise RepositoryError(
                "Сохранено неполное количество "
                "экспериментальных измерений."
            )

        completed_progress = {
            "stage": ExperimentStage.SAVING.value,

            "stage_title": "Результаты сохранены",

            "completed_measurements": (
                result.measurements_count
            ),

            "total_measurements": (
                result.parameters.total_measurements
            ),

            "percent": 100.0,

            "file_count": None,

            "operation": None,

            "repetition": None,

            "generated_files": None
        }

        update_result = experiments.update_one(
            {
                "experiment_id": experiment_id,

                "status": ExperimentStatus.RUNNING.value,

                "progress.stage": (
                    ExperimentStage.SAVING.value
                )
            },

            {
                "$set": {
                    "status": (
                        ExperimentStatus.COMPLETED.value
                    ),

                    "started_at": result.started_at,

                    "finished_at": result.finished_at,

                    "duration_ns": result.duration_ns,

                    "duration_seconds": (
                        result.duration_seconds
                    ),

                    "environment": dict(
                        result.environment
                    ),

                    "statistics": statistics.to_dict(),

                    "measurements_count": inserted_count,

                    "measurements_saved": True,

                    "progress": completed_progress,

                    "error_message": None,

                    "updated_at": utc_now()
                }
            }
        )

        if update_result.matched_count != 1:

            raise ExperimentStateError(
                "Не удалось завершить сохранение "
                "эксперимента."
            )

    except (PyMongoError, RepositoryError) as error:

        if saving_started:

            try:

                # Сначала проверяем состояние документа.
                # Это важно при сетевой ошибке, когда
                # сервер мог уже завершить запись.

                current = experiments.find_one({
                    "experiment_id": experiment_id
                })

                if (
                    current is not None

                    and current.get("status")
                    == ExperimentStatus.COMPLETED.value

                    and current.get("measurements_saved")
                    is True
                ):

                    return serialize_document(current)

                failed = experiments.update_one(
                    {
                        "experiment_id": experiment_id,

                        "status": (
                            ExperimentStatus.RUNNING.value
                        ),

                        "progress.stage": (
                            ExperimentStage.SAVING.value
                        )
                    },

                    {
                        "$set": {
                            "status": (
                                ExperimentStatus.FAILED.value
                            ),

                            "measurements_saved": False,

                            "measurements_count": 0,

                            "statistics": None,

                            "finished_at": utc_now(),

                            "updated_at": utc_now(),

                            "error_message": (
                                "Ошибка сохранения "
                                "результатов эксперимента."
                            )
                        }
                    }
                )

                if failed.matched_count == 1:

                    measurements.delete_many({
                        "experiment_id": experiment_id
                    })

            except PyMongoError:

                current_app.logger.exception(
                    "Не удалось восстановить состояние "
                    "эксперимента %s после ошибки записи.",
                    experiment_id
                )

        raise RepositoryError(
            "Не удалось сохранить результаты "
            "эксперимента."
        ) from error

    return get_experiment(experiment_id)


# ==================================================
# Завершение с ошибкой или отменой
# ==================================================

def finish_unsuccessful_experiment(
    experiment_id,
    status,
    error_message=None
):
    """Регистрация ошибки или отмены эксперимента."""

    experiment_id = validate_experiment_id(
        experiment_id
    )

    try:

        status = ExperimentStatus(status)

    except (ValueError, TypeError) as error:

        raise RepositoryError(
            "Некорректный статус эксперимента."
        ) from error

    if status not in (
        ExperimentStatus.FAILED,
        ExperimentStatus.CANCELLED
    ):

        raise ExperimentStateError(
            "Недопустимый статус завершения."
        )

    if error_message is None:

        if status == ExperimentStatus.CANCELLED:

            error_message = (
                "Эксперимент отменён пользователем."
            )

        else:

            error_message = (
                "При выполнении эксперимента "
                "произошла ошибка."
            )

    if not isinstance(error_message, str):

        raise RepositoryError(
            "Некорректное описание ошибки."
        )

    error_message = error_message[
        :MAX_ERROR_MESSAGE_LENGTH
    ]

    now = utc_now()

    try:

        result = (
            get_experiments_collection().update_one(
                {
                    "experiment_id": experiment_id,

                    "status": {
                        "$in": [
                            ExperimentStatus.PENDING.value,
                            ExperimentStatus.RUNNING.value
                        ]
                    },

                    "progress.stage": {
                        "$ne": ExperimentStage.SAVING.value
                    }
                },

                {
                    "$set": {
                        "status": status.value,

                        "error_message": error_message,

                        "finished_at": now,

                        "updated_at": now,

                        "measurements_saved": False,

                        "measurements_count": 0,

                        "statistics": None
                    }
                }
            )
        )

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось сохранить состояние "
            "эксперимента."
        ) from error

    if result.matched_count != 1:

        raise ExperimentStateError(
            "Невозможно завершить эксперимент "
            "в текущем состоянии."
        )

    return get_experiment(experiment_id)


def mark_experiment_failed(
    experiment_id,
    error_message=None
):
    """Регистрация неуспешного эксперимента."""

    return finish_unsuccessful_experiment(
        experiment_id=experiment_id,

        status=ExperimentStatus.FAILED,

        error_message=error_message
    )


def mark_experiment_cancelled(experiment_id):
    """Регистрация отменённого эксперимента."""

    return finish_unsuccessful_experiment(
        experiment_id=experiment_id,

        status=ExperimentStatus.CANCELLED
    )


# ==================================================
# Получение измерений эксперимента
# ==================================================

def get_experiment_measurements(
    experiment_id,
    user_id=None,
    operation=None,
    file_count=None
):
    """Получение сохранённых измерений."""

    experiment = get_experiment(
        experiment_id=experiment_id,

        user_id=user_id
    )

    if (
        experiment["status"]
        != ExperimentStatus.COMPLETED.value

        or not experiment.get(
            "measurements_saved",
            False
        )
    ):

        raise ExperimentStateError(
            "Результаты эксперимента "
            "ещё не сохранены."
        )

    query = {
        "experiment_id": experiment_id
    }

    if operation is not None:

        from app.services.experiments.constants import (
            OperationType
        )

        try:

            query["operation"] = (
                OperationType(operation).value
            )

        except (ValueError, TypeError) as error:

            raise RepositoryError(
                "Неизвестная файловая операция."
            ) from error

    if file_count is not None:

        if (
            type(file_count) is not int
            or file_count <= 0
        ):

            raise RepositoryError(
                "Некорректное количество файлов."
            )

        query["file_count"] = file_count

    try:

        cursor = (
            get_measurements_collection()
            .find(query, {"_id": 0})
            .sort("sequence_number", ASCENDING)
        )

        documents = list(cursor)

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось получить "
            "экспериментальные измерения."
        ) from error

    if operation is None and file_count is None:

        if len(documents) != (
            experiment["measurements_count"]
        ):

            raise RepositoryError(
                "Обнаружен неполный набор "
                "сохранённых измерений."
            )

    return documents


# ==================================================
# История экспериментов
# ==================================================

def get_experiment_history(
    user_id=None,
    status=None,
    page=1,
    per_page=None
):
    """Получение истории с постраничным выводом."""

    if type(page) is not int or page <= 0:

        raise RepositoryError(
            "Некорректный номер страницы."
        )

    if per_page is None:

        per_page = current_app.config.get(
            "BENCHMARK_HISTORY_PAGE_SIZE",
            20
        )

    if (
        type(per_page) is not int

        or not 1
        <= per_page
        <= MAX_HISTORY_PAGE_SIZE
    ):

        raise RepositoryError(
            "Некорректный размер страницы."
        )

    query = {}

    if user_id is not None:

        query["user_id"] = validate_user_id(
            user_id
        )

    if status is not None:

        try:

            query["status"] = (
                ExperimentStatus(status).value
            )

        except (ValueError, TypeError) as error:

            raise RepositoryError(
                "Неизвестный статус эксперимента."
            ) from error

    try:

        collection = get_experiments_collection()

        total = collection.count_documents(
            query
        )

        pages = (
            total + per_page - 1
        ) // per_page

        if page > max(1, pages):

            return {
                "items": [],

                "page": page,

                "per_page": per_page,

                "total": total,

                "pages": pages,

                "has_prev": pages > 0,

                "has_next": False
            }

        cursor = (
            collection.find(
                query,

                {
                    "_id": 0,

                    "statistics.operation_statistics": 0,

                    "statistics.comparisons": 0
                }
            )
            .sort([
                ("created_at", DESCENDING),

                ("experiment_id", ASCENDING)
            ])
            .skip((page - 1) * per_page)
            .limit(per_page)
        )

        items = [
            serialize_document(document)
            for document in cursor
        ]

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось получить "
            "историю экспериментов."
        ) from error

    return {
        "items": items,

        "page": page,

        "per_page": per_page,

        "total": total,

        "pages": pages,

        "has_prev": page > 1,

        "has_next": page < pages
    }


# ==================================================
# Сводные показатели исследовательского модуля
# ==================================================

def get_experiment_overview(user_id=None):
    """Получение общих показателей экспериментов."""

    query = {}

    if user_id is not None:

        query["user_id"] = validate_user_id(
            user_id
        )

    pipeline = [
        {
            "$match": query
        },

        {
            "$group": {
                "_id": "$status",

                "count": {
                    "$sum": 1
                },

                "measurements_count": {
                    "$sum": {
                        "$cond": [
                            {
                                "$and": [
                                    {
                                        "$eq": [
                                            "$status",

                                            ExperimentStatus
                                            .COMPLETED.value
                                        ]
                                    },

                                    {
                                        "$eq": [
                                            "$measurements_saved",
                                            True
                                        ]
                                    }
                                ]
                            },

                            "$measurements_count",

                            0
                        ]
                    }
                }
            }
        }
    ]

    overview = {
        "total_experiments": 0,

        "pending_experiments": 0,

        "running_experiments": 0,

        "completed_experiments": 0,

        "failed_experiments": 0,

        "cancelled_experiments": 0,

        "total_measurements": 0
    }

    status_fields = {
        ExperimentStatus.PENDING.value: (
            "pending_experiments"
        ),

        ExperimentStatus.RUNNING.value: (
            "running_experiments"
        ),

        ExperimentStatus.COMPLETED.value: (
            "completed_experiments"
        ),

        ExperimentStatus.FAILED.value: (
            "failed_experiments"
        ),

        ExperimentStatus.CANCELLED.value: (
            "cancelled_experiments"
        )
    }

    try:

        documents = list(
            get_experiments_collection().aggregate(
                pipeline
            )
        )

    except PyMongoError as error:

        raise RepositoryError(
            "Не удалось получить сводные "
            "показатели экспериментов."
        ) from error

    for document in documents:

        status = document["_id"]

        count = document["count"]

        overview["total_experiments"] += count

        field = status_fields.get(status)

        if field is not None:

            overview[field] += count

        overview["total_measurements"] += (
            document.get(
                "measurements_count",
                0
            )
        )

    return overview

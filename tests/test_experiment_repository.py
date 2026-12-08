
"""Тесты хранения экспериментов в MongoDB."""

from uuid import uuid4

import pytest

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.models import User

from app.services.experiments.constants import (
    ExperimentStatus,
    ExperimentStage,
    OperationType
)

from app.services.experiments.runner import (
    ExperimentProgress,
    run_experiment
)

from app.services.experiments.statistics import (
    process_experiment_statistics
)

from app.services.experiments.repository import (
    RepositoryError,
    ExperimentNotFoundError,
    ExperimentStateError,
    validate_experiment_id,
    validate_user_id,
    normalize_experiment_title,
    get_experiments_collection,
    get_measurements_collection,
    ensure_experiment_indexes,
    create_experiment,
    get_experiment,
    mark_experiment_running,
    update_experiment_progress,
    save_experiment_result,
    mark_experiment_failed,
    mark_experiment_cancelled,
    get_experiment_measurements,
    get_experiment_history,
    get_experiment_overview
)


# ==================================================
# Изолированная база данных MongoDB
# ==================================================

@pytest.fixture
def repository_database(app_context):
    """Создаёт отдельную базу для каждого теста."""

    app = app_context

    client = app.extensions["mongo_client"]

    database_name = (
        f"fileeco_test_repository_{uuid4().hex}"
    )

    original_database = app.extensions["mongo_db"]

    try:

        client.admin.command("ping")

    except PyMongoError as error:

        pytest.fail(
            f"Тестовая MongoDB недоступна: {error}"
        )

    test_database = client[database_name]

    app.extensions["mongo_db"] = test_database

    try:

        yield test_database

    finally:

        app.extensions["mongo_db"] = original_database

        client.drop_database(database_name)


@pytest.fixture
def repository_user_id(repository_database):
    """Возвращает идентификатор тестового пользователя."""

    user = User.query.filter_by(
        username="existing_user"
    ).one()

    return user.id


@pytest.fixture
def pending_experiment(
    repository_user_id,
    experiment_parameters
):
    """Создаёт эксперимент в состоянии ожидания."""

    return create_experiment(

        user_id=repository_user_id,

        parameters=experiment_parameters,

        title="Тестовый эксперимент"

    )


@pytest.fixture
def running_experiment(pending_experiment):
    """Переводит эксперимент в состояние выполнения."""

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    mark_experiment_running(
        experiment_id
    )

    return get_experiment(
        experiment_id
    )


@pytest.fixture
def saved_experiment(
    running_experiment,
    experiment_parameters
):
    """Выполняет эксперимент и сохраняет результаты."""

    experiment_id = running_experiment[
        "experiment_id"
    ]

    result = run_experiment(

        parameters=experiment_parameters,

        experiment_id=experiment_id

    )

    statistics = process_experiment_statistics(
        result
    )

    save_experiment_result(
        result,
        statistics
    )

    return get_experiment(
        experiment_id
    )


# ==================================================
# Валидация идентификаторов
# ==================================================

def test_valid_experiment_identifier():

    experiment_id = uuid4().hex

    validate_experiment_id(
        experiment_id
    )


@pytest.mark.parametrize(
    "experiment_id",
    [
        None,
        "",
        123,
        "invalid",
        "../outside",
        "a" * 31,
        "a" * 33,
        "g" * 32,
        "A" * 32
    ]
)
def test_invalid_experiment_identifier(
    experiment_id
):

    with pytest.raises(RepositoryError):

        validate_experiment_id(
            experiment_id
        )


@pytest.mark.parametrize(
    "user_id",
    [1, 2, 100]
)
def test_valid_user_identifier(user_id):

    validate_user_id(user_id)


@pytest.mark.parametrize(
    "user_id",
    [
        None,
        0,
        -1,
        True,
        False,
        "1",
        1.5
    ]
)
def test_invalid_user_identifier(user_id):

    with pytest.raises(RepositoryError):

        validate_user_id(user_id)


# ==================================================
# Названия экспериментов
# ==================================================

def test_default_experiment_title():

    result = normalize_experiment_title(None)

    assert result == (
        "Исследование производительности "
        "файловой системы"
    )


def test_experiment_title_trimmed():

    result = normalize_experiment_title(
        "  Тестовый эксперимент  "
    )

    assert result == "Тестовый эксперимент"


def test_experiment_title_preserved():

    title = "Исследование скорости чтения"

    assert normalize_experiment_title(
        title
    ) == title


# ==================================================
# Коллекции MongoDB
# ==================================================

def test_experiments_collection(
    repository_database
):

    collection = get_experiments_collection()

    assert collection.name == "experiments"

    assert (
        collection.database.name
        == repository_database.name
    )


def test_measurements_collection(
    repository_database
):

    collection = get_measurements_collection()

    assert collection.name == "measurements"

    assert (
        collection.database.name
        == repository_database.name
    )


def test_repository_database_is_isolated(
    repository_database
):

    assert repository_database.name.startswith(
        "fileeco_test_repository_"
    )

    assert (
        repository_database.name
        != "fileeco_analytics"
    )


# ==================================================
# Индексы
# ==================================================

def test_experiment_indexes_created(
    repository_database
):

    ensure_experiment_indexes()

    indexes = (
        get_experiments_collection()
        .index_information()
    )

    assert any(

        index.get("unique") is True

        and index["key"] == [
            ("experiment_id", 1)
        ]

        for index in indexes.values()

    )


def test_measurement_sequence_unique_index(
    repository_database
):

    ensure_experiment_indexes()

    indexes = (
        get_measurements_collection()
        .index_information()
    )

    assert any(

        index.get("unique") is True

        and index["key"] == [

            ("experiment_id", 1),

            ("sequence_number", 1)

        ]

        for index in indexes.values()

    )


def test_measurement_combination_unique_index(
    repository_database
):

    ensure_experiment_indexes()

    indexes = (
        get_measurements_collection()
        .index_information()
    )

    expected_fields = {

        "experiment_id",

        "operation",

        "file_count",

        "repetition"

    }

    assert any(

        index.get("unique") is True

        and {

            field

            for field, direction in index["key"]

        } == expected_fields

        for index in indexes.values()

    )


def test_index_creation_is_idempotent(
    repository_database
):

    ensure_experiment_indexes()

    first = (
        get_experiments_collection()
        .index_information()
    )

    ensure_experiment_indexes()

    second = (
        get_experiments_collection()
        .index_information()
    )

    assert first == second


# ==================================================
# Создание экспериментов
# ==================================================

def test_create_experiment(
    pending_experiment
):

    assert pending_experiment["experiment_id"]

    assert pending_experiment["title"] == (
        "Тестовый эксперимент"
    )


def test_initial_experiment_status(
    pending_experiment
):

    assert pending_experiment["status"] == (
        ExperimentStatus.PENDING.value
    )


def test_experiment_user_preserved(
    pending_experiment,
    repository_user_id
):

    assert pending_experiment["user_id"] == (
        repository_user_id
    )


def test_experiment_parameters_preserved(
    pending_experiment,
    experiment_parameters
):

    assert pending_experiment["parameters"] == (
        experiment_parameters.to_dict()
    )


def test_initial_measurements_count(
    pending_experiment
):

    assert pending_experiment[
        "measurements_count"
    ] == 0


def test_initial_measurements_saved(
    pending_experiment
):

    assert pending_experiment[
        "measurements_saved"
    ] is False


def test_initial_statistics(
    pending_experiment
):

    assert pending_experiment[
        "statistics"
    ] is None


def test_initial_environment(
    pending_experiment
):

    assert pending_experiment[
        "environment"
    ] is None


def test_initial_error_message(
    pending_experiment
):

    assert pending_experiment[
        "error_message"
    ] is None


def test_initial_progress(
    pending_experiment
):

    progress = pending_experiment["progress"]

    assert progress[
        "completed_measurements"
    ] == 0

    assert progress[
        "total_measurements"
    ] == 42

    assert progress["percent"] == 0

    assert progress["stage"] == (
        ExperimentStage.PREPARING.value
    )


def test_creation_timestamps(
    pending_experiment
):

    assert pending_experiment["created_at"]

    assert pending_experiment["updated_at"]


def test_methodology_version(
    pending_experiment
):

    assert pending_experiment[
        "methodology_version"
    ]


def test_mongodb_identifier_not_exposed(
    pending_experiment
):

    assert "_id" not in pending_experiment


def test_experiment_persisted_in_mongodb(
    pending_experiment
):

    document = (
        get_experiments_collection()
        .find_one({

            "experiment_id":
                pending_experiment["experiment_id"]

        })
    )

    assert document is not None

    assert document["_id"] is not None


def test_explicit_experiment_identifier(
    repository_user_id,
    experiment_parameters
):

    experiment_id = uuid4().hex

    experiment = create_experiment(

        user_id=repository_user_id,

        parameters=experiment_parameters,

        experiment_id=experiment_id

    )

    assert experiment[
        "experiment_id"
    ] == experiment_id


def test_duplicate_experiment_rejected(
    pending_experiment,
    repository_user_id,
    experiment_parameters
):

    with pytest.raises(RepositoryError):

        create_experiment(

            user_id=repository_user_id,

            parameters=experiment_parameters,

            experiment_id=pending_experiment[
                "experiment_id"
            ]

        )

    assert (
        get_experiments_collection()
        .count_documents({})
    ) == 1


# ==================================================
# Получение экспериментов
# ==================================================

def test_get_existing_experiment(
    pending_experiment
):

    result = get_experiment(

        pending_experiment["experiment_id"]

    )

    assert result["experiment_id"] == (
        pending_experiment["experiment_id"]
    )


def test_get_experiment_with_user_scope(
    pending_experiment,
    repository_user_id
):

    result = get_experiment(

        experiment_id=pending_experiment[
            "experiment_id"
        ],

        user_id=repository_user_id

    )

    assert result["user_id"] == (
        repository_user_id
    )


def test_experiment_outside_user_scope(
    pending_experiment,
    repository_user_id
):

    with pytest.raises(
        ExperimentNotFoundError
    ):

        get_experiment(

            experiment_id=pending_experiment[
                "experiment_id"
            ],

            user_id=repository_user_id + 1000

        )


def test_missing_experiment(
    repository_database
):

    with pytest.raises(
        ExperimentNotFoundError
    ):

        get_experiment(
            uuid4().hex
        )


# ==================================================
# Переходы между статусами
# ==================================================

def test_mark_experiment_running(
    running_experiment
):

    assert running_experiment["status"] == (
        ExperimentStatus.RUNNING.value
    )


def test_running_experiment_started_at(
    running_experiment
):

    assert running_experiment["started_at"]


def test_running_experiment_cannot_start_again(
    running_experiment
):

    with pytest.raises(ExperimentStateError):

        mark_experiment_running(

            running_experiment["experiment_id"]

        )


def test_mark_pending_experiment_failed(
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    mark_experiment_failed(

        experiment_id,

        "Тестовая ошибка"

    )

    result = get_experiment(
        experiment_id
    )

    assert result["status"] == "failed"

    assert result["error_message"] == (
        "Тестовая ошибка"
    )


def test_mark_running_experiment_failed(
    running_experiment
):

    experiment_id = running_experiment[
        "experiment_id"
    ]

    mark_experiment_failed(

        experiment_id,

        "Ошибка измерения"

    )

    result = get_experiment(
        experiment_id
    )

    assert result["status"] == "failed"

    assert result["finished_at"]

    assert result["measurements_saved"] is False


def test_cancel_pending_experiment(
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    mark_experiment_cancelled(
        experiment_id
    )

    result = get_experiment(
        experiment_id
    )

    assert result["status"] == "cancelled"


def test_cancel_running_experiment(
    running_experiment
):

    experiment_id = running_experiment[
        "experiment_id"
    ]

    mark_experiment_cancelled(
        experiment_id
    )

    result = get_experiment(
        experiment_id
    )

    assert result["status"] == "cancelled"

    assert result["finished_at"]

    assert result["measurements_saved"] is False


def test_failed_experiment_cannot_restart(
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    mark_experiment_failed(

        experiment_id,

        "Тестовая ошибка"

    )

    with pytest.raises(ExperimentStateError):

        mark_experiment_running(
            experiment_id
        )


def test_cancelled_experiment_cannot_restart(
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    mark_experiment_cancelled(
        experiment_id
    )

    with pytest.raises(ExperimentStateError):

        mark_experiment_running(
            experiment_id
        )


def test_completed_experiment_cannot_restart(
    saved_experiment
):

    with pytest.raises(ExperimentStateError):

        mark_experiment_running(

            saved_experiment["experiment_id"]

        )


# ==================================================
# Обновление прогресса
# ==================================================

def test_update_experiment_progress(
    running_experiment
):

    experiment_id = running_experiment[
        "experiment_id"
    ]

    progress = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=21,

        total_measurements=42,

        file_count=20,

        operation=OperationType.READ,

        repetition=2

    )

    update_experiment_progress(

        experiment_id,

        progress

    )

    result = get_experiment(
        experiment_id
    )

    assert result["progress"]["percent"] == 50

    assert result["progress"][
        "completed_measurements"
    ] == 21

    assert result["progress"]["operation"] == (
        "read"
    )


def test_progress_cannot_move_backwards(
    running_experiment
):

    experiment_id = running_experiment[
        "experiment_id"
    ]

    first = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=20,

        total_measurements=42

    )

    second = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=10,

        total_measurements=42

    )

    update_experiment_progress(

        experiment_id,

        first

    )

    try:

        update_experiment_progress(

            experiment_id,

            second

        )

    except RepositoryError:

        pass

    result = get_experiment(
        experiment_id
    )

    assert result["progress"][
        "completed_measurements"
    ] == 20


def test_progress_cannot_exceed_total(
    running_experiment
):

    progress = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=43,

        total_measurements=42

    )

    with pytest.raises(RepositoryError):

        update_experiment_progress(

            running_experiment["experiment_id"],

            progress

        )


def test_negative_progress_rejected(
    running_experiment
):

    progress = ExperimentProgress(

        stage=ExperimentStage.MEASURING,

        completed_measurements=-1,

        total_measurements=42

    )

    with pytest.raises(RepositoryError):

        update_experiment_progress(

            running_experiment["experiment_id"],

            progress

        )


# ==================================================
# Сохранение завершённого эксперимента
# ==================================================

def test_saved_experiment_status(
    saved_experiment
):

    assert saved_experiment["status"] == (
        "completed"
    )


def test_saved_experiment_measurements_flag(
    saved_experiment
):

    assert saved_experiment[
        "measurements_saved"
    ] is True


def test_saved_experiment_measurements_count(
    saved_experiment
):

    assert saved_experiment[
        "measurements_count"
    ] == 42


def test_saved_experiment_statistics(
    saved_experiment
):

    statistics = saved_experiment["statistics"]

    assert statistics is not None

    assert statistics[
        "measurements_count"
    ] == 42

    assert len(
        statistics["operation_statistics"]
    ) == 14


def test_saved_experiment_environment(
    saved_experiment
):

    environment = saved_experiment[
        "environment"
    ]

    assert environment is not None

    assert environment["timer"] == (
        "perf_counter_ns"
    )


def test_saved_experiment_duration(
    saved_experiment
):

    assert saved_experiment["duration_ns"] > 0

    assert saved_experiment[
        "duration_seconds"
    ] > 0


def test_saved_experiment_timestamps(
    saved_experiment
):

    assert saved_experiment["started_at"]

    assert saved_experiment["finished_at"]

    assert (

        saved_experiment["finished_at"]

        >= saved_experiment["started_at"]

    )


def test_saved_experiment_final_progress(
    saved_experiment
):

    progress = saved_experiment["progress"]

    assert progress["percent"] == 100

    assert progress[
        "completed_measurements"
    ] == 42


def test_saved_experiment_has_no_error(
    saved_experiment
):

    assert saved_experiment[
        "error_message"
    ] is None


def test_actual_measurements_document_count(
    saved_experiment
):

    count = (
        get_measurements_collection()
        .count_documents({

            "experiment_id":
                saved_experiment["experiment_id"]

        })
    )

    assert count == 42


# ==================================================
# Получение исходных измерений
# ==================================================

def test_get_experiment_measurements(
    saved_experiment
):

    measurements = get_experiment_measurements(

        saved_experiment["experiment_id"]

    )

    assert len(measurements) == 42


def test_measurements_sorted_by_sequence(
    saved_experiment
):

    measurements = get_experiment_measurements(

        saved_experiment["experiment_id"]

    )

    sequence_numbers = [

        item["sequence_number"]

        for item in measurements

    ]

    assert sequence_numbers == list(
        range(1, 43)
    )


def test_measurements_experiment_identifier(
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    measurements = get_experiment_measurements(
        experiment_id
    )

    assert all(

        item["experiment_id"] == experiment_id

        for item in measurements

    )


def test_measurements_mongodb_identifier_hidden(
    saved_experiment
):

    measurements = get_experiment_measurements(

        saved_experiment["experiment_id"]

    )

    assert all(

        "_id" not in item

        for item in measurements

    )


def test_measurements_filter_by_operation(
    saved_experiment
):

    measurements = get_experiment_measurements(

        experiment_id=saved_experiment[
            "experiment_id"
        ],

        operation=OperationType.READ

    )

    assert len(measurements) == 6

    assert all(

        item["operation"] == "read"

        for item in measurements

    )


def test_measurements_filter_by_file_count(
    saved_experiment
):

    measurements = get_experiment_measurements(

        experiment_id=saved_experiment[
            "experiment_id"
        ],

        file_count=10

    )

    assert len(measurements) == 21

    assert all(

        item["file_count"] == 10

        for item in measurements

    )


def test_measurements_combined_filter(
    saved_experiment
):

    measurements = get_experiment_measurements(

        experiment_id=saved_experiment[
            "experiment_id"
        ],

        operation=OperationType.READ,

        file_count=20

    )

    assert len(measurements) == 3

    assert all(

        item["operation"] == "read"

        and item["file_count"] == 20

        for item in measurements

    )


def test_measurements_user_scope(
    saved_experiment,
    repository_user_id
):

    measurements = get_experiment_measurements(

        experiment_id=saved_experiment[
            "experiment_id"
        ],

        user_id=repository_user_id

    )

    assert len(measurements) == 42


def test_measurements_outside_user_scope(
    saved_experiment,
    repository_user_id
):

    with pytest.raises(
        ExperimentNotFoundError
    ):

        get_experiment_measurements(

            experiment_id=saved_experiment[
                "experiment_id"
            ],

            user_id=repository_user_id + 1000

        )


def test_pending_measurements_unavailable(
    pending_experiment
):

    with pytest.raises(RepositoryError):

        get_experiment_measurements(

            pending_experiment["experiment_id"]

        )


def test_running_measurements_unavailable(
    running_experiment
):

    with pytest.raises(RepositoryError):

        get_experiment_measurements(

            running_experiment["experiment_id"]

        )


# ==================================================
# Целостность измерений
# ==================================================

def test_duplicate_sequence_number_rejected(
    saved_experiment
):

    collection = get_measurements_collection()

    document = collection.find_one({

        "experiment_id":
            saved_experiment["experiment_id"]

    })

    document.pop("_id")

    with pytest.raises(DuplicateKeyError):

        collection.insert_one(document)


def test_duplicate_measurement_combination_rejected(
    saved_experiment
):

    collection = get_measurements_collection()

    document = collection.find_one({

        "experiment_id":
            saved_experiment["experiment_id"]

    })

    document.pop("_id")

    document["sequence_number"] = 9999

    with pytest.raises(DuplicateKeyError):

        collection.insert_one(document)


def test_missing_measurement_detected(
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    get_measurements_collection().delete_one({

        "experiment_id": experiment_id

    })

    with pytest.raises(RepositoryError):

        get_experiment_measurements(
            experiment_id
        )


def test_extra_measurement_detected(
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    collection = get_measurements_collection()

    document = collection.find_one({

        "experiment_id": experiment_id

    })

    document.pop("_id")

    document["sequence_number"] = 9999

    document["repetition"] = 9999

    collection.insert_one(document)

    with pytest.raises(RepositoryError):

        get_experiment_measurements(
            experiment_id
        )


def test_experiment_result_cannot_be_saved_twice(
    saved_experiment,
    experiment_parameters
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    result = run_experiment(

        parameters=experiment_parameters,

        experiment_id=experiment_id

    )

    with pytest.raises(RepositoryError):

        save_experiment_result(result)

    count = (
        get_measurements_collection()
        .count_documents({

            "experiment_id": experiment_id

        })
    )

    assert count == 42


# ==================================================
# История экспериментов
# ==================================================

def test_empty_experiment_history(
    repository_database
):

    history = get_experiment_history()

    assert history["items"] == []

    assert history["total"] == 0


def test_experiment_history(
    pending_experiment
):

    history = get_experiment_history()

    assert history["total"] == 1

    assert len(history["items"]) == 1

    assert history["items"][0][
        "experiment_id"
    ] == pending_experiment[
        "experiment_id"
    ]


def test_history_filter_by_user(
    repository_user_id,
    experiment_parameters
):

    create_experiment(

        user_id=repository_user_id,

        parameters=experiment_parameters

    )

    create_experiment(

        user_id=repository_user_id + 1000,

        parameters=experiment_parameters

    )

    history = get_experiment_history(

        user_id=repository_user_id

    )

    assert history["total"] == 1

    assert history["items"][0][
        "user_id"
    ] == repository_user_id


def test_global_experiment_history(
    repository_user_id,
    experiment_parameters
):

    for user_id in (

        repository_user_id,

        repository_user_id + 1000

    ):

        create_experiment(

            user_id=user_id,

            parameters=experiment_parameters

        )

    history = get_experiment_history()

    assert history["total"] == 2


def test_history_filter_by_status(
    repository_user_id,
    experiment_parameters
):

    create_experiment(

        user_id=repository_user_id,

        parameters=experiment_parameters

    )

    second = create_experiment(

        user_id=repository_user_id,

        parameters=experiment_parameters

    )

    mark_experiment_running(

        second["experiment_id"]

    )

    history = get_experiment_history(

        status=ExperimentStatus.RUNNING

    )

    assert history["total"] == 1

    assert history["items"][0][
        "status"
    ] == "running"


def test_history_sorted_by_creation_date(
    repository_user_id,
    experiment_parameters
):

    for number in range(3):

        create_experiment(

            user_id=repository_user_id,

            parameters=experiment_parameters,

            title=f"Эксперимент {number}"

        )

    history = get_experiment_history()

    dates = [

        item["created_at"]

        for item in history["items"]

    ]

    assert dates == sorted(

        dates,

        reverse=True

    )


def test_history_pagination(
    repository_user_id,
    experiment_parameters
):

    for number in range(5):

        create_experiment(

            user_id=repository_user_id,

            parameters=experiment_parameters,

            title=f"Эксперимент {number}"

        )

    first = get_experiment_history(

        page=1,

        per_page=2

    )

    second = get_experiment_history(

        page=2,

        per_page=2

    )

    third = get_experiment_history(

        page=3,

        per_page=2

    )

    assert first["total"] == 5

    assert first["pages"] == 3

    assert len(first["items"]) == 2

    assert len(second["items"]) == 2

    assert len(third["items"]) == 1

    assert first["has_prev"] is False

    assert first["has_next"] is True

    assert second["has_prev"] is True

    assert second["has_next"] is True

    assert third["has_prev"] is True

    assert third["has_next"] is False


def test_history_pages_do_not_overlap(
    repository_user_id,
    experiment_parameters
):

    for _ in range(4):

        create_experiment(

            user_id=repository_user_id,

            parameters=experiment_parameters

        )

    first = get_experiment_history(

        page=1,

        per_page=2

    )

    second = get_experiment_history(

        page=2,

        per_page=2

    )

    first_ids = {

        item["experiment_id"]

        for item in first["items"]

    }

    second_ids = {

        item["experiment_id"]

        for item in second["items"]

    }

    assert first_ids.isdisjoint(
        second_ids
    )


# ==================================================
# Сводные показатели
# ==================================================

def test_empty_experiment_overview(
    repository_database
):

    overview = get_experiment_overview()

    assert overview["total_experiments"] == 0

    assert overview["pending_experiments"] == 0

    assert overview["running_experiments"] == 0

    assert overview["completed_experiments"] == 0

    assert overview["failed_experiments"] == 0

    assert overview["cancelled_experiments"] == 0

    assert overview["total_measurements"] == 0


def test_pending_experiment_overview(
    pending_experiment
):

    overview = get_experiment_overview()

    assert overview["total_experiments"] == 1

    assert overview["pending_experiments"] == 1


def test_running_experiment_overview(
    running_experiment
):

    overview = get_experiment_overview()

    assert overview["running_experiments"] == 1

    assert overview["pending_experiments"] == 0


def test_completed_experiment_overview(
    saved_experiment
):

    overview = get_experiment_overview()

    assert overview["total_experiments"] == 1

    assert overview["completed_experiments"] == 1

    assert overview["total_measurements"] == 42


def test_overview_user_scope(
    repository_user_id,
    experiment_parameters
):

    create_experiment(

        user_id=repository_user_id,

        parameters=experiment_parameters

    )

    create_experiment(

        user_id=repository_user_id + 1000,

        parameters=experiment_parameters

    )

    overview = get_experiment_overview(

        user_id=repository_user_id

    )

    assert overview["total_experiments"] == 1


def test_overview_all_statuses(
    saved_experiment,
    repository_user_id,
    experiment_parameters
):

    for status in (

        ExperimentStatus.PENDING,

        ExperimentStatus.RUNNING,

        ExperimentStatus.FAILED,

        ExperimentStatus.CANCELLED

    ):

        experiment = create_experiment(

            user_id=repository_user_id,

            parameters=experiment_parameters

        )

        experiment_id = experiment[
            "experiment_id"
        ]

        if status == ExperimentStatus.RUNNING:

            mark_experiment_running(
                experiment_id
            )

        elif status == ExperimentStatus.FAILED:

            mark_experiment_failed(

                experiment_id,

                "Тестовая ошибка"

            )

        elif status == ExperimentStatus.CANCELLED:

            mark_experiment_cancelled(
                experiment_id
            )

    overview = get_experiment_overview()

    assert overview["total_experiments"] == 5

    assert overview["pending_experiments"] == 1

    assert overview["running_experiments"] == 1

    assert overview["completed_experiments"] == 1

    assert overview["failed_experiments"] == 1

    assert overview["cancelled_experiments"] == 1

    assert overview["total_measurements"] == 42


# ==================================================
# Обработка ошибок MongoDB
# ==================================================

def test_database_read_failure(
    pending_experiment,
    monkeypatch
):

    collection = get_experiments_collection()

    def failing_find_one(*args, **kwargs):

        raise PyMongoError(
            "Simulated database read failure"
        )

    monkeypatch.setattr(

        type(collection),

        "find_one",

        failing_find_one

    )

    with pytest.raises(RepositoryError):

        get_experiment(

            pending_experiment["experiment_id"]

        )


def test_database_insert_failure(
    repository_user_id,
    experiment_parameters,
    monkeypatch
):

    collection = get_experiments_collection()

    def failing_insert_one(*args, **kwargs):

        raise PyMongoError(
            "Simulated database insert failure"
        )

    monkeypatch.setattr(

        type(collection),

        "insert_one",

        failing_insert_one

    )

    with pytest.raises(RepositoryError):

        create_experiment(

            user_id=repository_user_id,

            parameters=experiment_parameters

        )


def test_measurement_save_failure(
    running_experiment,
    experiment_parameters,
    monkeypatch
):

    experiment_id = running_experiment[
        "experiment_id"
    ]

    result = run_experiment(

        parameters=experiment_parameters,

        experiment_id=experiment_id

    )

    collection = get_measurements_collection()

    def failing_insert_many(*args, **kwargs):

        raise PyMongoError(
            "Simulated measurement save failure"
        )

    monkeypatch.setattr(

        type(collection),

        "insert_many",

        failing_insert_many

    )

    with pytest.raises(RepositoryError):

        save_experiment_result(result)

    experiment = get_experiment(
        experiment_id
    )

    assert experiment["status"] == "failed"

    assert experiment["measurements_saved"] is False

    assert experiment["measurements_count"] == 0

    assert (

        get_measurements_collection()
        .count_documents({

            "experiment_id": experiment_id

        })

    ) == 0

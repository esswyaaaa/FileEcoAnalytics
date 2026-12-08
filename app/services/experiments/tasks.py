
"""Фоновое выполнение файловых экспериментов."""

from dataclasses import dataclass

from threading import (
    Thread,
    Event,
    Lock
)

from flask import current_app

from app.extensions import db

from app.services.experiments.service import (
    ExperimentServiceError,
    register_experiment,
    execute_experiment,
    authorize_experiment_cancellation,
    handle_experiment_failure
)

from app.services.experiments.workspace import (
    BenchmarkError
)


# ==================================================
# Исключения
# ==================================================

class ExperimentTaskError(ExperimentServiceError):
    """Ошибка фоновой задачи."""


# ==================================================
# Описание фоновой задачи
# ==================================================

@dataclass
class ExperimentTask:

    experiment_id: str

    user_id: int

    cancel_event: Event

    thread: Thread | None = None


# ==================================================
# Реестр активных задач
# ==================================================

_tasks = {}

_tasks_lock = Lock()


def has_active_experiment():
    """Проверка наличия выполняющейся задачи."""

    with _tasks_lock:

        return bool(_tasks)


def is_experiment_active(experiment_id):
    """Проверка конкретной задачи."""

    with _tasks_lock:

        return experiment_id in _tasks


# ==================================================
# Выполнение фоновой задачи
# ==================================================

def experiment_worker(
    app,
    task,
    parameters
):
    """Выполнение исследования в контексте Flask."""

    try:

        with app.app_context():

            try:

                execute_experiment(
                    user_id=task.user_id,

                    experiment_id=task.experiment_id,

                    parameters=parameters,

                    cancel_callback=(
                        task.cancel_event.is_set
                    )
                )

            except Exception:

                app.logger.exception(
                    "Ошибка фонового эксперимента %s.",
                    task.experiment_id
                )

                handle_experiment_failure(
                    user_id=task.user_id,

                    experiment_id=task.experiment_id,

                    error_message=(
                        "Не удалось завершить "
                        "фоновый эксперимент."
                    )
                )

            finally:

                db.session.remove()

    finally:

        with _tasks_lock:

            _tasks.pop(
                task.experiment_id,
                None
            )


# ==================================================
# Запуск фонового эксперимента
# ==================================================

def start_background_experiment(
    user_id,
    parameters,
    title=None
):
    """Регистрация и запуск фонового исследования."""

    app = current_app._get_current_object()

    with _tasks_lock:

        if _tasks:

            raise ExperimentTaskError(
                "Другой эксперимент уже выполняется. "
                "Дождитесь его завершения."
            )

        experiment = register_experiment(
            user_id=user_id,

            parameters=parameters,

            title=title
        )

        experiment_id = experiment[
            "experiment_id"
        ]

        task = ExperimentTask(
            experiment_id=experiment_id,

            user_id=user_id,

            cancel_event=Event()
        )

        thread = Thread(
            target=experiment_worker,

            args=(
                app,
                task,
                parameters
            ),

            name=(
                f"fileeco-{experiment_id[:8]}"
            ),

            daemon=True
        )

        task.thread = thread

        _tasks[experiment_id] = task

        try:

            thread.start()

        except Exception as error:

            _tasks.pop(
                experiment_id,
                None
            )

            handle_experiment_failure(
                user_id=user_id,

                experiment_id=experiment_id,

                error_message=(
                    "Не удалось запустить "
                    "фоновую задачу."
                )
            )

            raise ExperimentTaskError(
                "Не удалось запустить эксперимент."
            ) from error

    return experiment


# ==================================================
# Запрос отмены
# ==================================================

def request_experiment_cancellation(
    user_id,
    experiment_id
):
    """Передача движку сигнала отмены."""

    authorize_experiment_cancellation(
        user_id=user_id,

        experiment_id=experiment_id
    )

    with _tasks_lock:

        task = _tasks.get(
            experiment_id
        )

        if task is None:

            raise ExperimentTaskError(
                "Активная задача не найдена."
            )

        task.cancel_event.set()

    current_app.logger.info(
        "Пользователь %s запросил отмену "
        "эксперимента %s.",
        user_id,
        experiment_id
    )

    return True


def is_cancellation_requested(experiment_id):
    """Проверка наличия запроса отмены."""

    with _tasks_lock:

        task = _tasks.get(
            experiment_id
        )

        return bool(
            task is not None
            and task.cancel_event.is_set()
        )

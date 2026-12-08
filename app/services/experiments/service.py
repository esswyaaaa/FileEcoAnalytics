
"""Управление экспериментами и разграничение прав доступа."""

import json

from time import monotonic

from flask import current_app

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import User, AuditLog

from app.services.experiments.constants import (
    ExperimentStatus,
    ExperimentStage
)

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.runner import (
    ExperimentProgress,
    ExperimentCancelledError,
    validate_experiment_parameters,
    run_experiment
)

from app.services.experiments.statistics import (
    process_experiment_statistics
)

from app.services.experiments.repository import (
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
# Настройки сервиса
# ==================================================

READ_ROLES = (
    "owner",
    "steward",
    "admin",
    "auditor"
)

RUN_ROLES = (
    "owner",
    "steward",
    "admin"
)

GLOBAL_READ_ROLES = (
    "steward",
    "admin",
    "auditor"
)

PROGRESS_UPDATE_INTERVAL = 0.5


# ==================================================
# Исключения
# ==================================================

class ExperimentServiceError(BenchmarkError):
    """Ошибка сервиса экспериментов."""


class ExperimentPermissionError(ExperimentServiceError):
    """Недостаточно прав доступа."""


class ExperimentAuditError(ExperimentServiceError):
    """Ошибка записи в журнал аудита."""


# ==================================================
# Получение пользователя
# ==================================================

def get_experiment_user(user_id):
    """Получение активного пользователя."""

    if type(user_id) is not int or user_id <= 0:

        raise ExperimentPermissionError(
            "Некорректный пользователь."
        )

    user = db.session.get(
        User,
        user_id
    )

    if user is None or not user.is_active:

        raise ExperimentPermissionError(
            "Пользователь не найден или отключён."
        )

    return user


# ==================================================
# Проверка прав доступа
# ==================================================

def can_view_experiments(user):
    """Право просмотра экспериментов."""

    return bool(
        user.is_authenticated
        and user.is_active
        and user.has_role(*READ_ROLES)
    )


def can_run_experiments(user):
    """Право запуска экспериментов."""

    return bool(
        user.is_authenticated
        and user.is_active
        and user.has_role(*RUN_ROLES)
    )


def can_view_all_experiments(user):
    """Право просмотра всех исследований."""

    return bool(
        can_view_experiments(user)
        and user.has_role(*GLOBAL_READ_ROLES)
    )


def can_view_experiment(user, experiment):
    """Право просмотра отдельного эксперимента."""

    if not can_view_experiments(user):
        return False

    if can_view_all_experiments(user):
        return True

    return experiment.get("user_id") == user.id


def can_cancel_experiment(user, experiment):
    """Право отмены эксперимента."""

    if not can_run_experiments(user):
        return False

    if experiment.get("status") not in (
        ExperimentStatus.PENDING.value,
        ExperimentStatus.RUNNING.value
    ):

        return False

    progress = experiment.get("progress") or {}

    if progress.get("stage") == (
        ExperimentStage.SAVING.value
    ):

        return False

    if user.has_role("admin"):
        return True

    return experiment.get("user_id") == user.id


def require_view_permission(user):
    """Обязательная проверка права просмотра."""

    if not can_view_experiments(user):

        raise ExperimentPermissionError(
            "У вас нет прав на просмотр экспериментов."
        )


def require_run_permission(user):
    """Обязательная проверка права запуска."""

    if not can_run_experiments(user):

        raise ExperimentPermissionError(
            "У вас нет прав на запуск экспериментов."
        )


# ==================================================
# Область видимости экспериментов
# ==================================================

def get_user_scope(user):
    """
    Определение области видимости.

    None — доступ ко всем экспериментам.
    Идентификатор — только собственные эксперименты.
    """

    require_view_permission(user)

    if can_view_all_experiments(user):
        return None

    return user.id


# ==================================================
# Журналирование действий
# ==================================================

def write_experiment_audit(
    user_id,
    action,
    experiment_id,
    details=None,
    status="success"
):
    """Сохранение действия в журнале аудита SQLite."""

    audit_details = {
        "experiment_id": experiment_id
    }

    if details is not None:

        audit_details["data"] = details

    audit = AuditLog(
        user_id=user_id,

        action=action,

        entity_type="experiment",

        entity_id=None,

        details=json.dumps(
            audit_details,
            ensure_ascii=False
        ),

        status=status
    )

    try:

        db.session.add(audit)

        db.session.commit()

    except SQLAlchemyError as error:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка записи аудита эксперимента %s.",
            experiment_id
        )

        raise ExperimentAuditError(
            "Не удалось записать действие "
            "в журнал аудита."
        ) from error


def try_write_experiment_audit(
    user_id,
    action,
    experiment_id,
    details=None,
    status="success"
):
    """
    Запись аудита без потери уже сохранённых
    результатов эксперимента.
    """

    try:

        write_experiment_audit(
            user_id=user_id,

            action=action,

            experiment_id=experiment_id,

            details=details,

            status=status
        )

        return True

    except ExperimentAuditError:

        return False


# ==================================================
# Получение доступного эксперимента
# ==================================================

def get_accessible_experiment(
    user_id,
    experiment_id
):
    """Получение эксперимента с проверкой доступа."""

    user = get_experiment_user(user_id)

    scope = get_user_scope(user)

    return get_experiment(
        experiment_id=experiment_id,

        user_id=scope
    )


# ==================================================
# Получение истории
# ==================================================

def get_accessible_experiment_history(
    user_id,
    status=None,
    page=1,
    per_page=None
):
    """Получение доступной пользователю истории."""

    user = get_experiment_user(user_id)

    scope = get_user_scope(user)

    return get_experiment_history(
        user_id=scope,

        status=status,

        page=page,

        per_page=per_page
    )


# ==================================================
# Получение сводных показателей
# ==================================================

def get_accessible_experiment_overview(user_id):
    """Получение доступной статистики экспериментов."""

    user = get_experiment_user(user_id)

    scope = get_user_scope(user)

    return get_experiment_overview(
        user_id=scope
    )


# ==================================================
# Получение отдельных измерений
# ==================================================

def get_accessible_experiment_measurements(
    user_id,
    experiment_id,
    operation=None,
    file_count=None
):
    """Получение измерений с проверкой прав."""

    user = get_experiment_user(user_id)

    scope = get_user_scope(user)

    return get_experiment_measurements(
        experiment_id=experiment_id,

        user_id=scope,

        operation=operation,

        file_count=file_count
    )


# ==================================================
# Регистрация нового эксперимента
# ==================================================

def register_experiment(
    user_id,
    parameters,
    title=None
):
    """Создание эксперимента авторизованным пользователем."""

    user = get_experiment_user(user_id)

    require_run_permission(user)

    parameters = validate_experiment_parameters(
        parameters
    )

    experiment = create_experiment(
        user_id=user.id,

        parameters=parameters,

        title=title
    )

    experiment_id = experiment["experiment_id"]

    try:

        write_experiment_audit(
            user_id=user_id,

            action="experiment_create",

            experiment_id=experiment_id,

            details={
                "title": experiment["title"],

                "parameters": parameters.to_dict()
            }
        )

    except ExperimentAuditError:

        try:

            mark_experiment_failed(
                experiment_id,

                error_message=(
                    "Не удалось зарегистрировать "
                    "действие в журнале аудита."
                )
            )

        except BenchmarkError:

            current_app.logger.exception(
                "Не удалось завершить эксперимент %s.",
                experiment_id
            )

        raise

    return experiment


# ==================================================
# Обработчик прогресса
# ==================================================

class ExperimentProgressHandler:
    """
    Управление сохранением прогресса.

    Ограничивает частоту обращений к MongoDB,
    чтобы не создавать лишнюю нагрузку.
    """

    def __init__(
        self,
        experiment_id,
        external_callback=None
    ):

        self.experiment_id = experiment_id

        self.external_callback = external_callback

        self.last_update = None

        self.last_stage = None

        self.last_file_count = None

    def __call__(self, progress):

        now = monotonic()

        stage_changed = (
            progress.stage != self.last_stage
        )

        dataset_changed = (
            progress.file_count
            != self.last_file_count
        )

        interval_passed = (
            self.last_update is None

            or now - self.last_update
            >= PROGRESS_UPDATE_INTERVAL
        )

        measurements_completed = (
            progress.completed_measurements
            == progress.total_measurements
        )

        if (
            stage_changed
            or dataset_changed
            or interval_passed
            or measurements_completed
        ):

            update_experiment_progress(
                experiment_id=self.experiment_id,

                progress=progress
            )

            self.last_update = now

            self.last_stage = progress.stage

            self.last_file_count = progress.file_count

        if self.external_callback is not None:

            self.external_callback(progress)


# ==================================================
# Обработка неуспешного завершения
# ==================================================

def handle_experiment_failure(
    user_id,
    experiment_id,
    error_message
):
    """Сохранение информации об ошибке."""

    try:

        experiment = mark_experiment_failed(
            experiment_id=experiment_id,

            error_message=error_message
        )

    except BenchmarkError:

        current_app.logger.exception(
            "Не удалось обновить состояние "
            "эксперимента %s.",
            experiment_id
        )

        # Ошибка могла возникнуть после того,
        # как MongoDB уже сохранила результат.

        try:

            experiment = get_experiment(
                experiment_id
            )

        except BenchmarkError:

            current_app.logger.exception(
                "Не удалось определить итоговое "
                "состояние эксперимента %s.",
                experiment_id
            )

            return None

    if experiment.get("status") == (
        ExperimentStatus.FAILED.value
    ):

        try_write_experiment_audit(
            user_id=user_id,

            action="experiment_failed",

            experiment_id=experiment_id,

            details={
                "message": error_message
            },

            status="error"
        )

    return experiment


# ==================================================
# Обработка отмены
# ==================================================

def handle_experiment_cancellation(
    user_id,
    experiment_id
):
    """Регистрация отменённого эксперимента."""

    experiment = get_experiment(
        experiment_id
    )

    if experiment["status"] != (
        ExperimentStatus.CANCELLED.value
    ):

        experiment = mark_experiment_cancelled(
            experiment_id
        )

    audit_saved = try_write_experiment_audit(
        user_id=user_id,

        action="experiment_cancel",

        experiment_id=experiment_id,

        details={
            "message": (
                "Выполнение эксперимента прекращено."
            )
        }
    )

    experiment["audit_saved"] = audit_saved

    return experiment


# ==================================================
# Выполнение зарегистрированного эксперимента
# ==================================================

def execute_experiment(
    user_id,
    experiment_id,
    parameters,
    progress_callback=None,
    cancel_callback=None
):
    """Выполнение ранее зарегистрированного исследования."""

    user = get_experiment_user(user_id)

    require_run_permission(user)

    parameters = validate_experiment_parameters(
        parameters
    )

    experiment = get_experiment(
        experiment_id=experiment_id,

        user_id=user.id
    )

    if experiment["status"] != (
        ExperimentStatus.PENDING.value
    ):

        raise ExperimentServiceError(
            "Эксперимент уже запущен "
            "или завершён."
        )

    if experiment["parameters"] != (
        parameters.to_dict()
    ):

        raise ExperimentServiceError(
            "Параметры исследования были изменены."
        )

    if (
        progress_callback is not None
        and not callable(progress_callback)
    ):

        raise ExperimentServiceError(
            "Некорректный обработчик прогресса."
        )

    if (
        cancel_callback is not None
        and not callable(cancel_callback)
    ):

        raise ExperimentServiceError(
            "Некорректный обработчик отмены."
        )

    # Атомарный переход из PENDING в RUNNING.
    # Повторный запуск того же эксперимента запрещён.

    mark_experiment_running(experiment_id)

    try:

        write_experiment_audit(
            user_id=user_id,

            action="experiment_start",

            experiment_id=experiment_id,

            details={
                "parameters": parameters.to_dict()
            }
        )

        progress_handler = ExperimentProgressHandler(
            experiment_id=experiment_id,

            external_callback=progress_callback
        )

        result = run_experiment(
            parameters=parameters,

            experiment_id=experiment_id,

            progress_callback=progress_handler,

            cancel_callback=cancel_callback
        )

        if cancel_callback is not None:

            if cancel_callback():

                raise ExperimentCancelledError(
                    "Эксперимент отменён пользователем."
                )

        # Статистическая обработка.

        processing_progress = ExperimentProgress(
            stage=ExperimentStage.PROCESSING,

            completed_measurements=(
                result.measurements_count
            ),

            total_measurements=(
                parameters.total_measurements
            )
        )

        progress_handler(
            processing_progress
        )

        statistics = process_experiment_statistics(
            result
        )

        if cancel_callback is not None:

            if cancel_callback():

                raise ExperimentCancelledError(
                    "Эксперимент отменён пользователем."
                )

        # Сохранение измерений и статистики.

        saved_experiment = save_experiment_result(
            result=result,

            statistics=statistics
        )

    except ExperimentCancelledError:

        return handle_experiment_cancellation(
            user_id=user_id,

            experiment_id=experiment_id
        )

    except Exception as error:

        current_app.logger.exception(
            "Ошибка выполнения эксперимента %s.",
            experiment_id
        )

        failed_experiment = handle_experiment_failure(
            user_id=user_id,

            experiment_id=experiment_id,

            error_message=(
                "Не удалось выполнить "
                "или сохранить эксперимент."
            )
        )

        # Если сохранение фактически завершилось,
        # не объявляем успешный эксперимент ошибочным.

        if (
            failed_experiment is not None

            and failed_experiment.get("status")
            == ExperimentStatus.COMPLETED.value
        ):

            saved_experiment = failed_experiment

        else:

            raise ExperimentServiceError(
                "Не удалось выполнить эксперимент. "
                "Подробности записаны в журнал сервера."
            ) from error

    # Успешный результат уже находится в MongoDB.
    # Ошибка аудита не должна уничтожить измерения.

    audit_saved = try_write_experiment_audit(
        user_id=user_id,

        action="experiment_complete",

        experiment_id=experiment_id,

        details={
            "measurements_count": (
                saved_experiment["measurements_count"]
            ),

            "duration_seconds": (
                saved_experiment["duration_seconds"]
            ),

            "status": (
                ExperimentStatus.COMPLETED.value
            )
        }
    )

    saved_experiment["audit_saved"] = audit_saved

    return saved_experiment


# ==================================================
# Полный цикл запуска эксперимента
# ==================================================

def start_experiment(
    user_id,
    parameters,
    title=None,
    progress_callback=None,
    cancel_callback=None
):
    """
    Регистрация и выполнение нового эксперимента.

    Основная функция для синхронного запуска.
    """

    experiment = register_experiment(
        user_id=user_id,

        parameters=parameters,

        title=title
    )

    return execute_experiment(
        user_id=user_id,

        experiment_id=experiment["experiment_id"],

        parameters=parameters,

        progress_callback=progress_callback,

        cancel_callback=cancel_callback
    )


# ==================================================
# Проверка права запроса на отмену
# ==================================================

def authorize_experiment_cancellation(
    user_id,
    experiment_id
):
    """
    Проверка возможности отмены.

    Функция проверяет права, но сама
    не останавливает выполняющийся эксперимент.
    """

    user = get_experiment_user(user_id)

    require_run_permission(user)

    experiment = get_experiment(
        experiment_id=experiment_id,

        user_id=(
            None
            if user.has_role("admin")
            else user.id
        )
    )

    if not can_cancel_experiment(
        user,
        experiment
    ):

        raise ExperimentPermissionError(
            "Невозможно отменить этот эксперимент."
        )

    return experiment


# ==================================================
# Подготовка данных для экспорта
# ==================================================

def get_experiment_export_data(
    user_id,
    experiment_id
):
    """Получение полного набора данных для экспорта."""

    experiment = get_accessible_experiment(
        user_id=user_id,

        experiment_id=experiment_id
    )

    if experiment["status"] != (
        ExperimentStatus.COMPLETED.value
    ):

        raise ExperimentServiceError(
            "Экспорт доступен только для "
            "завершённых экспериментов."
        )

    measurements = (
        get_accessible_experiment_measurements(
            user_id=user_id,

            experiment_id=experiment_id
        )
    )

    return {
        "experiment": experiment,

        "measurements": measurements
    }


# ==================================================
# Журналирование экспорта
# ==================================================

def register_experiment_export(
    user_id,
    experiment_id,
    export_format
):
    """Регистрация формирования файла экспорта."""

    experiment = get_accessible_experiment(
        user_id=user_id,

        experiment_id=experiment_id
    )

    if experiment["status"] != (
        ExperimentStatus.COMPLETED.value
    ):

        raise ExperimentServiceError(
            "Эксперимент ещё не завершён."
        )

    if export_format not in (
        "csv",
        "json"
    ):

        raise ExperimentServiceError(
            "Неподдерживаемый формат экспорта."
        )

    write_experiment_audit(
        user_id=user_id,

        action="experiment_export",

        experiment_id=experiment_id,

        details={
            "format": export_format,

            "measurements_count": (
                experiment["measurements_count"]
            )
        }
    )

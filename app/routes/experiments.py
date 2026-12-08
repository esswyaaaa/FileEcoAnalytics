
"""Маршруты исследовательского модуля."""

from io import BytesIO

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    request,
    flash,
    abort,
    jsonify,
    current_app,
    send_file
)

from flask_login import (
    login_required,
    current_user
)

from app.forms.experiments import (
    ExperimentForm,
    ExperimentCancelForm
)

from app.services.experiments.constants import (
    OperationType,
    OPERATION_LABELS,
    OPERATION_DESCRIPTIONS,
    OPERATION_ICONS,
    ExperimentStatus,
    EXPERIMENT_STATUS_LABELS,
    EXPERIMENT_STAGE_LABELS
)

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.repository import (
    ExperimentNotFoundError
)

from app.services.experiments.service import (
    ExperimentPermissionError,
    can_view_experiments,
    can_run_experiments,
    can_cancel_experiment,
    get_accessible_experiment,
    get_accessible_experiment_history,
    get_accessible_experiment_overview
)

from app.services.experiments.tasks import (
    start_background_experiment,
    request_experiment_cancellation,
    has_active_experiment,
    is_experiment_active,
    is_cancellation_requested
)

from app.services.experiments.export import (
    EXPORT_FORMATS,
    ExperimentExportError,
    export_experiment
)


# ==================================================
# Blueprint
# ==================================================

experiments_bp = Blueprint(
    "experiments",
    __name__,
    url_prefix="/experiments"
)


# ==================================================
# Проверка прав доступа
# ==================================================

def require_read_access():

    if not can_view_experiments(current_user):

        abort(403)


def require_run_access():

    if not can_run_experiments(current_user):

        abort(403)


# ==================================================
# Общие данные интерфейса
# ==================================================

def get_interface_context():
    """Общие параметры страниц экспериментов."""

    config = current_app.config

    return {

        "operation_types": tuple(
            OperationType
        ),

        "operation_labels": OPERATION_LABELS,

        "operation_descriptions": (
            OPERATION_DESCRIPTIONS
        ),

        "operation_icons": OPERATION_ICONS,

        "status_labels": (
            EXPERIMENT_STATUS_LABELS
        ),

        "stage_labels": (
            EXPERIMENT_STAGE_LABELS
        ),

        "can_run": can_run_experiments(
            current_user
        ),

        "active_experiment": (
            has_active_experiment()
        ),

        "limits": {

            "min_file_count": config[
                "BENCHMARK_MIN_FILE_COUNT"
            ],

            "max_file_count": config[
                "BENCHMARK_MAX_FILE_COUNT"
            ],

            "max_datasets": config[
                "BENCHMARK_MAX_DATASETS"
            ],

            "min_file_size": config[
                "BENCHMARK_MIN_FILE_SIZE"
            ],

            "max_file_size": config[
                "BENCHMARK_MAX_FILE_SIZE"
            ],

            "min_repetitions": config[
                "BENCHMARK_MIN_REPETITIONS"
            ],

            "max_repetitions": config[
                "BENCHMARK_MAX_REPETITIONS"
            ],

            "max_measurements": config[
                "BENCHMARK_MAX_MEASUREMENTS"
            ],

            "max_dataset_bytes": config[
                "BENCHMARK_MAX_DATASET_BYTES"
            ]

        }

    }


# ==================================================
# Главная страница исследовательского модуля
# ==================================================

def render_experiment_index(
    form,
    status_code=200
):

    overview = None

    recent_experiments = []

    storage_available = True

    try:

        overview = (
            get_accessible_experiment_overview(
                current_user.id
            )
        )

        history = (
            get_accessible_experiment_history(
                user_id=current_user.id,
                page=1,
                per_page=5
            )
        )

        recent_experiments = history["items"]

    except ExperimentPermissionError:

        abort(403)

    except BenchmarkError:

        storage_available = False

        current_app.logger.exception(
            "Не удалось загрузить "
            "сводку экспериментов."
        )

    return render_template(

        "experiments/index.html",

        form=form,

        overview=overview,

        recent_experiments=recent_experiments,

        storage_available=storage_available,

        **get_interface_context()

    ), status_code


@experiments_bp.get("/")
@login_required
def index():

    require_read_access()

    form = ExperimentForm()

    return render_experiment_index(
        form
    )


# ==================================================
# Запуск эксперимента
# ==================================================

@experiments_bp.post("/run")
@login_required
def run():

    require_run_access()

    form = ExperimentForm()

    if not form.validate_on_submit():

        flash(
            "Проверьте параметры эксперимента.",
            "warning"
        )

        return render_experiment_index(
            form,
            status_code=400
        )

    try:

        experiment = (
            start_background_experiment(
                user_id=current_user.id,
                parameters=form.parameters,
                title=form.title.data
            )
        )

    except ExperimentPermissionError:

        abort(403)

    except BenchmarkError as error:

        flash(
            str(error),
            "danger"
        )

        return render_experiment_index(
            form,
            status_code=400
        )

    flash(
        "Эксперимент успешно запущен.",
        "success"
    )

    return redirect(
        url_for(
            "experiments.result",
            experiment_id=(
                experiment["experiment_id"]
            )
        )
    )


# ==================================================
# История экспериментов
# ==================================================

@experiments_bp.get("/history")
@login_required
def history():

    require_read_access()

    page = request.args.get(
        "page",
        default=1,
        type=int
    )

    page = max(1, page)

    status = request.args.get(
        "status",
        ""
    )

    allowed_statuses = {

        item.value

        for item in ExperimentStatus

    }

    if status and status not in allowed_statuses:

        abort(400)

    try:

        history_data = (
            get_accessible_experiment_history(
                user_id=current_user.id,
                status=status or None,
                page=page
            )
        )

        overview = (
            get_accessible_experiment_overview(
                current_user.id
            )
        )

    except ExperimentPermissionError:

        abort(403)

    except BenchmarkError:

        current_app.logger.exception(
            "Ошибка загрузки истории экспериментов."
        )

        abort(503)

    if page > max(
        1,
        history_data["pages"]
    ):

        return redirect(
            url_for(
                "experiments.history",

                page=max(
                    1,
                    history_data["pages"]
                ),

                status=status
            )
        )

    return render_template(

        "experiments/history.html",

        history=history_data,

        overview=overview,

        selected_status=status,

        **get_interface_context()

    )


# ==================================================
# Получение доступного эксперимента
# ==================================================

def load_experiment(experiment_id):

    require_read_access()

    # Идентификатор эксперимента представляет
    # собой UUID в формате из 32 шестнадцатеричных
    # символов.

    if (
        len(experiment_id) != 32

        or any(
            character not in "0123456789abcdef"
            for character in experiment_id
        )
    ):

        abort(404)

    try:

        return get_accessible_experiment(

            user_id=current_user.id,

            experiment_id=experiment_id

        )

    except ExperimentNotFoundError:

        abort(404)

    except ExperimentPermissionError:

        abort(403)

    except BenchmarkError:

        current_app.logger.exception(
            "Ошибка получения эксперимента."
        )

        abort(503)


# ==================================================
# Страница результатов
# ==================================================

@experiments_bp.get("/<experiment_id>")
@login_required
def result(experiment_id):

    experiment = load_experiment(
        experiment_id
    )

    cancel_form = ExperimentCancelForm()

    active = is_experiment_active(
        experiment_id
    )

    can_export = (

        experiment.get("status")
        == ExperimentStatus.COMPLETED.value

        and bool(
            experiment.get("measurements_saved")
        )

        and bool(
            experiment.get("statistics")
        )

    )

    return render_template(

        "experiments/result.html",

        experiment=experiment,

        statistics=experiment.get(
            "statistics"
        ),

        cancel_form=cancel_form,

        task_active=active,

        cancellation_requested=(
            is_cancellation_requested(
                experiment_id
            )
        ),

        can_cancel=(

            active

            and can_cancel_experiment(
                current_user,
                experiment
            )

        ),

        can_export=can_export,

        **get_interface_context()

    )


# ==================================================
# API получения прогресса
# ==================================================

@experiments_bp.get(
    "/<experiment_id>/progress"
)
@login_required
def progress(experiment_id):

    experiment = load_experiment(
        experiment_id
    )

    status = experiment["status"]

    active = is_experiment_active(
        experiment_id
    )

    finished = status in (

        ExperimentStatus.COMPLETED.value,

        ExperimentStatus.FAILED.value,

        ExperimentStatus.CANCELLED.value

    )

    response = jsonify({

        "experiment_id": experiment_id,

        "status": status,

        "status_title": experiment.get(
            "status_title"
        ),

        "progress": experiment.get(
            "progress"
        ) or {},

        "finished": finished,

        "task_active": active,

        "cancellation_requested": (
            is_cancellation_requested(
                experiment_id
            )
        ),

        "can_cancel": (

            active

            and can_cancel_experiment(
                current_user,
                experiment
            )

        ),

        "error_message": experiment.get(
            "error_message"
        ),

        "result_url": url_for(

            "experiments.result",

            experiment_id=experiment_id

        )

    })

    response.headers["Cache-Control"] = (
        "no-store"
    )

    return response


# ==================================================
# Отмена эксперимента
# ==================================================

@experiments_bp.post(
    "/<experiment_id>/cancel"
)
@login_required
def cancel(experiment_id):

    require_run_access()

    form = ExperimentCancelForm()

    if not form.validate_on_submit():

        abort(400)

    try:

        request_experiment_cancellation(

            user_id=current_user.id,

            experiment_id=experiment_id

        )

    except ExperimentNotFoundError:

        abort(404)

    except ExperimentPermissionError:

        abort(403)

    except BenchmarkError as error:

        flash(
            str(error),
            "warning"
        )

    else:

        flash(
            "Запрос отмены отправлен. "
            "Ожидайте остановки эксперимента.",
            "info"
        )

    return redirect(
        url_for(

            "experiments.result",

            experiment_id=experiment_id

        )
    )


# ==================================================
# Экспорт результатов эксперимента
# ==================================================

@experiments_bp.get(
    "/<experiment_id>/export/<export_format>"
)
@login_required
def export(experiment_id, export_format):
    """
    Выгрузка результатов завершённого эксперимента.

    Поддерживаемые варианты:
    - measurements: исходные измерения CSV;
    - statistics: сводная статистика CSV;
    - json: полный отчёт JSON.
    """

    require_read_access()


    # Проверка запрошенного формата.

    if export_format not in EXPORT_FORMATS:

        abort(404)


    # Проверка существования эксперимента
    # и прав доступа текущего пользователя.

    experiment = load_experiment(
        experiment_id
    )


    # Экспорт разрешён только после
    # успешного завершения исследования.

    if (
        experiment.get("status")
        != ExperimentStatus.COMPLETED.value
    ):

        flash(
            "Экспорт доступен только "
            "для завершённых экспериментов.",
            "warning"
        )

        return redirect(
            url_for(
                "experiments.result",
                experiment_id=experiment_id
            )
        )


    # Проверка наличия сохранённых результатов.

    if (
        not experiment.get("measurements_saved")

        or not experiment.get("statistics")
    ):

        flash(
            "Результаты эксперимента "
            "недоступны для экспорта.",
            "warning"
        )

        return redirect(
            url_for(
                "experiments.result",
                experiment_id=experiment_id
            )
        )


    # HEAD-запрос не должен формировать отчёт
    # и создавать запись об экспорте.

    if request.method == "HEAD":

        abort(405)


    # Формирование файла и регистрация
    # действия в журнале аудита.

    try:

        export_file = export_experiment(

            user_id=current_user.id,

            experiment_id=experiment_id,

            export_format=export_format

        )

    except ExperimentNotFoundError:

        abort(404)

    except ExperimentPermissionError:

        abort(403)

    except ExperimentExportError:

        current_app.logger.exception(
            "Ошибка формирования файла "
            "результатов эксперимента."
        )

        flash(
            "Не удалось сформировать "
            "файл результатов эксперимента.",
            "danger"
        )

        return redirect(
            url_for(
                "experiments.result",
                experiment_id=experiment_id
            )
        )

    except BenchmarkError:

        current_app.logger.exception(
            "Ошибка получения данных "
            "или регистрации экспорта."
        )

        abort(503)


    # Передача файла непосредственно браузеру.
    # Временные файлы на диске не создаются.

    response = send_file(

        BytesIO(export_file.content),

        mimetype=export_file.mimetype,

        as_attachment=True,

        download_name=export_file.filename,

        conditional=False,

        etag=False,

        max_age=0

    )


    # Запрет кэширования результатов исследования.

    response.headers["Cache-Control"] = (
        "no-store, private, max-age=0"
    )

    response.headers["Pragma"] = (
        "no-cache"
    )

    response.headers["Expires"] = "0"

    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )

    return response

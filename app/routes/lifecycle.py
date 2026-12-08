"""Маршруты управления жизненным циклом данных."""

from datetime import datetime, time
from app.utils.datetime_utils import MOSCOW_TZ

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from flask_login import current_user
from flask_wtf import FlaskForm

from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import (
    LifecycleRequest,
)

from app.forms.lifecycle import (
    RetentionPolicyForm,
    RetentionPolicyStateForm,
    LifecycleRequestForm,
    LifecycleApproveForm,
    LifecycleRejectForm,
    LifecycleCancelForm,
    LifecycleExecuteForm,
    RetentionAutomationForm,
    ExpirationFilterForm,
    LifecycleRequestFilterForm,
    ArchiveFilterForm,
    LifecycleAuditFilterForm,
)

from app.services.lifecycle.constants import (
    LifecycleAction,
)

from app.services.lifecycle.categories import (
    is_eligible_for_lifecycle,
)

from app.services.lifecycle.permissions import (
    lifecycle_access_required,
    lifecycle_permission_required,
    get_lifecycle_permissions,
    get_request_permissions,
    can_manage_policies,
    can_create_requests,
    can_approve_requests,
    can_execute_requests,
    can_run_automation,
    can_view_audit,
    can_view_request,
    can_view_all_objects,
    can_create_request_for_file,
)

from app.services.lifecycle.policies import (
    RetentionPolicyError,
    RetentionPolicyPermissionError,
    RetentionPolicyNotFoundError,
    RetentionPolicyDatabaseError,
    get_retention_policies,
    get_retention_policy,
    get_retention_policy_overview,
    create_retention_policy,
    update_retention_policy,
    set_retention_policy_active,
)

from app.services.lifecycle.expiration import (
    ExpirationError,
    ExpirationPermissionError,
    ExpirationSourceNotFoundError,
    ExpirationDatabaseError,
    get_expiration_report,
    get_accessible_file_objects,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    LifecycleNotFoundError,
    LifecycleConflictError,
    create_manual_request,
    create_recommendation_request,
    create_retention_request,
    get_lifecycle_request,
    get_active_request,
)

from app.services.lifecycle.decisions import (
    approve_request,
    reject_request,
    cancel_request,
    get_available_request_actions,
)

from app.services.lifecycle.archiving import (
    execute_archive_request,
)

from app.services.lifecycle.deletion import (
    execute_deletion_request,
)

from app.services.lifecycle.automation import (
    get_retention_automation_overview,
    run_retention_automation,
    preview_retention_automation,
)

from app.services.lifecycle.overview import (
    get_lifecycle_overview,
    get_accessible_sources,
    get_archived_objects,
    get_archive_overview,
    build_accessible_requests_query,
)

from app.services.lifecycle.audit import (
    AUDIT_ACTION_TITLES,
    get_lifecycle_audit_logs,
    get_lifecycle_audit_overview,
    get_request_timeline,
)


# ==================================================
# Настройка Blueprint
# ==================================================

lifecycle_bp = Blueprint(
    "lifecycle",
    __name__,
    url_prefix="/lifecycle",
)

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_NUMBER = 100000

MOSCOW_TIMEZONE = MOSCOW_TZ


# ==================================================
# Вспомогательные функции
# ==================================================

def get_page_number():
    """Получение номера страницы."""

    raw_page = request.args.get(
        "page",
        "1"
    )

    try:
        page = int(raw_page)

    except (ValueError, TypeError):
        abort(400)

    if not 1 <= page <= MAX_PAGE_NUMBER:
        abort(400)

    return page


def get_optional_source_id():
    """Получение идентификатора источника."""

    raw_value = request.args.get(
        "source_id"
    )

    if raw_value in (None, "", "0"):
        return None

    try:
        source_id = int(raw_value)

    except (ValueError, TypeError):
        abort(400)

    if source_id <= 0:
        abort(400)

    return source_id


def get_required_form_id(field_name):
    """Получение обязательного идентификатора."""

    value = request.form.get(
        field_name,
        type=int
    )

    if value is None or value <= 0:
        abort(400)

    return value


def flash_form_errors(form):
    """Вывод ошибок заполнения формы."""

    for field_name, errors in form.errors.items():

        field = getattr(
            form,
            field_name,
            None
        )

        label = (
            field.label.text
            if field is not None
            else field_name
        )

        for error in errors:

            flash(
                f"{label}: {error}",
                "error"
            )


def validate_filter_form(form):
    """Проверка GET-фильтров."""

    if not form.validate():
        flash_form_errors(form)
        abort(400)

    return form


def validate_post_form(form):
    """Проверка формы изменения данных."""

    if form.validate_on_submit():
        return True

    flash_form_errors(form)

    return False


def validate_source_selection(source_id, sources):
    """Проверка доступности выбранного источника."""

    if source_id is None:
        return

    if not any(
        source.id == source_id
        for source in sources
    ):
        abort(404)


def get_request_or_abort(request_id):
    """Получение запроса со строгой проверкой доступа."""

    lifecycle_request = get_lifecycle_request(
        user_id=current_user.id,
        request_id=request_id,
    )

    if not can_view_request(
        current_user,
        lifecycle_request
    ):
        abort(403)

    return lifecycle_request


def redirect_to_request(request_id):
    """Переход к карточке запроса."""

    return redirect(
        url_for(
            "lifecycle.request_detail",
            request_id=request_id
        )
    )


def get_available_files(source_id=None):
    """Получение файлов для создания запросов."""

    file_objects = get_accessible_file_objects(
        user_id=current_user.id,
        source_id=source_id,
    )

    available_files = []

    for file_object in file_objects:

        if not is_eligible_for_lifecycle(
            file_object
        ):
            continue

        if not can_create_request_for_file(
            current_user,
            file_object
        ):
            continue

        if get_active_request(
            file_object.id
        ) is not None:
            continue

        available_files.append(
            file_object
        )

    available_files.sort(
        key=lambda item: (
            item.source.name.casefold(),
            item.relative_path.casefold(),
            item.id,
        )
    )

    return available_files


def flash_execution_result(
    request_id,
    success_message,
):
    """Отображение фактического результата операции."""

    # Загружаем актуальное состояние из базы данных.

    db.session.expire_all()

    lifecycle_request = db.session.get(
        LifecycleRequest,
        request_id,
    )

    if lifecycle_request is None:

        flash(
            "Не удалось получить итоговое "
            "состояние запроса.",
            "warning"
        )

        return

    status = lifecycle_request.status

    if status == "completed":

        flash(
            success_message,
            "success"
        )

    elif status == "reconciliation_required":

        flash(
            "Операция требует проверки согласованности "
            "каталога и файловой системы. "
            "Не повторяйте операцию до завершения проверки.",
            "warning"
        )

    elif status == "failed":

        flash(
            "Операция завершилась ошибкой. "
            "Изучите карточку запроса и журнал операций.",
            "error"
        )

    elif status == "executing":

        flash(
            "Исполнение запроса начато, "
            "но его завершение не подтверждено.",
            "warning"
        )

    else:

        flash(
            "Успешное завершение операции "
            "не подтверждено.",
            "warning"
        )


def build_date_boundary(value, end=False):
    """Преобразование даты фильтра из московского времени."""

    if value is None:
        return None

    boundary = (
        time.max
        if end
        else time.min
    )

    return datetime.combine(
        value,
        boundary,
        tzinfo=MOSCOW_TIMEZONE,
    )


# ==================================================
# Общий контекст шаблонов
# ==================================================

@lifecycle_bp.context_processor
def inject_lifecycle_context():
    """Общие полномочия для интерфейса модуля."""

    return {
        "lifecycle_permissions": (
            get_lifecycle_permissions(
                current_user
            )
        ),
    }


# ==================================================
# Обработка ошибок
# ==================================================

@lifecycle_bp.errorhandler(LifecyclePermissionError)
@lifecycle_bp.errorhandler(RetentionPolicyPermissionError)
@lifecycle_bp.errorhandler(ExpirationPermissionError)
def handle_permission_error(error):

    db.session.rollback()

    abort(403)


@lifecycle_bp.errorhandler(LifecycleNotFoundError)
@lifecycle_bp.errorhandler(RetentionPolicyNotFoundError)
@lifecycle_bp.errorhandler(ExpirationSourceNotFoundError)
def handle_not_found_error(error):

    db.session.rollback()

    abort(404)


@lifecycle_bp.errorhandler(SQLAlchemyError)
@lifecycle_bp.errorhandler(RetentionPolicyDatabaseError)
@lifecycle_bp.errorhandler(ExpirationDatabaseError)
def handle_database_error(error):

    db.session.rollback()

    current_app.logger.error(
        "Ошибка базы данных в модуле жизненного цикла.",
        exc_info=(
            type(error),
            error,
            error.__traceback__,
        )
    )

    abort(503)


@lifecycle_bp.errorhandler(LifecycleConflictError)
def handle_conflict_error(error):

    db.session.rollback()

    return render_template(
        "lifecycle/error.html",
        error_title="Конфликт состояния данных",
        error_message=str(error),
    ), 409


@lifecycle_bp.errorhandler(LifecycleRequestError)
@lifecycle_bp.errorhandler(RetentionPolicyError)
@lifecycle_bp.errorhandler(ExpirationError)
def handle_lifecycle_error(error):

    db.session.rollback()

    return render_template(
        "lifecycle/error.html",
        error_title="Не удалось выполнить операцию",
        error_message=str(error),
    ), 400


# ==================================================
# Главная страница
# ==================================================

@lifecycle_bp.get("/")
@lifecycle_access_required
def index():
    """Главная страница жизненного цикла."""

    sources = get_accessible_sources(
        user_id=current_user.id
    )

    source_id = get_optional_source_id()

    validate_source_selection(
        source_id,
        sources
    )

    overview = get_lifecycle_overview(
        user_id=current_user.id,
        source_id=source_id,
    )

    return render_template(
        "lifecycle/index.html",
        overview=overview,
        sources=sources,
        source_id=source_id,
        active_tab="overview",
    )


# ==================================================
# Правила хранения
# ==================================================

@lifecycle_bp.get("/policies")
@lifecycle_access_required
def policies():
    """Реестр правил хранения."""

    policy_items = get_retention_policies(
        user_id=current_user.id
    )

    overview = get_retention_policy_overview(
        user_id=current_user.id
    )

    state_form = RetentionPolicyStateForm()

    return render_template(
        "lifecycle/policies.html",
        policies=policy_items,
        overview=overview,
        state_form=state_form,
        active_tab="policies",
    )


@lifecycle_bp.route(
    "/policies/create",
    methods=["GET", "POST"]
)
@lifecycle_permission_required(can_manage_policies)
def create_policy():
    """Создание правила хранения."""

    form = RetentionPolicyForm()

    if form.validate_on_submit():

        policy = create_retention_policy(
            user_id=current_user.id,
            **form.build_policy_data(),
        )

        flash(
            f"Правило «{policy.name}» создано.",
            "success"
        )

        return redirect(
            url_for("lifecycle.policies")
        )

    return render_template(
        "lifecycle/policy_form.html",
        form=form,
        policy=None,
        mode="create",
        active_tab="policies",
    )


@lifecycle_bp.route(
    "/policies/<int:policy_id>/edit",
    methods=["GET", "POST"]
)
@lifecycle_permission_required(can_manage_policies)
def edit_policy(policy_id):
    """Редактирование правила хранения."""

    policy = get_retention_policy(
        user_id=current_user.id,
        policy_id=policy_id,
    )

    form = RetentionPolicyForm(
        obj=policy
    )

    if form.validate_on_submit():

        update_retention_policy(
            user_id=current_user.id,
            policy_id=policy_id,
            **form.build_policy_data(),
        )

        flash(
            "Правило хранения обновлено.",
            "success"
        )

        return redirect(
            url_for("lifecycle.policies")
        )

    return render_template(
        "lifecycle/policy_form.html",
        form=form,
        policy=policy,
        mode="edit",
        active_tab="policies",
    )


@lifecycle_bp.post(
    "/policies/<int:policy_id>/state"
)
@lifecycle_permission_required(can_manage_policies)
def change_policy_state(policy_id):
    """Активация или отключение правила."""

    form = RetentionPolicyStateForm()

    if not validate_post_form(form):

        return redirect(
            url_for("lifecycle.policies")
        )

    is_active = form.get_active_state()

    set_retention_policy_active(
        user_id=current_user.id,
        policy_id=policy_id,
        is_active=is_active,
    )

    flash(
        (
            "Правило хранения активировано."
            if is_active
            else "Правило хранения отключено."
        ),
        "success"
    )

    return redirect(
        url_for("lifecycle.policies")
    )


# ==================================================
# Сроки хранения
# ==================================================

@lifecycle_bp.get("/expiration")
@lifecycle_access_required
def expiration():
    """Отчёт о сроках хранения файлов."""

    sources = get_accessible_sources(
        user_id=current_user.id
    )

    form = ExpirationFilterForm(
        formdata=request.args
        if request.args
        else None
    )

    form.set_source_choices(sources)

    if request.args:
        validate_filter_form(form)

    source_id = form.get_source_id()

    validate_source_selection(
        source_id,
        sources
    )

    report = get_expiration_report(
        user_id=current_user.id,
        source_id=source_id,
        warning_days=form.warning_days.data,
        status=form.status.data or None,
    )

    results = report["results"]

    category = form.category.data

    if category:

        results = [
            item
            for item in results
            if item["category"] == category
        ]

    search = (
        form.search.data or ""
    ).casefold()

    if search:

        results = [
            item
            for item in results
            if (
                search in str(
                    item.get("name") or ""
                ).casefold()

                or search in str(
                    item.get("relative_path") or ""
                ).casefold()

                or search in str(
                    item.get("policy_name") or ""
                ).casefold()
            )
        ]

    report["results"] = results

    report["results_count"] = len(
        results
    )

    return render_template(
        "lifecycle/expiration.html",
        form=form,
        report=report,
        results=results,
        sources=sources,
        action_form=FlaskForm(),
        active_tab="expiration",
    )


# ==================================================
# Реестр запросов
# ==================================================

@lifecycle_bp.get("/requests")
@lifecycle_access_required
def requests():
    """Реестр запросов жизненного цикла."""

    sources = get_accessible_sources(
        user_id=current_user.id
    )

    form = LifecycleRequestFilterForm(
        formdata=request.args
        if request.args
        else None
    )

    form.set_source_choices(sources)

    if request.args:
        validate_filter_form(form)

    source_id = form.get_source_id()

    validate_source_selection(
        source_id,
        sources
    )

    query = build_accessible_requests_query(
        user=current_user,
        source_id=source_id,
    )

    # Дополнительная строгая проверка владельца.

    if not can_view_all_objects(current_user):

        query = query.filter(
            LifecycleRequest.source_owner_id
            == current_user.id,

            or_(
                ~LifecycleRequest.source.has(),

                LifecycleRequest.source.has(
                    owner_id=current_user.id
                ),
            ),
        )

    if form.action.data:

        query = query.filter(
            LifecycleRequest.action
            == form.action.data
        )

    if form.status.data:

        query = query.filter(
            LifecycleRequest.status
            == form.status.data
        )

    if form.origin.data:

        query = query.filter(
            LifecycleRequest.origin
            == form.origin.data
        )

    search = form.search.data

    if search:

        query = query.filter(
            or_(
                LifecycleRequest.file_name.icontains(
                    search,
                    autoescape=True
                ),

                LifecycleRequest.relative_path.icontains(
                    search,
                    autoescape=True
                ),

                LifecycleRequest.source_name.icontains(
                    search,
                    autoescape=True
                ),

                LifecycleRequest.reason.icontains(
                    search,
                    autoescape=True
                ),

                LifecycleRequest.checksum.icontains(
                    search,
                    autoescape=True
                ),
            )
        )

    pagination = (
        query.order_by(
            LifecycleRequest.requested_at.desc(),
            LifecycleRequest.id.desc(),
        )
        .paginate(
            page=get_page_number(),
            per_page=DEFAULT_PAGE_SIZE,
            error_out=False,
        )
    )

    return render_template(
        "lifecycle/requests.html",
        form=form,
        requests=pagination.items,
        pagination=pagination,
        sources=sources,
        active_tab="requests",
    )


# ==================================================
# Создание ручного запроса
# ==================================================

@lifecycle_bp.route(
    "/requests/create",
    methods=["GET", "POST"]
)
@lifecycle_permission_required(can_create_requests)
def create_request():
    """Создание ручного запроса."""

    form = LifecycleRequestForm()

    available_files = get_available_files()

    form.set_file_choices(
        available_files
    )

    if request.method == "GET":

        selected_file_id = request.args.get(
            "file_object_id",
            type=int
        )

        if selected_file_id is not None:

            if not any(
                item.id == selected_file_id
                for item in available_files
            ):
                abort(404)

            form.file_object_id.data = (
                selected_file_id
            )

        selected_action = request.args.get(
            "action"
        )

        if selected_action in (
            LifecycleAction.ARCHIVE.value,
            LifecycleAction.DELETE.value,
        ):

            form.action.data = selected_action

    if form.validate_on_submit():

        lifecycle_request = create_manual_request(
            user_id=current_user.id,
            **form.build_request_data(),
        )

        flash(
            "Запрос создан и направлен "
            "на согласование.",
            "success"
        )

        return redirect_to_request(
            lifecycle_request.id
        )

    return render_template(
        "lifecycle/request_form.html",
        form=form,
        available_files=available_files,
        active_tab="requests",
    )


# ==================================================
# Карточка запроса
# ==================================================

@lifecycle_bp.get(
    "/requests/<int:request_id>"
)
@lifecycle_access_required
def request_detail(request_id):
    """Подробные сведения о запросе."""

    lifecycle_request = get_request_or_abort(
        request_id
    )

    permissions = get_request_permissions(
        current_user,
        lifecycle_request
    )

    available_actions = (
        get_available_request_actions(
            user_id=current_user.id,
            request_id=request_id,
        )
    )

    timeline = get_request_timeline(
        user_id=current_user.id,
        request_id=request_id,
    )

    return render_template(
        "lifecycle/request_detail.html",
        lifecycle_request=lifecycle_request,
        permissions=permissions,
        available_actions=available_actions,
        timeline=timeline,
        approve_form=LifecycleApproveForm(),
        reject_form=LifecycleRejectForm(),
        cancel_form=LifecycleCancelForm(),
        execute_form=LifecycleExecuteForm(
            expected_action=lifecycle_request.action
        ),
        active_tab="requests",
    )


# ==================================================
# Согласование запроса
# ==================================================

@lifecycle_bp.post(
    "/requests/<int:request_id>/approve"
)
@lifecycle_permission_required(can_approve_requests)
def approve(request_id):
    """Подтверждение запроса дата-стюардом."""

    lifecycle_request = get_request_or_abort(
        request_id
    )

    permissions = get_request_permissions(
        current_user,
        lifecycle_request
    )

    if not permissions["can_approve"]:
        abort(409)

    form = LifecycleApproveForm()

    if not validate_post_form(form):

        return redirect_to_request(
            request_id
        )

    approve_request(
        user_id=current_user.id,
        request_id=request_id,
        comment=form.comment.data,
    )

    flash(
        "Запрос подтверждён и доступен "
        "для исполнения администратором.",
        "success"
    )

    return redirect_to_request(
        request_id
    )


# ==================================================
# Отклонение запроса
# ==================================================

@lifecycle_bp.post(
    "/requests/<int:request_id>/reject"
)
@lifecycle_permission_required(can_approve_requests)
def reject(request_id):
    """Отклонение запроса дата-стюардом."""

    lifecycle_request = get_request_or_abort(
        request_id
    )

    permissions = get_request_permissions(
        current_user,
        lifecycle_request
    )

    if not permissions["can_reject"]:
        abort(409)

    form = LifecycleRejectForm()

    if not validate_post_form(form):

        return redirect_to_request(
            request_id
        )

    reject_request(
        user_id=current_user.id,
        request_id=request_id,
        comment=form.comment.data,
    )

    flash(
        "Запрос отклонён.",
        "success"
    )

    return redirect_to_request(
        request_id
    )


# ==================================================
# Отмена запроса
# ==================================================

@lifecycle_bp.post(
    "/requests/<int:request_id>/cancel"
)
@lifecycle_permission_required(can_create_requests)
def cancel(request_id):
    """Отмена запроса до исполнения."""

    lifecycle_request = get_request_or_abort(
        request_id
    )

    permissions = get_request_permissions(
        current_user,
        lifecycle_request
    )

    if not permissions["can_cancel"]:
        abort(403)

    form = LifecycleCancelForm()

    if not validate_post_form(form):

        return redirect_to_request(
            request_id
        )

    cancel_request(
        user_id=current_user.id,
        request_id=request_id,
        reason=form.reason.data,
    )

    flash(
        "Запрос отменён.",
        "success"
    )

    return redirect_to_request(
        request_id
    )


# ==================================================
# Физическое исполнение запроса
# ==================================================

@lifecycle_bp.post(
    "/requests/<int:request_id>/execute"
)
@lifecycle_permission_required(can_execute_requests)
def execute(request_id):
    """Исполнение подтверждённой операции."""

    lifecycle_request = get_request_or_abort(
        request_id
    )

    permissions = get_request_permissions(
        current_user,
        lifecycle_request
    )

    if not permissions["can_execute"]:
        abort(409)

    form = LifecycleExecuteForm(
        expected_action=lifecycle_request.action
    )

    if not validate_post_form(form):

        return redirect_to_request(
            request_id
        )

    if lifecycle_request.action == (
        LifecycleAction.DELETE.value
    ):

        # Дополнительная обязательная проверка.
        # Optional в WTForms может пропустить
        # пользовательский валидатор пустого поля.

        if form.confirmation_text.data != "УДАЛИТЬ":

            flash(
                "Введите контрольное слово УДАЛИТЬ.",
                "error"
            )

            return redirect_to_request(
                request_id
            )

    try:

        if lifecycle_request.action == (
            LifecycleAction.ARCHIVE.value
        ):

            execute_archive_request(
                user_id=current_user.id,
                request_id=request_id,
            )

            flash_execution_result(
                request_id=request_id,
                success_message="Файл успешно архивирован.",
            )

        elif lifecycle_request.action == (
            LifecycleAction.DELETE.value
        ):

            execute_deletion_request(
                user_id=current_user.id,
                request_id=request_id,
            )

            flash_execution_result(
                request_id=request_id,
                success_message=(
                    "Файл успешно удалён. "
                    "Сведения об операции сохранены."
                ),
            )

        else:

            abort(400)

    except LifecyclePermissionError:

        raise

    except LifecycleNotFoundError:

        raise

    except LifecycleRequestError as error:

        db.session.rollback()

        flash(
            str(error),
            "error"
        )

    return redirect_to_request(
        request_id
    )


# ==================================================
# Запрос из аналитических рекомендаций
# ==================================================

@lifecycle_bp.post(
    "/recommendations/create"
)
@lifecycle_permission_required(can_create_requests)
def create_from_recommendation():
    """Создание запроса из результатов анализа."""

    form = FlaskForm()

    if not form.validate_on_submit():
        abort(400)

    file_object_id = get_required_form_id(
        "file_object_id"
    )

    analysis_id = request.form.get(
        "analysis_id",
        ""
    )

    lifecycle_request = (
        create_recommendation_request(
            user_id=current_user.id,
            file_object_id=file_object_id,
            analysis_id=analysis_id,
        )
    )

    flash(
        "Запрос на основании аналитической "
        "рекомендации создан.",
        "success"
    )

    return redirect_to_request(
        lifecycle_request.id
    )


# ==================================================
# Запрос по правилу хранения
# ==================================================

@lifecycle_bp.post(
    "/retention/create"
)
@lifecycle_permission_required(can_create_requests)
def create_from_retention():
    """Создание запроса по истечении срока."""

    form = FlaskForm()

    if not form.validate_on_submit():
        abort(400)

    file_object_id = get_required_form_id(
        "file_object_id"
    )

    policy_id = get_required_form_id(
        "policy_id"
    )

    lifecycle_request = create_retention_request(
        user_id=current_user.id,
        file_object_id=file_object_id,
        policy_id=policy_id,
    )

    flash(
        "Запрос на архивирование по правилу "
        "хранения создан.",
        "success"
    )

    return redirect_to_request(
        lifecycle_request.id
    )


# ==================================================
# Реестр архивных объектов
# ==================================================

@lifecycle_bp.get("/archives")
@lifecycle_access_required
def archives():
    """Просмотр архивного хранилища."""

    sources = get_accessible_sources(
        user_id=current_user.id
    )

    form = ArchiveFilterForm(
        formdata=request.args
        if request.args
        else None
    )

    form.set_source_choices(sources)

    if request.args:
        validate_filter_form(form)

    source_id = form.get_source_id()

    validate_source_selection(
        source_id,
        sources
    )

    archive_registry = get_archived_objects(
        user_id=current_user.id,
        source_id=source_id,
        status=form.status.data or None,
        search=form.search.data or None,
        page=get_page_number(),
        per_page=DEFAULT_PAGE_SIZE,
    )

    overview = get_archive_overview(
        user_id=current_user.id,
        source_id=source_id,
    )

    return render_template(
        "lifecycle/archives.html",
        form=form,
        archives=archive_registry["items"],
        pagination=archive_registry,
        overview=overview,
        sources=sources,
        active_tab="archives",
    )


# ==================================================
# Автоматическое применение правил
# ==================================================

@lifecycle_bp.route(
    "/automation",
    methods=["GET", "POST"]
)
@lifecycle_permission_required(can_run_automation)
def automation():
    """Пакетное применение правил хранения."""

    sources = get_accessible_sources(
        user_id=current_user.id,
        active_only=True,
    )

    form = RetentionAutomationForm()

    form.set_source_choices(
        sources
    )

    result = None

    if request.method == "GET":

        selected_source_id = (
            get_optional_source_id()
        )

        validate_source_selection(
            selected_source_id,
            sources
        )

        form.source_id.data = (
            selected_source_id or 0
        )

    if form.validate_on_submit():

        source_id = form.get_source_id()

        validate_source_selection(
            source_id,
            sources
        )

        if form.preview.data:

            result = preview_retention_automation(
                user_id=current_user.id,
                source_id=source_id,
                batch_limit=form.batch_limit.data,
            )

            if result.get("status") in (
                "interrupted",
                "completed_with_errors",
            ):

                flash(
                    "Предварительная проверка "
                    "завершена с ошибками. "
                    "Изучите результаты обработки.",
                    "warning"
                )

            else:

                flash(
                    "Предварительная проверка завершена. "
                    "Файлы не изменены.",
                    "info"
                )

        elif form.submit.data:

            result = run_retention_automation(
                user_id=current_user.id,
                source_id=source_id,
                batch_limit=form.batch_limit.data,
                dry_run=False,
            )

            created_requests = result.get(
                "created_requests",
                0
            )

            result_status = result.get(
                "status"
            )

            if result_status in (
                "interrupted",
                "completed_with_errors",
            ):

                flash(
                    "Обработка завершена с ошибками. "
                    f"Создано запросов: {created_requests}.",
                    "warning"
                )

            else:

                flash(
                    "Правила хранения применены. "
                    f"Создано запросов: {created_requests}.",
                    "success"
                )

            if not result.get(
                "audit_saved",
                False
            ):

                flash(
                    "Не удалось подтвердить сохранение "
                    "сводной записи журнала автоматизации.",
                    "warning"
                )

    source_id = form.get_source_id()

    if source_id is not None:

        if not any(
            source.id == source_id
            for source in sources
        ):

            source_id = None

    overview = get_retention_automation_overview(
        user_id=current_user.id,
        source_id=source_id,
    )

    return render_template(
        "lifecycle/automation.html",
        form=form,
        overview=overview,
        result=result,
        sources=sources,
        active_tab="automation",
    )


# ==================================================
# Журнал операций
# ==================================================

@lifecycle_bp.get("/audit")
@lifecycle_permission_required(can_view_audit)
def audit():
    """Просмотр журнала жизненного цикла."""

    form = LifecycleAuditFilterForm(
        formdata=request.args
        if request.args
        else None
    )

    form.set_action_choices(
        [
            {
                "value": action,
                "label": title,
            }

            for action, title
            in AUDIT_ACTION_TITLES.items()
        ]
    )

    if request.args:
        validate_filter_form(form)

    date_from = build_date_boundary(
        form.date_from.data
    )

    date_to = build_date_boundary(
        form.date_to.data,
        end=True,
    )

    audit_registry = get_lifecycle_audit_logs(
        user_id=current_user.id,
        page=get_page_number(),
        per_page=DEFAULT_PAGE_SIZE,
        action=form.action.data or None,
        status=form.status.data or None,
        search=form.search.data or None,
        date_from=date_from,
        date_to=date_to,
    )

    overview = get_lifecycle_audit_overview(
        user_id=current_user.id
    )

    return render_template(
        "lifecycle/audit.html",
        form=form,
        logs=audit_registry["items"],
        pagination=audit_registry,
        overview=overview,
        active_tab="audit",
    )

@lifecycle_bp.route(
    "/automatic-archiving",
    methods=["GET", "POST"],
)
@lifecycle_permission_required(can_execute_requests)
def automatic_archiving():
    """Пакетное исполнение согласованных архивов."""

    import os

    from app.forms.automatic_archiving import (
        AutomaticArchivingForm,
    )

    from app.services.lifecycle.automatic_archiving import (
        get_automatic_archiving_overview,
        run_automatic_archiving,
    )

    sources = get_accessible_sources(
        user_id=current_user.id,
        active_only=True,
    )

    form = AutomaticArchivingForm()

    form.set_source_choices(sources)

    result = None

    source_id = None

    if request.method == "GET":

        source_id = get_optional_source_id()

        validate_source_selection(
            source_id,
            sources,
        )

        form.source_id.data = source_id or 0

    elif form.validate_on_submit():

        source_id = form.get_source_id()

        validate_source_selection(
            source_id,
            sources,
        )

        result = run_automatic_archiving(
            user_id=current_user.id,
            source_id=source_id,
            dry_run=bool(form.preview.data),
            batch_limit=form.batch_limit.data,
        )

        if result["status"] in {
            "interrupted",
            "completed_with_errors",
        }:

            flash(
                "Обработка завершена с проблемами. "
                "Проверьте результаты и журнал.",
                "warning",
            )

        elif result["dry_run"]:

            flash(
                "Предварительная проверка завершена. "
                "Файлы не изменены.",
                "info",
            )

        else:

            flash(
                "Пакет обработан. "
                f"Архивировано: "
                f"{result['completed_archives']}. "
                f"Пропущено: "
                f"{result['skipped_candidates']}.",
                "success",
            )

    overview = get_automatic_archiving_overview(
        user_id=current_user.id,
        source_id=source_id,
    )

    scheduled_enabled = os.environ.get(
        "AUTO_ARCHIVE_SCHEDULED_ENABLED",
        "false",
    ).strip().lower() in {"true", "1"}

    return render_template(
        "lifecycle/automatic_archiving.html",
        form=form,
        overview=overview,
        result=result,
        sources=sources,
        scheduled_enabled=scheduled_enabled,
        active_tab="automation",
    )

from functools import wraps

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort,
    Response,
    current_app,
)

from flask_login import (
    current_user,
    login_required,
)

from sqlalchemy import select

from app.extensions import db

from app.models import AuditLog

from app.forms.administration import (
    UserCreateForm,
    UserEditForm,
    UserStatusForm,
    PasswordResetForm,
    UserFilterForm,
    AuditFilterForm,
    AuditExportForm,
)

from app.services.administration import (
    create_user,
    update_user,
    set_user_active,
    reset_user_password,
    get_users,
    get_user_detail,
    get_roles,
    get_administration_overview,
    get_audit_logs,
    get_audit_detail,
    get_audit_choices,
    get_audit_overview,
    export_audit_csv,
    action_title,
    status_title,
    entity_title,
    format_audit_details,
)

from app.services.administration.constants import (
    PAGE_SIZE,
    ROLE_PERMISSIONS,
)

from app.services.administration.exceptions import (
    AdministrationError,
    AdministrationPermissionError,
    AdministrationNotFoundError,
    AdministrationValidationError,
    AdministrationConflictError,
    AdministrationDatabaseError,
)


administration_bp = Blueprint(
    "administration",
    __name__,
    url_prefix="/administration",
)


def can_manage_users():

    return (
        current_user.is_authenticated
        and current_user.is_active
        and current_user.has_role("admin")
    )


def can_read_audit():

    return (
        current_user.is_authenticated
        and current_user.is_active
        and current_user.has_role(
            "admin",
            "auditor",
        )
    )


def administrator_required(function):

    @wraps(function)
    @login_required
    def wrapper(*args, **kwargs):

        if not can_manage_users():

            abort(403)

        return function(*args, **kwargs)

    return wrapper


def audit_reader_required(function):

    @wraps(function)
    @login_required
    def wrapper(*args, **kwargs):

        if not can_read_audit():

            abort(403)

        return function(*args, **kwargs)

    return wrapper


@administration_bp.context_processor
def administration_context():

    return {
        "administration_permissions": {
            "can_manage": can_manage_users(),
            "can_read_audit": can_read_audit(),
        }
    }


administration_bp.add_app_template_filter(
    action_title,
    "audit_action",
)

administration_bp.add_app_template_filter(
    status_title,
    "audit_status",
)

administration_bp.add_app_template_filter(
    entity_title,
    "audit_entity",
)

administration_bp.add_app_template_filter(
    format_audit_details,
    "audit_details",
)


@administration_bp.route("/")
@administrator_required
def index():

    overview = get_administration_overview(
        current_user.id
    )

    audit_overview = get_audit_overview(
        current_user.id
    )

    latest_logs = db.session.scalars(
        get_audit_logs(
            current_user.id
        ).limit(5)
    ).all()

    return render_template(
        "administration/index.html",
        active_tab="overview",
        overview=overview,
        audit_overview=audit_overview,
        latest_logs=latest_logs,
    )


@administration_bp.route("/users")
@administrator_required
def users():

    form = UserFilterForm(
        request.args
    )

    form.set_role_choices(
        get_roles(current_user.id)
    )

    if not form.validate():

        raise AdministrationValidationError(
            "Некорректные параметры фильтрации."
        )

    statement = get_users(
        actor_id=current_user.id,
        search=form.search.data,
        role_id=form.role_id.data,
        status=form.status.data,
        sort=form.sort.data,
    )

    pagination = db.paginate(
        statement,
        page=max(
            1,
            request.args.get(
                "page",
                1,
                type=int,
            ),
        ),
        per_page=PAGE_SIZE,
        error_out=False,
    )

    return render_template(
        "administration/users.html",
        active_tab="users",
        form=form,
        pagination=pagination,
        users=pagination.items,
    )


@administration_bp.route(
    "/users/create",
    methods=["GET", "POST"],
)
@administrator_required
def user_create():

    form = UserCreateForm()

    roles = get_roles(current_user.id)

    form.set_role_choices(roles)

    if request.method == "GET":

        for role in roles:

            if role.name == "owner":

                form.role_id.data = role.id

                break

    if form.validate_on_submit():

        try:

            user = create_user(
                actor_id=current_user.id,
                username=form.username.data,
                email=form.email.data,
                full_name=form.full_name.data,
                password=form.password.data,
                role_id=form.role_id.data,
            )

        except (
            AdministrationValidationError,
            AdministrationConflictError,
        ) as error:

            flash(str(error), "danger")

        else:

            flash(
                "Пользователь успешно создан.",
                "success",
            )

            return redirect(
                url_for(
                    "administration.user_detail",
                    user_id=user.id,
                )
            )

    return render_template(
        "administration/user_form.html",
        active_tab="users",
        form=form,
        mode="create",
    )


@administration_bp.route(
    "/users/<int:user_id>"
)
@administrator_required
def user_detail(user_id):

    user = get_user_detail(
        current_user.id,
        user_id,
    )

    logs = db.session.scalars(
        select(AuditLog)
        .where(
            AuditLog.entity_type == "user",
            AuditLog.entity_id == user.id,
        )
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc(),
        )
        .limit(10)
    ).all()

    status_form = UserStatusForm()

    status_form.status.data = (
        "inactive"
        if user.is_active
        else "active"
    )

    return render_template(
        "administration/user_detail.html",
        active_tab="users",
        user=user,
        logs=logs,
        status_form=status_form,
    )


@administration_bp.route(
    "/users/<int:user_id>/edit",
    methods=["GET", "POST"],
)
@administrator_required
def user_edit(user_id):

    user = get_user_detail(
        current_user.id,
        user_id,
    )

    form = UserEditForm(obj=user)

    form.set_role_choices(
        get_roles(current_user.id)
    )

    if form.validate_on_submit():

        try:

            update_user(
                actor_id=current_user.id,
                target_id=user_id,
                username=form.username.data,
                email=form.email.data,
                full_name=form.full_name.data,
                role_id=form.role_id.data,
            )

        except (
            AdministrationValidationError,
            AdministrationConflictError,
        ) as error:

            flash(str(error), "danger")

        else:

            flash(
                "Изменения успешно сохранены.",
                "success",
            )

            return redirect(
                url_for(
                    "administration.user_detail",
                    user_id=user_id,
                )
            )

    return render_template(
        "administration/user_form.html",
        active_tab="users",
        form=form,
        mode="edit",
        user=user,
    )


@administration_bp.post(
    "/users/<int:user_id>/status"
)
@administrator_required
def user_status(user_id):

    form = UserStatusForm()

    if not form.validate_on_submit():

        abort(400)

    set_user_active(
        actor_id=current_user.id,
        target_id=user_id,
        is_active=(
            form.status.data == "active"
        ),
    )

    flash(
        "Статус пользователя изменён.",
        "success",
    )

    return redirect(
        url_for(
            "administration.user_detail",
            user_id=user_id,
        )
    )


@administration_bp.route(
    "/users/<int:user_id>/password",
    methods=["GET", "POST"],
)
@administrator_required
def user_password(user_id):

    user = get_user_detail(
        current_user.id,
        user_id,
    )

    form = PasswordResetForm()

    if form.validate_on_submit():

        reset_user_password(
            actor_id=current_user.id,
            target_id=user_id,
            password=form.password.data,
            administrator_password=(
                form.administrator_password.data
            ),
        )

        flash(
            "Пароль пользователя изменён.",
            "success",
        )

        return redirect(
            url_for(
                "administration.user_detail",
                user_id=user_id,
            )
        )

    return render_template(
        "administration/password_form.html",
        active_tab="users",
        user=user,
        form=form,
    )


@administration_bp.route("/roles")
@administrator_required
def roles():

    return render_template(
        "administration/roles.html",
        active_tab="roles",
        roles=get_roles(current_user.id),
        role_permissions=ROLE_PERMISSIONS,
    )


def build_audit_filter():

    form = AuditFilterForm(
        request.args
    )

    form.set_choices(
        get_audit_choices(current_user.id)
    )

    if not form.validate():

        raise AdministrationValidationError(
            "Некорректные параметры журнала."
        )

    return form


def audit_filter_values(form):

    return {
        "search": form.search.data,
        "user_id": form.user_id.data,
        "action": form.action.data,
        "status": form.status.data,
        "entity_type": form.entity_type.data,
        "date_from": form.date_from.data,
        "date_to": form.date_to.data,
        "sort": form.sort.data,
    }


@administration_bp.route("/audit")
@audit_reader_required
def audit():

    form = build_audit_filter()

    statement = get_audit_logs(
        current_user.id,
        **audit_filter_values(form),
    )

    pagination = db.paginate(
        statement,
        page=max(
            1,
            request.args.get(
                "page",
                1,
                type=int,
            ),
        ),
        per_page=PAGE_SIZE,
        error_out=False,
    )

    return render_template(
        "administration/audit.html",
        active_tab="audit",
        form=form,
        export_form=AuditExportForm(),
        overview=get_audit_overview(
            current_user.id
        ),
        pagination=pagination,
        logs=pagination.items,
    )


@administration_bp.route(
    "/audit/<int:log_id>"
)
@audit_reader_required
def audit_detail(log_id):

    record = get_audit_detail(
        current_user.id,
        log_id,
    )

    return render_template(
        "administration/audit_detail.html",
        active_tab="audit",
        record=record,
    )


@administration_bp.post("/audit/export")
@audit_reader_required
def audit_export():

    export_form = AuditExportForm()

    if not export_form.validate_on_submit():

        abort(400)

    form = build_audit_filter()

    content = export_audit_csv(
        current_user.id,
        **audit_filter_values(form),
    )

    return Response(
        content,
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition":
                'attachment; filename="fileeco_audit.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def render_administration_error(
    error,
    status_code,
):

    return render_template(
        "administration/error.html",
        active_tab="",
        error_message=str(error),
        status_code=status_code,
    ), status_code


@administration_bp.errorhandler(
    AdministrationPermissionError
)
def permission_error(error):

    return render_administration_error(
        error,
        403,
    )


@administration_bp.errorhandler(
    AdministrationNotFoundError
)
def not_found_error(error):

    return render_administration_error(
        error,
        404,
    )


@administration_bp.errorhandler(
    AdministrationConflictError
)
def conflict_error(error):

    return render_administration_error(
        error,
        409,
    )


@administration_bp.errorhandler(
    AdministrationDatabaseError
)
def database_error(error):

    current_app.logger.error(
        "Administration database error",
        exc_info=True,
    )

    return render_administration_error(
        error,
        500,
    )


@administration_bp.errorhandler(
    AdministrationError
)
def administration_error(error):

    return render_administration_error(
        error,
        400,
    )
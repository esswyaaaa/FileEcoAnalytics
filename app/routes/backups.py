from functools import wraps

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

from flask_login import (
    current_user,
    login_required,
)

from sqlalchemy import or_

from app.extensions import db

from app.models import (
    Backup,
    BackupFile,
    BackupRestore,
    DataSource,
)

from app.forms.backups import (
    BackupCreateForm,
    BackupVerifyForm,
    BackupRestoreForm,
    BackupFilterForm,
)

from app.services.backups import (
    create_backup,
    verify_backup,
    restore_backup,
    get_backup_overview,
)

from app.services.backups.service import (
    get_backup_chain,
    build_snapshot,
)

from app.services.backups.exceptions import (
    BackupError,
    BackupPermissionError,
    BackupNotFoundError,
    BackupIntegrityError,
    BackupConflictError,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
)


backups_bp = Blueprint(
    "backups",
    __name__,
    url_prefix="/backups"
)


# ==================================================
# Разграничение полномочий
# ==================================================

def has_backup_access():
    return (
        current_user.is_authenticated
        and current_user.is_active
        and (
            current_user.has_role("admin")
            or current_user.has_role("auditor")
        )
    )


def can_manage_backups():
    return (
        current_user.is_authenticated
        and current_user.is_active
        and current_user.has_role("admin")
    )


def backup_access_required(view_function):

    @wraps(view_function)
    @login_required
    def wrapped(*args, **kwargs):

        if not has_backup_access():
            abort(403)

        return view_function(*args, **kwargs)

    return wrapped


def backup_management_required(view_function):

    @wraps(view_function)
    @login_required
    def wrapped(*args, **kwargs):

        if not can_manage_backups():
            abort(403)

        return view_function(*args, **kwargs)

    return wrapped


@backups_bp.context_processor
def inject_backup_permissions():

    return {
        "backup_permissions": {
            "can_access": has_backup_access(),
            "can_manage": can_manage_backups(),
        }
    }


# ==================================================
# Вспомогательные функции
# ==================================================

def get_sources(active_only=False):

    query = DataSource.query

    if active_only:
        query = query.filter_by(
            is_active=True
        )

    return query.order_by(
        DataSource.name.asc()
    ).all()


def get_backup_or_404(backup_id):

    backup = db.session.get(
        Backup,
        backup_id
    )

    if backup is None:
        abort(404)

    return backup


def get_restore_or_404(restore_id):

    restore = db.session.get(
        BackupRestore,
        restore_id
    )

    if restore is None:
        abort(404)

    return restore


def flash_form_errors(form):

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


# ==================================================
# Обзор резервного копирования
# ==================================================

@backups_bp.get("/")
@backup_access_required
def index():

    overview = get_backup_overview(
        current_user.id
    )

    return render_template(
        "backups/index.html",
        overview=overview,
        active_tab="overview"
    )


# ==================================================
# Реестр резервных копий
# ==================================================

@backups_bp.get("/registry")
@backup_access_required
def registry():

    sources = get_sources()

    form = BackupFilterForm(
        request.args
    )

    form.set_source_choices(sources)

    query = Backup.query

    if form.validate():

        search = (
            form.search.data or ""
        ).strip()

        if search:

            query = query.filter(
                or_(
                    Backup.title.contains(
                        search,
                        autoescape=True
                    ),
                    Backup.source_name.contains(
                        search,
                        autoescape=True
                    ),
                    Backup.description.contains(
                        search,
                        autoescape=True
                    )
                )
            )

        if form.source_id.data:

            query = query.filter_by(
                source_id=form.source_id.data
            )

        if form.backup_type.data:

            query = query.filter_by(
                backup_type=form.backup_type.data
            )

        if form.status.data:

            query = query.filter_by(
                status=form.status.data
            )

    else:
        flash(
            "Некорректные параметры фильтрации.",
            "warning"
        )

    page = max(
        1,
        request.args.get(
            "page",
            1,
            type=int
        )
    )

    pagination = (
        query
        .order_by(Backup.id.desc())
        .paginate(
            page=page,
            per_page=20,
            error_out=False
        )
    )

    return render_template(
        "backups/registry.html",
        form=form,
        backups=pagination.items,
        pagination=pagination,
        active_tab="registry"
    )


# ==================================================
# Создание резервной копии
# ==================================================

@backups_bp.route(
    "/create",
    methods=["GET", "POST"]
)
@backup_management_required
def create():

    sources = get_sources(
        active_only=True
    )

    form = BackupCreateForm()

    form.set_source_choices(sources)

    if form.validate_on_submit():

        try:

            backup = create_backup(
                user_id=current_user.id,
                source_id=form.source_id.data,
                title=form.title.data,
                backup_type=form.backup_type.data,
                description=form.description.data
            )

        except BackupError as error:

            db.session.rollback()

            flash(
                str(error),
                "error"
            )

        except (
            LifecycleRequestError,
            OSError
        ):

            db.session.rollback()

            current_app.logger.exception(
                "Backup source is unavailable"
            )

            flash(
                "Не удалось получить доступ "
                "к файлам источника.",
                "error"
            )

        else:

            flash(
                "Резервная копия создана. "
                "Контрольные суммы проверены.",
                "success"
            )

            return redirect(
                url_for(
                    "backups.detail",
                    backup_id=backup.id
                )
            )

    return render_template(
        "backups/create.html",
        form=form,
        sources=sources,
        active_tab="create"
    )


# ==================================================
# Карточка резервной копии
# ==================================================

@backups_bp.get("/<int:backup_id>")
@backup_access_required
def detail(backup_id):

    backup = get_backup_or_404(
        backup_id
    )

    chain = []
    snapshot = {}
    chain_error = None

    try:

        chain = get_backup_chain(backup)

        snapshot = build_snapshot(backup)

    except BackupError as error:

        chain_error = str(error)

    page = max(
        1,
        request.args.get(
            "page",
            1,
            type=int
        )
    )

    pagination = (
        BackupFile.query
        .filter_by(backup_id=backup.id)
        .order_by(
            BackupFile.relative_path.asc()
        )
        .paginate(
            page=page,
            per_page=25,
            error_out=False
        )
    )

    restores = (
        BackupRestore.query
        .filter_by(backup_id=backup.id)
        .order_by(BackupRestore.id.desc())
        .limit(10)
        .all()
    )

    return render_template(
        "backups/detail.html",
        backup=backup,
        chain=chain,
        chain_error=chain_error,
        snapshot_count=len(snapshot),
        files=pagination.items,
        pagination=pagination,
        restores=restores,
        verify_form=BackupVerifyForm(),
        restore_form=BackupRestoreForm(),
        active_tab="registry"
    )


# ==================================================
# Проверка контрольных сумм
# ==================================================

@backups_bp.post("/<int:backup_id>/verify")
@backup_management_required
def verify(backup_id):

    get_backup_or_404(backup_id)

    form = BackupVerifyForm()

    if not form.validate_on_submit():

        flash_form_errors(form)

        return redirect(
            url_for(
                "backups.detail",
                backup_id=backup_id
            )
        )

    try:

        verify_backup(
            user_id=current_user.id,
            backup_id=backup_id
        )

    except BackupError as error:

        db.session.rollback()

        flash(
            str(error),
            "error"
        )

    else:

        flash(
            "Проверка целостности пройдена.",
            "success"
        )

    return redirect(
        url_for(
            "backups.detail",
            backup_id=backup_id
        )
    )


# ==================================================
# Восстановление резервной копии
# ==================================================

@backups_bp.post("/<int:backup_id>/restore")
@backup_management_required
def restore(backup_id):

    get_backup_or_404(backup_id)

    form = BackupRestoreForm()

    if not form.validate_on_submit():

        flash_form_errors(form)

        return redirect(
            url_for(
                "backups.detail",
                backup_id=backup_id
            )
        )

    try:

        result = restore_backup(
            user_id=current_user.id,
            backup_id=backup_id
        )

    except BackupError as error:

        db.session.rollback()

        flash(
            str(error),
            "error"
        )

    except (
        LifecycleRequestError,
        OSError
    ):

        db.session.rollback()

        current_app.logger.exception(
            "Backup restoration failed"
        )

        flash(
            "Не удалось прочитать "
            "резервную копию.",
            "error"
        )

    else:

        flash(
            "Данные восстановлены. "
            "Контрольные суммы совпадают.",
            "success"
        )

        return redirect(
            url_for(
                "backups.restore_detail",
                restore_id=result.id
            )
        )

    return redirect(
        url_for(
            "backups.detail",
            backup_id=backup_id
        )
    )


# ==================================================
# История восстановления
# ==================================================

@backups_bp.get("/restores")
@backup_access_required
def restores():

    page = max(
        1,
        request.args.get(
            "page",
            1,
            type=int
        )
    )

    pagination = (
        BackupRestore.query
        .order_by(
            BackupRestore.id.desc()
        )
        .paginate(
            page=page,
            per_page=20,
            error_out=False
        )
    )

    return render_template(
        "backups/restores.html",
        restores=pagination.items,
        pagination=pagination,
        active_tab="restores"
    )


@backups_bp.get("/restores/<int:restore_id>")
@backup_access_required
def restore_detail(restore_id):

    result = get_restore_or_404(
        restore_id
    )

    return render_template(
        "backups/restore_detail.html",
        result=result,
        active_tab="restores"
    )


# ==================================================
# Обработка ошибок
# ==================================================

@backups_bp.errorhandler(BackupPermissionError)
def handle_permission_error(error):

    return render_template(
        "backups/error.html",
        error_title="Доступ запрещён",
        error_message=str(error),
        active_tab=None
    ), 403


@backups_bp.errorhandler(BackupNotFoundError)
def handle_not_found(error):

    return render_template(
        "backups/error.html",
        error_title="Резервная копия не найдена",
        error_message=str(error),
        active_tab=None
    ), 404


@backups_bp.errorhandler(BackupIntegrityError)
@backups_bp.errorhandler(BackupConflictError)
def handle_conflict(error):

    db.session.rollback()

    return render_template(
        "backups/error.html",
        error_title="Конфликт состояния данных",
        error_message=str(error),
        active_tab=None
    ), 409


@backups_bp.errorhandler(BackupError)
def handle_backup_error(error):

    db.session.rollback()

    return render_template(
        "backups/error.html",
        error_title="Ошибка резервного копирования",
        error_message=str(error),
        active_tab=None
    ), 400
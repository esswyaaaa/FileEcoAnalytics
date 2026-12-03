
import re

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    request,
    abort,
    current_app
)

from flask_login import (
    login_required,
    current_user
)

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import DataSource

from app.forms.analytics import (
    AnalysisForm,
    DuplicateConfirmationForm
)

from app.routes.inventory import (
    get_accessible_source
)

from app.services.analytics import (
    AnalyticsError,
    confirm_duplicate_group
)

from app.services.versions import (
    analyze_versions,
    get_source_version_history
)

from app.services.dark_data import (
    DEFAULT_INACTIVITY_DAYS,
    validate_inactivity_days
)

from app.services.recommendations import (
    build_analysis_result,
    run_comprehensive_analysis,
    get_analysis_history,
    get_saved_analysis
)


analytics_bp = Blueprint(
    "analytics",
    __name__,
    url_prefix="/analytics"
)


def can_run_analysis(source):
    """Проверка права запуска анализа."""

    if not source.is_active:
        return False

    if current_user.has_role(
        "admin",
        "steward"
    ):
        return True

    return (
        current_user.has_role("owner")
        and source.owner_id == current_user.id
    )


def can_confirm_duplicates(source):
    """Проверка права подтверждения дубликатов."""

    return (
        source.is_active
        and current_user.has_role("steward")
    )


def get_inactivity_days():
    """Получение периода неактивности из URL."""

    value = request.args.get(
        "inactivity_days",
        DEFAULT_INACTIVITY_DAYS
    )

    try:

        return validate_inactivity_days(
            value
        )

    except AnalyticsError:

        flash(
            "Указан некорректный период "
            "неактивности. Используется "
            "значение по умолчанию — "
            f"{DEFAULT_INACTIVITY_DAYS} дней.",
            "warning"
        )

        return DEFAULT_INACTIVITY_DAYS


def flash_form_errors(form):
    """Вывод ошибок заполнения формы."""

    for field_name, errors in form.errors.items():

        field = getattr(
            form,
            field_name,
            None
        )

        for error in errors:

            if field is not None:

                flash(
                    f"{field.label.text}: {error}",
                    "danger"
                )

            else:

                flash(
                    error,
                    "danger"
                )


def render_analysis_page(
    source,
    form,
    result=None,
    analysis_executed=False
):
    """Формирование страницы аналитики."""

    form.set_unique_ids(
        f"analysis_{source.id}"
    )

    confirmation_forms = {}

    if (
        result is not None
        and can_confirm_duplicates(source)
    ):

        duplicate_groups = result[
            "duplicate_analysis"
        ]["duplicate_groups"]

        for group in duplicate_groups:

            signature = group[
                "group_signature"
            ]

            confirmation = group[
                "confirmation"
            ]

            status = confirmation["status"]

            if status not in (
                "confirmed",
                "rejected"
            ):

                status = "confirmed"

            confirmation_form = (
                DuplicateConfirmationForm(
                    formdata=None,

                    data={
                        "group_signature": (
                            signature
                        ),

                        "status": status,

                        "comment": (
                            confirmation["comment"]
                            or ""
                        ),

                        "confirm": False,
                    }
                )
            )

            confirmation_form.set_unique_ids(
                f"duplicate_{signature}"
            )

            confirmation_forms[signature] = (
                confirmation_form
            )

    return render_template(
        "analytics/source.html",

        source=source,

        form=form,

        result=result,

        analysis_executed=analysis_executed,

        confirmation_forms=(
            confirmation_forms
        ),

        can_run=can_run_analysis(
            source
        ),

        can_confirm=can_confirm_duplicates(
            source
        )
    )


@analytics_bp.get("/")
@login_required
def index():
    """Список доступных источников данных."""

    statement = select(
        DataSource
    )

    if current_user.has_role(
        "admin",
        "steward",
        "auditor"
    ):

        pass

    elif current_user.has_role("owner"):

        statement = statement.where(
            DataSource.owner_id
            == current_user.id
        )

    else:

        abort(403)

    statement = statement.order_by(
        DataSource.created_at.desc(),

        DataSource.id.desc()
    )

    sources = db.session.scalars(
        statement
    ).all()

    return render_template(
        "analytics/index.html",

        sources=sources
    )


@analytics_bp.get("/<int:source_id>")
@login_required
def source(source_id):
    """Просмотр текущей оценки источника."""

    data_source = get_accessible_source(
        source_id
    )

    inactivity_days = get_inactivity_days()

    form = AnalysisForm(
        formdata=None,

        data={
            "inactivity_days": (
                inactivity_days
            )
        }
    )

    result = None

    if (
        data_source.is_active
        and data_source.last_scan_at is not None
    ):

        try:

            result = build_analysis_result(
                source_id=source_id,

                inactivity_days=inactivity_days
            )

        except AnalyticsError as error:

            flash(
                str(error),
                "warning"
            )

        except SQLAlchemyError:

            db.session.rollback()

            current_app.logger.exception(
                "Ошибка получения "
                "аналитических данных."
            )

            flash(
                "Не удалось получить "
                "аналитические данные.",
                "danger"
            )

    return render_analysis_page(
        source=data_source,

        form=form,

        result=result
    )


@analytics_bp.post("/<int:source_id>/run")
@login_required
def run(source_id):
    """Запуск комплексного анализа."""

    data_source = get_accessible_source(
        source_id
    )

    if not can_run_analysis(data_source):

        abort(403)

    if data_source.last_scan_at is None:

        flash(
            "Перед запуском анализа необходимо "
            "выполнить инвентаризацию источника.",
            "warning"
        )

        return redirect(
            url_for(
                "analytics.source",

                source_id=source_id
            )
        )

    form = AnalysisForm()

    if not form.validate_on_submit():

        flash_form_errors(form)

        return render_analysis_page(
            source=data_source,

            form=form
        ), 400

    try:

        result = run_comprehensive_analysis(
            source_id=source_id,

            user_id=current_user.id,

            inactivity_days=(
                form.inactivity_days.data
            )
        )

    except AnalyticsError as error:

        db.session.rollback()

        flash(
            str(error),
            "warning"
        )

        return redirect(
            url_for(
                "analytics.source",

                source_id=source_id,

                inactivity_days=(
                    form.inactivity_days.data
                )
            )
        )

    except SQLAlchemyError:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка запуска "
            "комплексного анализа."
        )

        flash(
            "Не удалось выполнить анализ. "
            "Попробуйте повторить операцию.",
            "danger"
        )

        return redirect(
            url_for(
                "analytics.source",

                source_id=source_id
            )
        )

    flash(
        "Комплексный анализ "
        "успешно выполнен.",
        "success"
    )

    if result["snapshot_saved"]:

        flash(
            "Результат анализа "
            "сохранён в MongoDB.",
            "success"
        )

        return redirect(
            url_for(
                "analytics.saved_analysis",

                source_id=source_id,

                analysis_id=(
                    result["analysis_id"]
                )
            )
        )

    flash(
        "Анализ выполнен, однако сохранить "
        "полную историю в MongoDB "
        "не удалось. Текущие результаты "
        "доступны на этой странице.",
        "warning"
    )

    return render_analysis_page(
        source=data_source,

        form=form,

        result=result,

        analysis_executed=True
    )


@analytics_bp.post(
    "/<int:source_id>/duplicates/confirm"
)
@login_required
def confirm_duplicates(source_id):
    """Подтверждение или отклонение дубликатов."""

    data_source = get_accessible_source(
        source_id
    )

    if not can_confirm_duplicates(
        data_source
    ):

        abort(403)

    form = DuplicateConfirmationForm()

    inactivity_days = get_inactivity_days()

    if not form.validate_on_submit():

        flash_form_errors(form)

        return redirect(
            url_for(
                "analytics.source",

                source_id=source_id,

                inactivity_days=inactivity_days
            )
        )

    try:

        confirmation = confirm_duplicate_group(
            source_id=source_id,

            group_signature=(
                form.group_signature.data
            ),

            user_id=current_user.id,

            status=form.status.data,

            comment=form.comment.data
        )

    except AnalyticsError as error:

        db.session.rollback()

        flash(
            str(error),
            "warning"
        )

    except SQLAlchemyError:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка сохранения решения "
            "по группе дубликатов."
        )

        flash(
            "Не удалось сохранить решение "
            "по группе дубликатов.",
            "danger"
        )

    else:

        if confirmation.is_confirmed:

            flash(
                "Группа дубликатов "
                "подтверждена дата-стюардом.",
                "success"
            )

        else:

            flash(
                "Группа дубликатов "
                "отклонена дата-стюардом.",
                "success"
            )

        flash(
            "Текущие рекомендации обновлены. "
            "Для сохранения новых результатов "
            "в истории запустите комплексный "
            "анализ повторно.",
            "info"
        )

    return redirect(
        url_for(
            "analytics.source",

            source_id=source_id,

            inactivity_days=inactivity_days
        )
    )


@analytics_bp.get("/<int:source_id>/versions")
@login_required
def versions(source_id):
    """Просмотр истории и потенциальных версий."""

    data_source = get_accessible_source(
        source_id
    )

    result = None

    version_history = []

    if data_source.is_active:

        try:

            result = analyze_versions(
                source_id=source_id
            )

            version_history = (
                get_source_version_history(
                    source_id=source_id
                )
            )

        except AnalyticsError as error:

            result = None

            version_history = []

            flash(
                str(error),
                "warning"
            )

        except SQLAlchemyError:

            db.session.rollback()

            result = None

            version_history = []

            current_app.logger.exception(
                "Ошибка получения "
                "истории версий."
            )

            flash(
                "Не удалось получить "
                "историю версий файлов.",
                "danger"
            )

    return render_template(
        "analytics/versions.html",

        source=data_source,

        result=result,

        version_history=version_history
    )


@analytics_bp.get("/<int:source_id>/history")
@login_required
def history(source_id):
    """Просмотр истории комплексных анализов."""

    data_source = get_accessible_source(
        source_id
    )

    snapshots = []

    history_available = False

    if data_source.is_active:

        try:

            snapshots = get_analysis_history(
                source_id=source_id,

                user_id=current_user.id,

                limit=20
            )

            history_available = True

        except AnalyticsError as error:

            flash(
                str(error),
                "warning"
            )

        except SQLAlchemyError:

            db.session.rollback()

            current_app.logger.exception(
                "Ошибка получения "
                "истории анализов."
            )

            flash(
                "Не удалось получить "
                "историю анализов.",
                "danger"
            )

    return render_template(
        "analytics/history.html",

        source=data_source,

        snapshots=snapshots,

        history_available=history_available,

        snapshot=None
    )


@analytics_bp.get(
    "/<int:source_id>/history/<analysis_id>"
)
@login_required
def saved_analysis(
    source_id,
    analysis_id
):
    """Просмотр сохранённого результата анализа."""

    data_source = get_accessible_source(
        source_id
    )

    if not re.fullmatch(
        r"[0-9a-f]{32}",
        analysis_id
    ):

        abort(404)

    try:

        snapshot = get_saved_analysis(
            source_id=source_id,

            analysis_id=analysis_id,

            user_id=current_user.id
        )

    except AnalyticsError as error:

        if str(error) == (
            "Результат анализа не найден."
        ):

            abort(404)

        flash(
            str(error),
            "warning"
        )

        return redirect(
            url_for(
                "analytics.history",

                source_id=source_id
            )
        )

    except SQLAlchemyError:

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка получения "
            "сохранённого анализа."
        )

        flash(
            "Не удалось получить "
            "сохранённый результат.",
            "danger"
        )

        return redirect(
            url_for(
                "analytics.history",

                source_id=source_id
            )
        )

    if not snapshot.get(
        "recommendations_saved",
        False
    ):

        flash(
            "Результат был сохранён "
            "не полностью. Перечень "
            "рекомендаций недоступен.",
            "warning"
        )

    return render_template(
        "analytics/history.html",

        source=data_source,

        snapshots=[],

        history_available=True,

        snapshot=snapshot
    )

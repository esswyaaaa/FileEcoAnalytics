from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    abort,
    request,
    current_app,
)

from flask_login import (
    login_required,
    current_user,
)

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.forms.ecology import (
    EcologyProfileForm,
    EcologyCalculationForm,
    EcologyToggleForm,
)

from app.services.analytics import AnalyticsError

from app.services.ecology.calculations import (
    EcologyCalculationError,
)

from app.services.ecology.service import (
    EcologyError,
    EcologyPermissionError,
    EcologyNotFoundError,
    get_profiles,
    get_profile,
    create_profile,
    update_profile,
    toggle_profile,
    get_available_sources,
    create_report,
    get_report,
    get_reports_query,
    get_ecology_overview,
)


ecology_bp = Blueprint(
    "ecology",
    __name__,
    url_prefix="/ecology",
)


def can_access():

    return (
        current_user.is_authenticated
        and current_user.is_active
        and current_user.has_role(
            "admin",
            "auditor",
        )
    )


def can_manage():

    return (
        can_access()
        and current_user.has_role("admin")
    )


def ecology_access_required(function):

    @wraps(function)
    @login_required
    def wrapper(*args, **kwargs):

        if not can_access():
            abort(403)

        return function(*args, **kwargs)

    return wrapper


def ecology_management_required(function):

    @wraps(function)
    @login_required
    def wrapper(*args, **kwargs):

        if not can_manage():
            abort(403)

        return function(*args, **kwargs)

    return wrapper


@ecology_bp.context_processor
def ecology_context():

    return {
        "ecology_permissions": {
            "can_access": can_access(),
            "can_manage": can_manage(),
        }
    }


@ecology_bp.app_template_filter("ecology_money")
def format_ecology_money(value):
    try:
        number = Decimal(str(value).replace(",", "."))

        if not number.is_finite() or number < 0:
            return "—"

        if 0 < number < Decimal("0.01"):
            return "менее 0,01 ₽"

        return f"{number:,.2f}".replace(",", " ").replace(".", ",") + " ₽"

    except (ValueError, ArithmeticError, TypeError):
        return "—"


@ecology_bp.app_template_filter("ecology_energy")
def format_ecology_energy(value):
    try:
        number = Decimal(str(value).replace(",", "."))

        if not number.is_finite() or number < 0:
            return "—"

        if number == 0:
            return "0 кВт·ч"

        if number >= 1:
            unit = "кВт·ч"
        elif number >= Decimal("0.001"):
            number *= 1000
            unit = "Вт·ч"
        else:
            number *= 1000000
            unit = "мВт·ч"

        formatted = f"{number:.4f}".rstrip("0").rstrip(".")

        if formatted == "0":
            return "менее 0,0001 " + unit

        return formatted.replace(".", ",") + " " + unit

    except (ValueError, ArithmeticError, TypeError):
        return "—"


@ecology_bp.app_template_filter("ecology_number")
def format_ecology_number(value):

    try:
        number = Decimal(str(value))

        if not number.is_finite():
            return "—"

        if number == 0:
            return "0"

        absolute = abs(number)

        if absolute < Decimal("0.000001"):
            return format(
                number,
                ".6E",
            ).replace(".", ",")

        if absolute < Decimal("1"):
            result = format(number, ".12f")
        else:
            result = format(number, ",.6f")

        if "." in result:
            result = result.rstrip("0").rstrip(".")

        return (
            result
            .replace(",", " ")
            .replace(".", ",")
        )

    except (
        InvalidOperation,
        ValueError,
        TypeError,
    ):
        return "—"


@ecology_bp.app_template_filter("ecology_count")
def format_ecology_count(value, forms="файл|файла|файлов"):

    try:
        number = int(value)
        singular, few, many = forms.split("|")

        last_two = abs(number) % 100
        last_one = abs(number) % 10

        if 11 <= last_two <= 14:
            word = many
        elif last_one == 1:
            word = singular
        elif 2 <= last_one <= 4:
            word = few
        else:
            word = many

        return f"{number} {word}"

    except (ValueError, TypeError, OverflowError):
        return "—"


def handle_operation_error(error):

    db.session.rollback()

    if isinstance(
        error,
        EcologyPermissionError,
    ):
        abort(403)

    if isinstance(
        error,
        EcologyNotFoundError,
    ):
        abort(404)

    if isinstance(error, SQLAlchemyError):

        current_app.logger.exception(
            "Ошибка модуля экологии."
        )

        flash(
            "Не удалось выполнить операцию "
            "с базой данных.",
            "danger",
        )

    else:

        flash(
            str(error),
            "warning",
        )


@ecology_bp.get("/")
@ecology_access_required
def index():

    overview = get_ecology_overview(
        current_user.id
    )

    return render_template(
        "ecology/index.html",
        active_tab="overview",
        overview=overview,
    )


@ecology_bp.get("/profiles")
@ecology_access_required
def profiles():

    records = get_profiles(
        current_user.id
    )

    return render_template(
        "ecology/profiles.html",
        active_tab="profiles",
        profiles=records,
        toggle_form=EcologyToggleForm(),
    )


@ecology_bp.route(
    "/profiles/create",
    methods=["GET", "POST"],
)
@ecology_management_required
def profile_create():

    form = EcologyProfileForm()

    if form.validate_on_submit():

        try:

            create_profile(
                user_id=current_user.id,
                **form.get_profile_data(),
            )

        except (
            EcologyError,
            EcologyCalculationError,
            SQLAlchemyError,
        ) as error:

            handle_operation_error(error)

        else:

            flash(
                "Расчётный профиль создан.",
                "success",
            )

            return redirect(
                url_for("ecology.profiles")
            )

    return render_template(
        "ecology/profile_form.html",
        active_tab="profiles",
        form=form,
        profile=None,
    )


@ecology_bp.route(
    "/profiles/<int:profile_id>/edit",
    methods=["GET", "POST"],
)
@ecology_management_required
def profile_edit(profile_id):

    profile = get_profile(
        profile_id,
        current_user.id,
    )

    form = EcologyProfileForm(
        obj=profile
    )

    if form.validate_on_submit():

        try:

            update_profile(
                profile_id=profile_id,
                user_id=current_user.id,
                **form.get_profile_data(),
            )

        except (
            EcologyError,
            EcologyCalculationError,
            SQLAlchemyError,
        ) as error:

            handle_operation_error(error)

        else:

            flash(
                "Расчётный профиль обновлён.",
                "success",
            )

            return redirect(
                url_for("ecology.profiles")
            )

    return render_template(
        "ecology/profile_form.html",
        active_tab="profiles",
        form=form,
        profile=profile,
    )


@ecology_bp.post(
    "/profiles/<int:profile_id>/toggle"
)
@ecology_management_required
def profile_toggle(profile_id):

    form = EcologyToggleForm()

    if not form.validate_on_submit():
        abort(400)

    try:

        toggle_profile(
            profile_id,
            current_user.id,
        )

    except (
        EcologyError,
        SQLAlchemyError,
    ) as error:

        handle_operation_error(error)

    else:

        flash(
            "Состояние профиля изменено.",
            "success",
        )

    return redirect(
        url_for("ecology.profiles")
    )


@ecology_bp.route(
    "/calculate",
    methods=["GET", "POST"],
)
@ecology_management_required
def calculate():

    sources = get_available_sources(
        current_user.id
    )

    profiles = get_profiles(
        current_user.id,
        active_only=True,
    )

    form = EcologyCalculationForm()

    form.set_choices(
        sources,
        profiles,
    )

    if form.validate_on_submit():

        try:

            report = create_report(
                source_id=form.source_id.data,

                profile_id=form.profile_id.data,

                user_id=current_user.id,

                title=form.title.data,

                description=form.description.data,

                inactivity_days=(
                    form.inactivity_days.data
                ),

                archive_ratio=(
                    form.archive_ratio.data
                    / Decimal("100")
                ),
            )

        except (
            EcologyError,
            EcologyCalculationError,
            AnalyticsError,
            SQLAlchemyError,
        ) as error:

            handle_operation_error(error)

        else:

            flash(
                "Расчёт выполнен. "
                "Отчёт сохранён.",
                "success",
            )

            return redirect(
                url_for(
                    "ecology.report_detail",
                    report_id=report.id,
                )
            )

    return render_template(
        "ecology/calculate.html",
        active_tab="calculate",
        form=form,
        sources=sources,
        profiles=profiles,
    )


@ecology_bp.get("/history")
@ecology_access_required
def history():

    page = request.args.get(
        "page",
        1,
        type=int,
    )

    pagination = get_reports_query(
        current_user.id
    ).paginate(
        page=max(1, page),
        per_page=20,
        error_out=False,
    )

    return render_template(
        "ecology/history.html",
        active_tab="history",
        pagination=pagination,
        reports=pagination.items,
    )


@ecology_bp.get("/reports/<int:report_id>")
@ecology_access_required
def report_detail(report_id):

    report = get_report(
        report_id,
        current_user.id,
    )

    return render_template(
        "ecology/report_detail.html",
        active_tab="history",
        report=report,
        result=report.result_data,
    )


@ecology_bp.errorhandler(
    EcologyPermissionError
)
def permission_error(error):

    db.session.rollback()

    return render_template(
        "ecology/error.html",
        active_tab="overview",
        message="Недостаточно прав доступа.",
    ), 403


@ecology_bp.errorhandler(
    EcologyNotFoundError
)
def not_found_error(error):

    db.session.rollback()

    return render_template(
        "ecology/error.html",
        active_tab="overview",
        message=str(error),
    ), 404


@ecology_bp.errorhandler(
    EcologyError
)
def ecology_error(error):

    db.session.rollback()

    return render_template(
        "ecology/error.html",
        active_tab="overview",
        message=str(error),
    ), 400
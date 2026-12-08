from flask import (
    Blueprint,
    render_template,
    current_app,
    request,
    abort,
)

from flask_login import (
    login_required,
    current_user,
)

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.services.dashboard import (
    get_dashboard,
    format_integer,
)

from app.services.dashboard_performance import (
    get_performance_statistics,
)

from app.services.dashboard_extended import (
    get_extended_ecology,
    get_lifecycle_statistics,
)

from app.services.about import (
    get_about_information,
)


main_bp = Blueprint("main", __name__)


@main_bp.app_template_filter("dashboard_integer")
def dashboard_integer(value):

    return format_integer(value)


@main_bp.app_template_filter("dashboard_percent")
def dashboard_percent(value):

    return (
        f"{float(value or 0):.2f}"
        .rstrip("0")
        .rstrip(".")
        .replace(".", ",")
        + "%"
    )


@main_bp.app_template_filter("dashboard_count")
def dashboard_count(value, one, few, many):

    number = int(value or 0)

    last_two = abs(number) % 100

    last = abs(number) % 10

    if 11 <= last_two <= 14:

        word = many

    elif last == 1:

        word = one

    elif last in (2, 3, 4):

        word = few

    else:

        word = many

    return f"{format_integer(number)} {word}"


@main_bp.route("/")
@login_required
def index():

    dashboard = None

    dashboard_error = False

    performance = None

    extended_ecology = None

    lifecycle_statistics = None

    extended_error = False

    source_id = None

    raw_source_id = request.args.get(
        "source_id",
        "",
    ).strip()

    if raw_source_id:

        if (
            not raw_source_id.isascii()
            or not raw_source_id.isdecimal()
            or len(raw_source_id) > 18
        ):

            abort(400)

        source_id = int(raw_source_id)

        if source_id <= 0:

            abort(400)

    try:

        dashboard = get_dashboard(
            current_user,
            source_id=source_id,
        )

    except PermissionError:

        abort(404)

    except SQLAlchemyError:

        db.session.rollback()

        current_app.logger.exception(
            "Не удалось получить статистику Dashboard."
        )

        dashboard_error = True

    if dashboard is not None:

        try:

            extended_ecology = get_extended_ecology(
                current_user,
                source_id=source_id,
            )

            lifecycle_statistics = get_lifecycle_statistics(
                current_user,
                source_id=source_id,
            )

        except SQLAlchemyError:

            db.session.rollback()

            extended_error = True

            current_app.logger.exception(
                "Не удалось получить дополнительные "
                "показатели Dashboard."
            )

        performance = get_performance_statistics(
            current_user
        )

    return render_template(
        "index.html",
        dashboard=dashboard,
        dashboard_error=dashboard_error,
        performance=performance,
        extended_ecology=extended_ecology,
        lifecycle_statistics=lifecycle_statistics,
        extended_error=extended_error,
    )


@main_bp.route("/about")
@login_required
def about():
    """Страница информации о проекте и его авторе."""

    return render_template(
        "about.html",
        about=get_about_information(),
    )
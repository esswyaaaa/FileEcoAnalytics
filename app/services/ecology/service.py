import json

from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import (
    User,
    DataSource,
    AuditLog,
)

from app.models.ecology_profile import EcologyProfile
from app.models.ecology_report import EcologyReport

from app.services.analytics import (
    AnalyticsError,
    get_analysis_files,
)

from app.services.recommendations import (
    build_analysis_result,
)

from app.services.dark_data import (
    validate_inactivity_days,
)

from app.services.ecology.calculations import (
    EcologyCalculationError,
    validate_coefficients,
    validate_decimal,
    calculate_file_distribution,
    calculate_ecology_report,
    calculate_optimization_scenario,
    serialize_report,
)


READ_ROLES = ("admin", "auditor")
MANAGEMENT_ROLES = ("admin",)

MAX_NAME_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 2000
MAX_SOURCE_LENGTH = 4000


class EcologyError(ValueError):
    """Базовая ошибка модуля экологии."""


class EcologyPermissionError(EcologyError):
    """Недостаточно прав доступа."""


class EcologyNotFoundError(EcologyError):
    """Запрашиваемая запись не найдена."""


class EcologyValidationError(EcologyError):
    """Некорректные параметры."""


def require_user(user_id, roles=READ_ROLES):

    user = db.session.get(User, user_id)

    if (
        user is None
        or not user.is_active
        or not user.has_role(*roles)
    ):
        raise EcologyPermissionError(
            "Недостаточно прав доступа."
        )

    return user


def validate_text(
    value,
    label,
    maximum,
    required=True,
):

    if value is None:
        value = ""

    if not isinstance(value, str):
        raise EcologyValidationError(
            f"{label}: некорректное значение."
        )

    value = value.strip()

    if required and not value:
        raise EcologyValidationError(
            f"{label}: обязательное поле."
        )

    if len(value) > maximum:
        raise EcologyValidationError(
            f"{label}: максимум {maximum} символов."
        )

    return value


def add_audit(
    user_id,
    action,
    entity_type,
    entity_id,
    details,
):

    audit = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=json.dumps(
            serialize_report(details),
            ensure_ascii=False,
        ),
        status="success",
    )

    db.session.add(audit)


def commit_changes():

    try:
        db.session.commit()

    except SQLAlchemyError:
        db.session.rollback()
        raise


def get_profile(profile_id, user_id):

    require_user(user_id)

    profile = db.session.get(
        EcologyProfile,
        profile_id,
    )

    if profile is None:
        raise EcologyNotFoundError(
            "Расчётный профиль не найден."
        )

    return profile


def get_profiles(user_id, active_only=False):

    require_user(user_id)

    query = EcologyProfile.query

    if active_only:
        query = query.filter_by(
            is_active=True
        )

    return query.order_by(
        EcologyProfile.is_active.desc(),
        EcologyProfile.name.asc(),
        EcologyProfile.id.desc(),
    ).all()


def validate_profile_data(
    name,
    storage_rate,
    energy_rate,
    storage_source,
    energy_source,
    months,
    description="",
):

    coefficients = validate_coefficients(
        storage_rate=storage_rate,
        energy_rate=energy_rate,
        months=months,
    )

    precision = Decimal("0.000000000001")

    for key in ("storage_rate", "energy_rate"):

        value = coefficients[key]

        if value != value.quantize(precision):
            raise EcologyValidationError(
                "Коэффициент должен содержать "
                "не более 12 знаков после запятой."
            )

    return {
        "name": validate_text(
            name,
            "Название",
            MAX_NAME_LENGTH,
        ),

        "description": validate_text(
            description,
            "Описание",
            MAX_DESCRIPTION_LENGTH,
            required=False,
        ),

        "storage_source": validate_text(
            storage_source,
            "Источник стоимости",
            MAX_SOURCE_LENGTH,
        ),

        "energy_source": validate_text(
            energy_source,
            "Источник энергопотребления",
            MAX_SOURCE_LENGTH,
        ),

        **coefficients,
    }


def create_profile(
    user_id,
    name,
    storage_rate,
    energy_rate,
    storage_source,
    energy_source,
    months=1,
    description="",
):

    require_user(
        user_id,
        MANAGEMENT_ROLES,
    )

    data = validate_profile_data(
        name=name,
        storage_rate=storage_rate,
        energy_rate=energy_rate,
        storage_source=storage_source,
        energy_source=energy_source,
        months=months,
        description=description,
    )

    try:

        profile = EcologyProfile(
            **data,
            created_by_id=user_id,
            is_active=True,
        )

        db.session.add(profile)
        db.session.flush()

        add_audit(
            user_id,
            "ecology_profile_create",
            "ecology_profile",
            profile.id,
            profile.to_snapshot(),
        )

        commit_changes()

        return profile

    except Exception:
        db.session.rollback()
        raise


def update_profile(
    profile_id,
    user_id,
    name,
    storage_rate,
    energy_rate,
    storage_source,
    energy_source,
    months=1,
    description="",
):

    require_user(
        user_id,
        MANAGEMENT_ROLES,
    )

    profile = get_profile(
        profile_id,
        user_id,
    )

    data = validate_profile_data(
        name=name,
        storage_rate=storage_rate,
        energy_rate=energy_rate,
        storage_source=storage_source,
        energy_source=energy_source,
        months=months,
        description=description,
    )

    before = profile.to_snapshot()

    try:

        for key, value in data.items():
            setattr(profile, key, value)

        add_audit(
            user_id,
            "ecology_profile_update",
            "ecology_profile",
            profile.id,
            {
                "before": before,
                "after": profile.to_snapshot(),
            },
        )

        commit_changes()

        return profile

    except Exception:
        db.session.rollback()
        raise


def toggle_profile(profile_id, user_id):

    require_user(
        user_id,
        MANAGEMENT_ROLES,
    )

    profile = get_profile(
        profile_id,
        user_id,
    )

    try:

        profile.is_active = not profile.is_active

        add_audit(
            user_id,
            "ecology_profile_status",
            "ecology_profile",
            profile.id,
            {
                "is_active": profile.is_active,
            },
        )

        commit_changes()

        return profile

    except Exception:
        db.session.rollback()
        raise


def get_available_sources(user_id):

    require_user(user_id)

    return DataSource.query.filter(
        DataSource.is_active.is_(True),
        DataSource.last_scan_at.is_not(None),
    ).order_by(
        DataSource.name.asc()
    ).all()


def get_source(source_id, user_id):

    require_user(user_id)

    source = db.session.get(
        DataSource,
        source_id,
    )

    if source is None:
        raise EcologyNotFoundError(
            "Источник данных не найден."
        )

    if not source.is_active:
        raise EcologyValidationError(
            "Источник данных отключён."
        )

    if source.last_scan_at is None:
        raise EcologyValidationError(
            "Сначала выполните инвентаризацию."
        )

    return source


def collect_storage_data(
    source_id,
    user_id,
    inactivity_days=90,
):

    require_user(
        user_id,
        MANAGEMENT_ROLES,
    )

    source = get_source(
        source_id,
        user_id,
    )

    inactivity_days = validate_inactivity_days(
        inactivity_days
    )

    files = get_analysis_files(source_id)

    file_sizes = {
        file_object.id: file_object.size_bytes
        for file_object in files
    }

    analysis = build_analysis_result(
        source_id=source_id,
        inactivity_days=inactivity_days,
    )

    redundant_ids = set()
    outdated_ids = set()

    delete_ids = set()
    archive_ids = set()

    protected_ids = set()
    review_ids = set()

    for item in analysis["recommendations"]:

        file_id = item["id"]

        if file_id not in file_sizes:
            raise EcologyValidationError(
                "Состав инвентаризации изменился. "
                "Повторите расчёт."
            )

        reasons = set(item["reasons"])

        if "duplicate" in reasons:
            redundant_ids.add(file_id)

        if reasons.intersection(
            {"older_version", "dark_data"}
        ):
            outdated_ids.add(file_id)

        action = item["action"]

        if action == "keep":
            protected_ids.add(file_id)

        elif action == "delete":
            delete_ids.add(file_id)

        elif action == "archive":
            archive_ids.add(file_id)

        elif action == "review":
            review_ids.add(file_id)

    distribution = calculate_file_distribution(
        files=file_sizes,
        redundant_ids=redundant_ids,
        outdated_ids=outdated_ids,
    )

    if (
        distribution["total_bytes"]
        != analysis["statistics"]["total_size_bytes"]
        or distribution["total_files"]
        != analysis["statistics"]["total_files_count"]
    ):
        raise EcologyValidationError(
            "Данные инвентаризации изменились. "
            "Повторите расчёт."
        )

    if delete_ids.intersection(archive_ids):
        raise EcologyValidationError(
            "Категории операций пересекаются."
        )

    def sum_sizes(ids):

        return sum(
            file_sizes[file_id]
            for file_id in ids
        )

    return {
        "source_id": source.id,
        "source_name": source.name,

        "analysis_id": analysis["analysis_id"],

        "analyzed_at": analysis["analyzed_at"],
        "last_scan_at": analysis["last_scan_at"],

        "inactivity_days": inactivity_days,

        "distribution": distribution,

        "actions": {
            "delete_files": len(delete_ids),
            "delete_bytes": sum_sizes(delete_ids),

            "archive_files": len(archive_ids),
            "archive_bytes": sum_sizes(archive_ids),

            "protected_files": len(protected_ids),
            "protected_bytes": sum_sizes(protected_ids),

            "review_files": len(review_ids),
            "review_bytes": sum_sizes(review_ids),
        },
    }


def build_ecology_result(
    source_id,
    profile_id,
    user_id,
    inactivity_days=90,
    archive_ratio="0.5",
):

    require_user(
        user_id,
        MANAGEMENT_ROLES,
    )

    profile = get_profile(
        profile_id,
        user_id,
    )

    if not profile.is_active:
        raise EcologyValidationError(
            "Расчётный профиль отключён."
        )

    archive_ratio = validate_decimal(
        archive_ratio,
        "Доля остаточного объёма архива",
        minimum=Decimal("0.000001"),
        maximum=Decimal("1"),
    )

    storage = collect_storage_data(
        source_id=source_id,
        user_id=user_id,
        inactivity_days=inactivity_days,
    )

    distribution = storage["distribution"]

    result = calculate_ecology_report(
        total_bytes=distribution["total_bytes"],

        redundant_bytes=distribution[
            "redundant_bytes"
        ],

        outdated_bytes=distribution[
            "outdated_bytes"
        ],

        overlap_bytes=distribution[
            "overlap_bytes"
        ],

        storage_rate=profile.storage_rate,
        energy_rate=profile.energy_rate,
        months=profile.months,
    )

    result["distribution"] = distribution

    result["scenario"] = (
        calculate_optimization_scenario(
            total_bytes=distribution["total_bytes"],

            delete_bytes=storage["actions"][
                "delete_bytes"
            ],

            archive_bytes=storage["actions"][
                "archive_bytes"
            ],

            archive_ratio=archive_ratio,

            storage_rate=profile.storage_rate,
            energy_rate=profile.energy_rate,
            months=profile.months,
        )
    )

    result["actions"] = storage["actions"]

    result["metadata"] = {
        "schema_version": 1,
        "source_id": storage["source_id"],
        "source_name": storage["source_name"],
        "analysis_id": storage["analysis_id"],
        "analyzed_at": storage["analyzed_at"],
        "last_scan_at": storage["last_scan_at"],
        "inactivity_days": inactivity_days,

        "calculation_method": (
            "linear_storage_allocation"
        ),

        "is_estimate": True,

        "includes_backups": False,
        "includes_archives": False,

        "scope": (
            "automatic_present_files"
        ),
    }

    result["profile"] = profile.to_snapshot()

    return result


def create_report(
    source_id,
    profile_id,
    user_id,
    title,
    description="",
    inactivity_days=90,
    archive_ratio="0.5",
):

    require_user(
        user_id,
        MANAGEMENT_ROLES,
    )

    title = validate_text(
        title,
        "Название отчёта",
        MAX_NAME_LENGTH,
    )

    description = validate_text(
        description,
        "Описание",
        MAX_DESCRIPTION_LENGTH,
        required=False,
    )

    result = build_ecology_result(
        source_id=source_id,
        profile_id=profile_id,
        user_id=user_id,
        inactivity_days=inactivity_days,
        archive_ratio=archive_ratio,
    )

    distribution = result["distribution"]

    try:

        report = EcologyReport(
            profile_id=profile_id,
            source_id=source_id,

            source_name=result["metadata"][
                "source_name"
            ],

            title=title,
            description=description,

            total_files=distribution[
                "total_files"
            ],

            total_bytes=distribution[
                "total_bytes"
            ],

            optimization_bytes=distribution[
                "optimization_bytes"
            ],

            profile_snapshot=result["profile"],

            result_data=serialize_report(result),

            created_by_id=user_id,
        )

        db.session.add(report)
        db.session.flush()

        add_audit(
            user_id,
            "ecology_report_create",
            "ecology_report",
            report.id,
            {
                "source_id": source_id,
                "profile_id": profile_id,

                "total_bytes": report.total_bytes,

                "optimization_bytes": (
                    report.optimization_bytes
                ),

                "metrics": result["metrics"]["total"],
            },
        )

        commit_changes()

        return report

    except Exception:
        db.session.rollback()
        raise


def get_report(report_id, user_id):

    require_user(user_id)

    report = db.session.get(
        EcologyReport,
        report_id,
    )

    if report is None:
        raise EcologyNotFoundError(
            "Экологический отчёт не найден."
        )

    return report


def get_reports_query(user_id):

    require_user(user_id)

    return EcologyReport.query.order_by(
        EcologyReport.created_at.desc(),
        EcologyReport.id.desc(),
    )


def get_ecology_overview(user_id):

    require_user(user_id)

    return {
        "total_profiles": (
            EcologyProfile.query.count()
        ),

        "active_profiles": (
            EcologyProfile.query.filter_by(
                is_active=True
            ).count()
        ),

        "total_reports": (
            EcologyReport.query.count()
        ),

        "available_sources": len(
            get_available_sources(user_id)
        ),

        "latest_reports": (
            get_reports_query(user_id)
            .limit(5)
            .all()
        ),
    }
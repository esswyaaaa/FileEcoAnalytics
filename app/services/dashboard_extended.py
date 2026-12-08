from decimal import Decimal, InvalidOperation

from sqlalchemy import select, func

from app.extensions import db

from app.models import (
    EcologyReport,
    LifecycleRequest,
    ArchivedObject,
)

from app.services.dashboard import format_bytes


def format_decimal(value):

    try:

        number = Decimal(str(value))

    except (InvalidOperation, ValueError, TypeError):

        return "—"

    if not number.is_finite():
        return "—"

    if number == 0:
        return "0"

    if abs(number) < Decimal("0.000001"):

        return (
            f"{number:.6E}"
            .replace(".", ",")
        )

    result = format(number, "f")

    if "." in result:

        result = result.rstrip("0").rstrip(".")

    return result.replace(".", ",")


def get_extended_ecology(user, source_id=None):

    if not user.has_role("admin", "auditor"):
        return None

    statement = select(EcologyReport)

    if source_id is not None:

        statement = statement.where(
            EcologyReport.source_id == source_id
        )

    statement = statement.order_by(
        EcologyReport.created_at.desc(),
        EcologyReport.id.desc(),
    ).limit(1)

    report = db.session.execute(
        statement
    ).scalar_one_or_none()

    if report is None:

        return {"available": False}

    result = report.result_data or {}

    metrics = result.get("metrics") or {}

    total = metrics.get("total") or {}

    optimization = metrics.get("optimization") or {}

    scenario = result.get("scenario") or {}

    metadata = result.get("metadata") or {}

    coefficients = result.get("coefficients") or {}

    profile = report.profile_snapshot or {}

    return {
        "available": True,
        "id": report.id,
        "source_name": metadata.get("source_name"),
        "created_at": report.created_at,
        "profile_name": profile.get("name"),
        "months": coefficients.get("months", 1),

        "total_cost": format_decimal(
            total.get("storage_cost")
        ),

        "total_energy": format_decimal(
            total.get("energy_kwh")
        ),

        "optimization_cost": format_decimal(
            optimization.get("storage_cost")
        ),

        "optimization_energy": format_decimal(
            optimization.get("energy_kwh")
        ),

        "saved_cost": format_decimal(
            scenario.get("saved_storage_cost")
        ),

        "saved_energy": format_decimal(
            scenario.get("saved_energy_kwh")
        ),

        "saved_size": format_bytes(
            scenario.get("saved_bytes", 0)
        ),

        "saved_percent": format_decimal(
            scenario.get("saved_percent")
        ),
    }


def get_lifecycle_statistics(user, source_id=None):

    if not user.has_role(
        "owner",
        "steward",
        "admin",
        "auditor",
    ):
        return None

    request_filters = []

    archive_filters = []

    if user.has_role("owner"):

        request_filters.append(
            LifecycleRequest.source_owner_id == user.id
        )

        archive_filters.append(
            ArchivedObject.source_owner_id == user.id
        )

    if source_id is not None:

        request_filters.append(
            LifecycleRequest.source_id == source_id
        )

        archive_filters.append(
            ArchivedObject.source_id == source_id
        )

    request_rows = db.session.execute(
        select(
            LifecycleRequest.status,
            func.count(LifecycleRequest.id),
        )
        .where(*request_filters)
        .group_by(LifecycleRequest.status)
    ).all()

    statuses = {
        status: count
        for status, count in request_rows
    }

    archive_row = db.session.execute(
        select(
            func.count(ArchivedObject.id),
            func.coalesce(
                func.sum(
                    ArchivedObject.original_size_bytes
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    ArchivedObject.archive_size_bytes
                ),
                0,
            ),
        ).where(*archive_filters)
    ).one()

    archived_count = archive_row[0]

    original_bytes = archive_row[1]

    archive_bytes = archive_row[2]

    return {
        "total_requests": sum(statuses.values()),
        "statuses": statuses,
        "archived_count": archived_count,
        "original_size": format_bytes(original_bytes),
        "archive_size": format_bytes(archive_bytes),
    }
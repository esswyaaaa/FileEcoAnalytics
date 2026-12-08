from datetime import datetime, timedelta, timezone

from sqlalchemy import select, func

from app.extensions import db

from app.models import (
    DataSource,
    FileObject,
    EcologyReport,
    Backup,
    AuditLog,
)


DARK_DATA_DAYS = 90

SIZE_RANGES = (
    ("До 1 КиБ", 0, 1024),
    ("1–100 КиБ", 1024, 100 * 1024),
    ("100 КиБ – 1 МиБ", 100 * 1024, 1024 ** 2),
    ("1–10 МиБ", 1024 ** 2, 10 * 1024 ** 2),
    ("10–100 МиБ", 10 * 1024 ** 2, 100 * 1024 ** 2),
    ("От 100 МиБ", 100 * 1024 ** 2, None),
)


def format_bytes(value):

    value = max(0, int(value or 0))

    units = ("Б", "КиБ", "МиБ", "ГиБ", "ТиБ")

    number = float(value)

    for unit in units:

        if number < 1024 or unit == units[-1]:

            if unit == "Б":

                return f"{int(number)} {unit}"

            return (
                f"{number:.2f}".replace(".", ",")
                + f" {unit}"
            )

        number /= 1024


def format_integer(value):

    return f"{int(value or 0):,}".replace(",", " ")


def percentage(value, total):

    if not total:

        return 0.0

    return round(value / total * 100, 2)


def visible_sources(user, source_id=None):

    statement = select(DataSource.id).where(
        DataSource.is_active.is_(True)
    )

    if not user.has_role("admin", "steward", "auditor"):

        statement = statement.where(
            DataSource.owner_id == user.id
        )

    if source_id is not None:

        statement = statement.where(
            DataSource.id == source_id
        )

    return statement


def get_dashboard_sources(user):

    records = db.session.execute(
        select(
            DataSource.id,
            DataSource.name,
        )
        .where(
            DataSource.id.in_(
                visible_sources(user)
            )
        )
        .order_by(
            DataSource.name.asc(),
            DataSource.id.asc(),
        )
    ).all()

    return [
        {
            "id": row.id,
            "name": row.name,
        }
        for row in records
    ]


def visible_objects(user, source_id=None):

    return (
        select(FileObject)
        .where(
            FileObject.source_id.in_(
                visible_sources(user, source_id)
            ),
            FileObject.is_present.is_(True),
            FileObject.origin == "automatic",
        )
        .subquery()
    )


def visible_files(user, source_id=None):

    objects = visible_objects(user, source_id)

    return (
        select(objects)
        .where(
            objects.c.object_type == "file"
        )
        .subquery()
    )


def get_inventory_statistics(user, source_id=None):

    objects = visible_objects(user, source_id)

    files = visible_files(user, source_id)

    source_count = db.session.scalar(
        select(func.count())
        .select_from(
            visible_sources(user, source_id).subquery()
        )
    ) or 0

    object_count = db.session.scalar(
        select(func.count())
        .select_from(objects)
    ) or 0

    file_count, total_bytes = db.session.execute(
        select(
            func.count(),
            func.coalesce(
                func.sum(files.c.size_bytes),
                0,
            ),
        )
        .select_from(files)
    ).one()

    directory_count = db.session.scalar(
        select(func.count())
        .select_from(objects)
        .where(
            objects.c.object_type == "directory"
        )
    ) or 0

    return {
        "sources": source_count,
        "objects": object_count,
        "files": file_count,
        "directories": directory_count,
        "total_bytes": total_bytes,
        "total_size": format_bytes(total_bytes),
        "average_size": format_bytes(
            total_bytes // file_count
            if file_count
            else 0
        ),
    }


def get_extension_distribution(user, source_id=None):

    files = visible_files(user, source_id)

    extension = func.lower(
        func.coalesce(
            files.c.extension,
            "",
        )
    )

    rows = db.session.execute(
        select(
            extension.label("extension"),
            func.count().label("count"),
            func.coalesce(
                func.sum(files.c.size_bytes),
                0,
            ).label("size"),
        )
        .select_from(files)
        .group_by(extension)
        .order_by(
            func.count().desc(),
            extension.asc(),
        )
    ).all()

    result = []

    for row in rows[:8]:

        label = (
            row.extension.lstrip(".").upper()
            or "Без расширения"
        )

        result.append({
            "label": label,
            "count": row.count,
            "bytes": row.size,
            "size": format_bytes(row.size),
        })

    if len(rows) > 8:

        other_count = sum(
            row.count
            for row in rows[8:]
        )

        other_bytes = sum(
            row.size
            for row in rows[8:]
        )

        result.append({
            "label": "Другие",
            "count": other_count,
            "bytes": other_bytes,
            "size": format_bytes(other_bytes),
        })

    return result


def get_size_distribution(user, source_id=None):

    files = visible_files(user, source_id)

    result = []

    for label, minimum, maximum in SIZE_RANGES:

        statement = (
            select(func.count())
            .select_from(files)
            .where(
                files.c.size_bytes >= minimum
            )
        )

        if maximum is not None:

            statement = statement.where(
                files.c.size_bytes < maximum
            )

        count = db.session.scalar(
            statement
        ) or 0

        result.append({
            "label": label,
            "count": count,
        })

    return result


def get_redundancy_statistics(user, source_id=None):

    files = visible_files(user, source_id)

    groups = db.session.execute(
        select(
            files.c.source_id,
            files.c.checksum,
            files.c.size_bytes,
            func.count().label("count"),
        )
        .where(
            files.c.checksum.is_not(None),
            files.c.checksum != "",
        )
        .group_by(
            files.c.source_id,
            files.c.checksum,
            files.c.size_bytes,
        )
        .having(func.count() > 1)
    ).all()

    duplicate_files = sum(
        row.count - 1
        for row in groups
    )

    redundant_bytes = sum(
        (row.count - 1) * row.size_bytes
        for row in groups
    )

    cutoff = (
        datetime.now(timezone.utc)
        - timedelta(days=DARK_DATA_DAYS)
    ).replace(tzinfo=None)

    dark_count, dark_bytes = db.session.execute(
        select(
            func.count(),
            func.coalesce(
                func.sum(files.c.size_bytes),
                0,
            ),
        )
        .select_from(files)
        .where(
            files.c.accessed_at.is_not(None),
            files.c.accessed_at <= cutoff,
        )
    ).one()

    unknown_access = db.session.scalar(
        select(func.count())
        .select_from(files)
        .where(
            files.c.accessed_at.is_(None)
        )
    ) or 0

    return {
        "duplicate_groups": len(groups),
        "duplicate_files": duplicate_files,
        "redundant_bytes": redundant_bytes,
        "redundant_size": format_bytes(
            redundant_bytes
        ),
        "dark_files": dark_count,
        "dark_bytes": dark_bytes,
        "dark_size": format_bytes(dark_bytes),
        "dark_days": DARK_DATA_DAYS,
        "unknown_access": unknown_access,
    }


def get_ecology_statistics(user, source_id=None):

    if not user.has_role("admin", "auditor"):

        return None

    report = db.session.scalar(
        select(EcologyReport)
        .where(
            EcologyReport.source_id.in_(
                visible_sources(user, source_id)
            )
        )
        .order_by(
            EcologyReport.created_at.desc(),
            EcologyReport.id.desc(),
        )
        .limit(1)
    )

    if report is None:

        return {
            "available": False,
        }

    return {
        "available": True,
        "id": report.id,
        "title": report.title,
        "source_name": report.source_name,
        "created_at": report.created_at,
        "total_size": format_bytes(
            report.total_bytes
        ),
        "optimization_size": format_bytes(
            report.optimization_bytes
        ),
        "optimization_percent": round(
            report.optimization_percent,
            2,
        ),
    }


def get_backup_statistics(user, source_id=None):

    if not user.has_role("admin", "auditor"):

        return None

    statement = select(func.count(Backup.id))

    if source_id is not None:

        statement = statement.where(
            Backup.source_id == source_id
        )

    total = db.session.scalar(
        statement
    ) or 0

    completed = db.session.scalar(
        statement.where(
            Backup.status == "completed"
        )
    ) or 0

    verified = db.session.scalar(
        statement.where(
            Backup.status == "completed",
            Backup.verified_at.is_not(None),
        )
    ) or 0

    return {
        "total": total,
        "completed": completed,
        "verified": verified,
    }


def get_recent_activity(user):

    if not user.has_role("admin", "auditor"):

        return None

    records = db.session.scalars(
        select(AuditLog)
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc(),
        )
        .limit(5)
    ).all()

    return records


def get_dashboard(user, source_id=None):

    sources = get_dashboard_sources(user)

    selected_source = None

    if source_id is not None:

        selected_source = next(
            (
                source
                for source in sources
                if source["id"] == source_id
            ),
            None,
        )

        if selected_source is None:

            raise PermissionError(
                "Источник недоступен."
            )

    inventory = get_inventory_statistics(user, source_id)

    redundancy = get_redundancy_statistics(user, source_id)

    redundancy["redundant_percent"] = percentage(
        redundancy["redundant_bytes"],
        inventory["total_bytes"],
    )

    redundancy["dark_percent"] = percentage(
        redundancy["dark_bytes"],
        inventory["total_bytes"],
    )

    return {
        "sources": sources,
        "selected_source": selected_source,
        "selected_source_id": source_id,
        "inventory": inventory,
        "redundancy": redundancy,
        "extensions": get_extension_distribution(user, source_id),
        "sizes": get_size_distribution(user, source_id),
        "ecology": get_ecology_statistics(user, source_id),
        "backups": get_backup_statistics(user, source_id),
        "activity": get_recent_activity(user),
        "generated_at": datetime.now(timezone.utc),
    }
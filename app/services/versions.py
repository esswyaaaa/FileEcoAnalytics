
import re

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import PureWindowsPath

from sqlalchemy import select

from app.extensions import db

from app.models import (
    FileObject,
    FileVersion
)

from app.services.analytics import (
    AnalyticsError,
    get_analysis_source,
    get_analysis_files,
    is_valid_checksum,
    normalize_datetime,
    serialize_analysis_file
)


VERSION_PATTERN = re.compile(
    r"^(?P<base>.+?)"
    r"[\s_.-]+"
    r"(?:version|ver|v|версия)"
    r"[\s_.-]*"
    r"(?P<number>[0-9]{1,9}"
    r"(?:\.[0-9]{1,9}){0,7})$",
    re.IGNORECASE
)


def utc_now():
    """Получение текущего времени в UTC."""

    return datetime.now(timezone.utc)


def get_latest_version(file_object_id):
    """Получение последней версии файла."""

    statement = (
        select(FileVersion)
        .where(
            FileVersion.file_object_id
            == file_object_id
        )
        .order_by(
            FileVersion.version_number.desc()
        )
        .limit(1)
    )

    return db.session.scalar(
        statement
    )


def register_file_version(
    file_object,
    user_id=None,
    detected_at=None
):
    """Регистрация новой версии содержимого."""

    if not file_object.is_file:
        return None

    if not file_object.is_automatic:
        return None

    if not file_object.is_present:
        return None

    if not is_valid_checksum(
        file_object.checksum
    ):
        return None

    if file_object.id is None:

        db.session.flush()

    latest_version = get_latest_version(
        file_object.id
    )

    checksum = file_object.checksum.lower()

    if latest_version is not None:

        same_checksum = (
            latest_version.checksum.lower()
            == checksum
        )

        same_size = (
            latest_version.size_bytes
            == file_object.size_bytes
        )

        if same_checksum and same_size:
            return None

        version_number = (
            latest_version.version_number + 1
        )

    else:

        version_number = 1

    version = FileVersion(
        file_object_id=file_object.id,

        source_id=file_object.source_id,

        version_number=version_number,

        name=file_object.name,

        relative_path=file_object.relative_path,

        extension=file_object.extension,

        size_bytes=file_object.size_bytes,

        checksum=checksum,

        owner_name=file_object.owner_name,

        created_at=file_object.created_at,

        modified_at=file_object.modified_at,

        accessed_at=file_object.accessed_at,

        detected_at=(
            normalize_datetime(detected_at)
            or utc_now()
        ),

        detected_by_id=user_id
    )

    db.session.add(
        version
    )

    return version


def serialize_file_version(version):
    """Подготовка сведений о версии."""

    created_at = normalize_datetime(
        version.created_at
    )

    modified_at = normalize_datetime(
        version.modified_at
    )

    accessed_at = normalize_datetime(
        version.accessed_at
    )

    detected_at = normalize_datetime(
        version.detected_at
    )

    return {
        "id": version.id,

        "file_object_id": (
            version.file_object_id
        ),

        "source_id": version.source_id,

        "version_number": (
            version.version_number
        ),

        "name": version.name,

        "relative_path": version.relative_path,

        "extension": version.extension,

        "size_bytes": version.size_bytes,

        "checksum": version.checksum,

        "owner_name": version.owner_name,

        "created_at": (
            created_at.isoformat()
            if created_at is not None
            else None
        ),

        "modified_at": (
            modified_at.isoformat()
            if modified_at is not None
            else None
        ),

        "accessed_at": (
            accessed_at.isoformat()
            if accessed_at is not None
            else None
        ),

        "detected_at": (
            detected_at.isoformat()
            if detected_at is not None
            else None
        ),

        "detected_by_id": (
            version.detected_by_id
        ),

        "detected_by": (
            version.detected_by.username
            if version.detected_by
            else None
        ),
    }


def get_file_versions(
    source_id,
    file_object_id
):
    """Получение истории конкретного файла."""

    get_analysis_source(
        source_id
    )

    file_object = db.session.get(
        FileObject,
        file_object_id
    )

    if (
        file_object is None
        or file_object.source_id != source_id
    ):

        raise AnalyticsError(
            "Файл не найден "
            "в выбранном источнике."
        )

    statement = (
        select(FileVersion)
        .where(
            FileVersion.source_id == source_id,

            FileVersion.file_object_id
            == file_object_id
        )
        .order_by(
            FileVersion.version_number.asc()
        )
    )

    versions = db.session.scalars(
        statement
    ).all()

    return [
        serialize_file_version(version)

        for version in versions
    ]


def get_source_version_history(source_id):
    """Получение истории версий источника."""

    get_analysis_source(
        source_id
    )

    statement = (
        select(FileVersion)
        .where(
            FileVersion.source_id
            == source_id
        )
        .order_by(
            FileVersion.detected_at.desc(),
            FileVersion.id.desc()
        )
    )

    versions = db.session.scalars(
        statement
    ).all()

    return [
        serialize_file_version(version)

        for version in versions
    ]


def normalize_version_number(number):
    """Преобразование номера версии в кортеж."""

    parts = [
        int(part)

        for part in number.split(".")
    ]

    while (
        len(parts) > 1
        and parts[-1] == 0
    ):

        parts.pop()

    return tuple(parts)


def parse_version_name(filename):
    """Извлечение номера версии из названия."""

    if not isinstance(filename, str):
        return None

    path = PureWindowsPath(
        filename
    )

    stem = path.stem

    extension = path.suffix.casefold()

    match = VERSION_PATTERN.fullmatch(
        stem
    )

    if match is None:
        return None

    base_name = (
        match.group("base")
        .strip(" ._-")
        .casefold()
    )

    if not base_name:
        return None

    version_label = match.group(
        "number"
    )

    version_number = normalize_version_number(
        version_label
    )

    return {
        "base_name": base_name,

        "extension": extension,

        "version_label": version_label,

        "version_number": version_number,
    }


def find_version_groups(
    source_id,
    files=None
):
    """Поиск потенциальных версионных копий."""

    if files is None:

        files = get_analysis_files(
            source_id
        )

    grouped_files = defaultdict(list)

    for file_object in files:

        if file_object.source_id != source_id:
            continue

        if not file_object.is_file:
            continue

        if not file_object.is_automatic:
            continue

        if not file_object.is_present:
            continue

        version_data = parse_version_name(
            file_object.name
        )

        if version_data is None:
            continue

        parent_path = str(
            PureWindowsPath(
                file_object.relative_path
            ).parent
        ).casefold()

        group_key = (
            parent_path,

            version_data["base_name"],

            version_data["extension"]
        )

        grouped_files[group_key].append({
            "file_object": file_object,

            "version_label": (
                version_data["version_label"]
            ),

            "version_number": (
                version_data["version_number"]
            ),
        })

    version_groups = []

    for group_key, members in grouped_files.items():

        distinct_versions = {
            member["version_number"]

            for member in members
        }

        if len(distinct_versions) < 2:
            continue

        parent_path, base_name, extension = (
            group_key
        )

        latest_version_number = max(
            distinct_versions
        )

        sorted_members = sorted(
            members,

            key=lambda member: (
                member["version_number"],

                -member["file_object"].id
            ),

            reverse=True
        )

        group_files = []

        older_files_count = 0

        older_size_bytes = 0

        latest_files_count = 0

        for member in sorted_members:

            file_object = member[
                "file_object"
            ]

            is_latest = (
                member["version_number"]
                == latest_version_number
            )

            file_data = serialize_analysis_file(
                file_object
            )

            file_data["version_label"] = (
                member["version_label"]
            )

            file_data["version_number"] = list(
                member["version_number"]
            )

            file_data["is_latest"] = (
                is_latest
            )

            file_data["is_older_version"] = (
                not is_latest
            )

            file_data["recommendation"] = (
                "keep"
                if is_latest
                else "review"
            )

            if is_latest:

                latest_files_count += 1

            else:

                older_files_count += 1

                older_size_bytes += (
                    file_object.size_bytes
                )

            group_files.append(
                file_data
            )

        latest_version_label = ".".join(
            str(part)

            for part in latest_version_number
        )

        version_groups.append({
            "source_id": source_id,

            "parent_path": parent_path,

            "base_name": base_name,

            "extension": extension,

            "files_count": len(members),

            "versions_count": (
                len(distinct_versions)
            ),

            "latest_version_label": (
                latest_version_label
            ),

            "latest_files_count": (
                latest_files_count
            ),

            "older_files_count": (
                older_files_count
            ),

            "older_size_bytes": (
                older_size_bytes
            ),

            "total_size_bytes": sum(
                member["file_object"].size_bytes

                for member in members
            ),

            "status": "potential",

            "files": group_files,
        })

    version_groups.sort(
        key=lambda group: (
            -group["older_size_bytes"],

            group["parent_path"],

            group["base_name"],

            group["extension"]
        )
    )

    return version_groups


def calculate_version_statistics(
    source_id,
    version_groups
):
    """Расчёт статистики версий."""

    statement = select(
        FileVersion
    ).where(
        FileVersion.source_id
        == source_id
    )

    history = db.session.scalars(
        statement
    ).all()

    historical_files = defaultdict(list)

    detached_versions_count = 0

    for version in history:

        if version.file_object_id is None:

            detached_versions_count += 1

            continue

        historical_files[
            version.file_object_id
        ].append(
            version
        )

    changed_files_count = sum(
        1

        for versions in historical_files.values()

        if len(versions) > 1
    )

    content_changes_count = sum(
        1

        for version in history

        if version.version_number > 1
    )

    return {
        "history_records_count": (
            len(history)
        ),

        "tracked_files_count": (
            len(historical_files)
        ),

        "changed_files_count": (
            changed_files_count
        ),

        "content_changes_count": (
            content_changes_count
        ),

        "detached_versions_count": (
            detached_versions_count
        ),

        "version_groups_count": (
            len(version_groups)
        ),

        "version_files_count": sum(
            group["files_count"]

            for group in version_groups
        ),

        "older_files_count": sum(
            group["older_files_count"]

            for group in version_groups
        ),

        "older_size_bytes": sum(
            group["older_size_bytes"]

            for group in version_groups
        ),
    }


def analyze_versions(
    source_id,
    files=None
):
    """Комплексный анализ версий файлов."""

    if files is None:

        files = get_analysis_files(
            source_id
        )

    version_groups = find_version_groups(
        source_id=source_id,

        files=files
    )

    statistics = calculate_version_statistics(
        source_id=source_id,

        version_groups=version_groups
    )

    return {
        "source_id": source_id,

        "analyzed_at": utc_now().isoformat(),

        "statistics": statistics,

        "version_groups": version_groups,
    }

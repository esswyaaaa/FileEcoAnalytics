
import hashlib
import json
import re

from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select

from app.extensions import db

from app.models import (
    DataSource,
    FileObject,
    DuplicateConfirmation,
    AuditLog,
    User
)


class AnalyticsError(Exception):
    """Ошибка выполнения аналитических операций."""

    pass


def utc_now():
    """Получение текущего времени в UTC."""

    return datetime.now(timezone.utc)


def normalize_datetime(value):
    """Приведение даты и времени к UTC."""

    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    )


def get_analysis_source(source_id):
    """Получение источника для анализа."""

    source = db.session.get(
        DataSource,
        source_id
    )

    if source is None:
        raise AnalyticsError(
            "Источник данных не найден."
        )

    if not source.is_active:
        raise AnalyticsError(
            "Источник данных отключён."
        )

    return source


def get_analysis_files(source_id):
    """Получение файлов, пригодных для анализа."""

    get_analysis_source(source_id)

    statement = (
        select(FileObject)
        .where(
            FileObject.source_id == source_id,
            FileObject.object_type == "file",
            FileObject.origin == "automatic",
            FileObject.is_present.is_(True)
        )
        .order_by(
            FileObject.id.asc()
        )
    )

    return db.session.scalars(
        statement
    ).all()


def is_valid_checksum(checksum):
    """Проверка контрольной суммы SHA-256."""

    if not isinstance(checksum, str):
        return False

    return re.fullmatch(
        r"[0-9a-fA-F]{64}",
        checksum
    ) is not None


def serialize_analysis_file(file_object):
    """Подготовка метаданных файла для анализа."""

    created_at = normalize_datetime(
        file_object.created_at
    )

    modified_at = normalize_datetime(
        file_object.modified_at
    )

    accessed_at = normalize_datetime(
        file_object.accessed_at
    )

    scanned_at = normalize_datetime(
        file_object.scanned_at
    )

    return {
        "id": file_object.id,
        "source_id": file_object.source_id,
        "name": file_object.name,
        "relative_path": file_object.relative_path,
        "extension": file_object.extension,
        "size_bytes": file_object.size_bytes,
        "checksum": file_object.checksum,
        "owner_name": file_object.owner_name,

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

        "scanned_at": (
            scanned_at.isoformat()
            if scanned_at is not None
            else None
        ),
    }


def calculate_group_signature(
    source_id,
    checksum,
    size_bytes,
    files
):
    """Расчёт контрольной суммы состава группы."""

    members = []

    for file_object in files:

        members.append({
            "id": file_object.id,
            "relative_path": (
                file_object.relative_path.casefold()
            ),
        })

    members.sort(
        key=lambda item: (
            item["id"],
            item["relative_path"]
        )
    )

    payload = {
        "source_id": source_id,
        "checksum": checksum.lower(),
        "size_bytes": size_bytes,
        "members": members,
    }

    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":")
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def select_preferred_file(files):
    """Выбор рекомендуемого экземпляра для сохранения."""

    if not files:
        raise AnalyticsError(
            "Группа файлов пуста."
        )

    minimum_date = datetime.min.replace(
        tzinfo=timezone.utc
    )

    def sorting_key(file_object):

        accessed_at = normalize_datetime(
            file_object.accessed_at
        )

        modified_at = normalize_datetime(
            file_object.modified_at
        )

        return (
            accessed_at or minimum_date,
            modified_at or minimum_date,
            -file_object.id
        )

    return max(
        files,
        key=sorting_key
    )


def get_duplicate_confirmations(source_id):
    """Получение сохранённых решений по дубликатам."""

    statement = (
        select(DuplicateConfirmation)
        .where(
            DuplicateConfirmation.source_id
            == source_id
        )
    )

    confirmations = db.session.scalars(
        statement
    ).all()

    return {
        confirmation.group_signature: confirmation

        for confirmation in confirmations
    }


def serialize_confirmation(confirmation):
    """Подготовка решения дата-стюарда."""

    if confirmation is None:

        return {
            "id": None,
            "status": "pending",
            "status_title": "Ожидает подтверждения",
            "comment": None,
            "confirmed_by": None,
            "confirmed_at": None,
        }

    confirmed_at = normalize_datetime(
        confirmation.confirmed_at
    )

    return {
        "id": confirmation.id,

        "status": confirmation.status,

        "status_title": (
            confirmation.status_title
        ),

        "comment": confirmation.comment,

        "confirmed_by": (
            confirmation.confirmed_by.username
            if confirmation.confirmed_by
            else None
        ),

        "confirmed_at": (
            confirmed_at.isoformat()
            if confirmed_at is not None
            else None
        ),
    }


def find_duplicate_groups(
    source_id,
    files=None
):
    """Обнаружение групп полных дубликатов."""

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

        if not is_valid_checksum(
            file_object.checksum
        ):
            continue

        group_key = (
            file_object.checksum.lower(),
            file_object.size_bytes
        )

        grouped_files[group_key].append(
            file_object
        )

    confirmations = get_duplicate_confirmations(
        source_id
    )

    duplicate_groups = []

    for group_key, members in grouped_files.items():

        if len(members) < 2:
            continue

        checksum, size_bytes = group_key

        preferred_file = select_preferred_file(
            members
        )

        group_signature = calculate_group_signature(
            source_id=source_id,
            checksum=checksum,
            size_bytes=size_bytes,
            files=members
        )

        confirmation = confirmations.get(
            group_signature
        )

        group_files = []

        sorted_members = sorted(
            members,
            key=lambda item: (
                item.id != preferred_file.id,
                item.relative_path.casefold(),
                item.id
            )
        )

        for file_object in sorted_members:

            file_data = serialize_analysis_file(
                file_object
            )

            is_preferred = (
                file_object.id == preferred_file.id
            )

            file_data["is_preferred"] = (
                is_preferred
            )

            file_data["is_redundant"] = (
                not is_preferred
            )

            file_data["recommendation"] = (
                "keep"
                if is_preferred
                else "review"
            )

            group_files.append(
                file_data
            )

        files_count = len(members)

        redundant_files_count = (
            files_count - 1
        )

        duplicate_groups.append({
            "source_id": source_id,

            "group_signature": group_signature,

            "checksum": checksum,

            "size_bytes": size_bytes,

            "files_count": files_count,

            "total_size_bytes": (
                files_count * size_bytes
            ),

            "redundant_files_count": (
                redundant_files_count
            ),

            "redundant_size_bytes": (
                redundant_files_count * size_bytes
            ),

            "preferred_file_id": (
                preferred_file.id
            ),

            "files": group_files,

            "confirmation": serialize_confirmation(
                confirmation
            ),
        })

    duplicate_groups.sort(
        key=lambda group: (
            -group["redundant_size_bytes"],
            -group["files_count"],
            group["checksum"],
            group["group_signature"]
        )
    )

    return duplicate_groups


def calculate_duplicate_statistics(
    files,
    duplicate_groups
):
    """Расчёт статистических показателей дубликатов."""

    total_files_count = len(files)

    total_size_bytes = sum(
        file_object.size_bytes
        for file_object in files
    )

    duplicate_files_count = sum(
        group["files_count"]
        for group in duplicate_groups
    )

    redundant_files_count = sum(
        group["redundant_files_count"]
        for group in duplicate_groups
    )

    redundant_size_bytes = sum(
        group["redundant_size_bytes"]
        for group in duplicate_groups
    )

    confirmed_groups = [
        group
        for group in duplicate_groups
        if group["confirmation"]["status"]
        == "confirmed"
    ]

    rejected_groups = [
        group
        for group in duplicate_groups
        if group["confirmation"]["status"]
        == "rejected"
    ]

    pending_groups = [
        group
        for group in duplicate_groups
        if group["confirmation"]["status"]
        == "pending"
    ]

    candidate_groups = [
        group
        for group in duplicate_groups
        if group["confirmation"]["status"]
        != "rejected"
    ]

    confirmed_redundant_size_bytes = sum(
        group["redundant_size_bytes"]
        for group in confirmed_groups
    )

    candidate_redundant_size_bytes = sum(
        group["redundant_size_bytes"]
        for group in candidate_groups
    )

    files_without_checksum_count = sum(
        1
        for file_object in files
        if not is_valid_checksum(
            file_object.checksum
        )
    )

    duplicate_files_percent = (
        duplicate_files_count
        / total_files_count
        * 100
        if total_files_count > 0
        else 0.0
    )

    redundant_files_percent = (
        redundant_files_count
        / total_files_count
        * 100
        if total_files_count > 0
        else 0.0
    )

    redundant_size_percent = (
        redundant_size_bytes
        / total_size_bytes
        * 100
        if total_size_bytes > 0
        else 0.0
    )

    return {
        "total_files_count": total_files_count,

        "total_size_bytes": total_size_bytes,

        "duplicate_groups_count": (
            len(duplicate_groups)
        ),

        "duplicate_files_count": (
            duplicate_files_count
        ),

        "redundant_files_count": (
            redundant_files_count
        ),

        "redundant_size_bytes": (
            redundant_size_bytes
        ),

        "confirmed_groups_count": (
            len(confirmed_groups)
        ),

        "rejected_groups_count": (
            len(rejected_groups)
        ),

        "pending_groups_count": (
            len(pending_groups)
        ),

        "confirmed_redundant_size_bytes": (
            confirmed_redundant_size_bytes
        ),

        "candidate_redundant_size_bytes": (
            candidate_redundant_size_bytes
        ),

        "files_without_checksum_count": (
            files_without_checksum_count
        ),

        "duplicate_files_percent": round(
            duplicate_files_percent,
            2
        ),

        "redundant_files_percent": round(
            redundant_files_percent,
            2
        ),

        "redundant_size_percent": round(
            redundant_size_percent,
            2
        ),
    }


def analyze_duplicates(source_id):
    """Выполнение анализа полных дубликатов."""

    files = get_analysis_files(
        source_id
    )

    duplicate_groups = find_duplicate_groups(
        source_id=source_id,
        files=files
    )

    statistics = calculate_duplicate_statistics(
        files=files,
        duplicate_groups=duplicate_groups
    )

    return {
        "source_id": source_id,

        "analyzed_at": utc_now().isoformat(),

        "statistics": statistics,

        "duplicate_groups": duplicate_groups,
    }


def confirm_duplicate_group(
    source_id,
    group_signature,
    user_id,
    status,
    comment=None
):
    """Сохранение решения дата-стюарда."""

    user = db.session.get(
        User,
        user_id
    )

    if (
        user is None
        or not user.is_active
        or not user.has_role("steward")
    ):
        raise AnalyticsError(
            "Подтверждать дубликаты может "
            "только дата-стюард."
        )

    if status not in (
        "confirmed",
        "rejected"
    ):
        raise AnalyticsError(
            "Указан недопустимый статус."
        )

    if not is_valid_checksum(
        group_signature
    ):
        raise AnalyticsError(
            "Указан недопустимый "
            "идентификатор группы."
        )

    group_signature = group_signature.lower()

    comment = str(
        comment or ""
    ).strip() or None

    if comment and len(comment) > 2000:

        raise AnalyticsError(
            "Комментарий не должен превышать "
            "2000 символов."
        )

    duplicate_groups = find_duplicate_groups(
        source_id
    )

    selected_group = next(
        (
            group
            for group in duplicate_groups
            if group["group_signature"]
            == group_signature
        ),
        None
    )

    if selected_group is None:

        raise AnalyticsError(
            "Группа дубликатов не найдена "
            "или её состав изменился. "
            "Выполните анализ повторно."
        )

    statement = select(
        DuplicateConfirmation
    ).where(
        DuplicateConfirmation.source_id
        == source_id,

        DuplicateConfirmation.group_signature
        == group_signature
    )

    confirmation = db.session.scalar(
        statement
    )

    before = (
        serialize_confirmation(confirmation)
        if confirmation is not None
        else None
    )

    if confirmation is not None:

        if (
            confirmation.status == status
            and confirmation.comment == comment
        ):
            return confirmation

    try:

        if confirmation is None:

            confirmation = DuplicateConfirmation(
                source_id=source_id,

                checksum=(
                    selected_group["checksum"]
                ),

                size_bytes=(
                    selected_group["size_bytes"]
                ),

                files_count=(
                    selected_group["files_count"]
                ),

                group_signature=group_signature,

                status=status,

                comment=comment,

                confirmed_by_id=user_id,

                confirmed_at=utc_now()
            )

            db.session.add(
                confirmation
            )

        else:

            confirmation.status = status

            confirmation.comment = comment

            confirmation.confirmed_by_id = (
                user_id
            )

            confirmation.confirmed_at = (
                utc_now()
            )

            confirmation.confirmed_by = user

        db.session.flush()

        after = serialize_confirmation(
            confirmation
        )

        details = {
            "source_id": source_id,

            "group_signature": group_signature,

            "checksum": (
                selected_group["checksum"]
            ),

            "files_count": (
                selected_group["files_count"]
            ),

            "redundant_size_bytes": (
                selected_group[
                    "redundant_size_bytes"
                ]
            ),

            "before": before,

            "after": after,
        }

        audit_log = AuditLog(
            user_id=user_id,

            action="duplicate_confirmation",

            entity_type="duplicate_group",

            entity_id=confirmation.id,

            details=json.dumps(
                details,
                ensure_ascii=False
            ),

            status="success"
        )

        db.session.add(
            audit_log
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    return confirmation

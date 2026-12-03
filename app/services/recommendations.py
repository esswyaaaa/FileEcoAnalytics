
import json
import time

from datetime import datetime, timezone
from uuid import uuid4

from flask import current_app
from pymongo.errors import PyMongoError

from app.extensions import db

from app.models import (
    AuditLog,
    User
)

from app.mongo import get_mongo_db

from app.services.analytics import (
    AnalyticsError,
    get_analysis_source,
    get_analysis_files,
    normalize_datetime,
    serialize_analysis_file,
    find_duplicate_groups,
    calculate_duplicate_statistics
)

from app.services.versions import (
    analyze_versions
)

from app.services.dark_data import (
    DEFAULT_INACTIVITY_DAYS,
    validate_inactivity_days,
    analyze_dark_data,
    calculate_percentage
)


REASON_TITLES = {
    "duplicate": "Полный дубликат",

    "older_version": (
        "Потенциальная старая версия"
    ),

    "dark_data": (
        "Длительное отсутствие обращений"
    ),

    "unknown_access_date": (
        "Неизвестная дата обращения"
    ),

    "invalid_access_date": (
        "Некорректная дата обращения"
    ),
}


ACTION_TITLES = {
    "delete": "Рассмотреть удаление",

    "archive": "Рассмотреть архивирование",

    "review": "Требуется проверка",

    "keep": "Рекомендуется сохранить",
}


PROTECTION_TITLES = {
    "preferred_duplicate": (
        "Рекомендуемый экземпляр "
        "группы дубликатов"
    ),

    "latest_version": (
        "Последняя версия по номеру"
    ),
}


def utc_now():
    """Получение текущего времени UTC."""

    return datetime.now(timezone.utc)


def create_recommendation(file_object):
    """Создание записи рекомендации."""

    recommendation = serialize_analysis_file(
        file_object
    )

    recommendation.update({
        "reasons": [],

        "reason_titles": [],

        "protection_reasons": [],

        "protection_titles": [],

        "duplicate_status": None,

        "duplicate_group_signature": None,

        "version_label": None,

        "inactivity_days": None,

        "action": "review",

        "action_title": (
            ACTION_TITLES["review"]
        ),

        "is_protected": False,

        "requires_confirmation": True,

        "potential_released_bytes": 0,
    })

    return recommendation


def add_reason(recommendation, reason):
    """Добавление причины без повторений."""

    if reason not in recommendation["reasons"]:

        recommendation["reasons"].append(
            reason
        )

        recommendation["reason_titles"].append(
            REASON_TITLES[reason]
        )


def add_protection(recommendation, reason):
    """Добавление причины сохранения файла."""

    if reason not in recommendation[
        "protection_reasons"
    ]:

        recommendation[
            "protection_reasons"
        ].append(reason)

        recommendation[
            "protection_titles"
        ].append(
            PROTECTION_TITLES[reason]
        )

    recommendation["is_protected"] = True


def determine_recommendation_action(
    recommendation
):
    """Выбор итоговой рекомендации."""

    reasons = recommendation["reasons"]

    duplicate_status = recommendation[
        "duplicate_status"
    ]

    if recommendation["is_protected"]:

        action = "keep"

    elif (
        "duplicate" in reasons
        and duplicate_status == "confirmed"
    ):

        action = "delete"

    elif (
        "older_version" in reasons
        or "dark_data" in reasons
    ):

        action = "archive"

    else:

        action = "review"

    recommendation["action"] = action

    recommendation["action_title"] = (
        ACTION_TITLES[action]
    )

    recommendation["requires_confirmation"] = (
        action != "keep"
    )

    if action in ("delete", "archive"):

        recommendation[
            "potential_released_bytes"
        ] = recommendation["size_bytes"]

    else:

        recommendation[
            "potential_released_bytes"
        ] = 0

    return recommendation


def build_recommendations(
    files,
    duplicate_groups,
    version_groups,
    dark_data_result
):
    """Объединение результатов анализа."""

    files_by_id = {
        file_object.id: file_object

        for file_object in files
    }

    recommendations = {}

    protected_files = {}

    def get_recommendation(file_id):

        if file_id not in files_by_id:

            return None

        if file_id not in recommendations:

            recommendations[file_id] = (
                create_recommendation(
                    files_by_id[file_id]
                )
            )

        return recommendations[file_id]

    def protect_file(file_id, reason):

        if file_id not in files_by_id:

            return

        protected_files.setdefault(
            file_id,
            set()
        ).add(reason)

    # 1. Обработка групп дубликатов.

    for group in duplicate_groups:

        confirmation_status = group[
            "confirmation"
        ]["status"]

        preferred_file_id = group[
            "preferred_file_id"
        ]

        # Сохраняем минимум один экземпляр
        # каждой обнаруженной группы.

        protect_file(
            preferred_file_id,
            "preferred_duplicate"
        )

        for file_data in group["files"]:

            file_id = file_data["id"]

            if file_data["is_preferred"]:

                continue

            if confirmation_status == "rejected":

                continue

            recommendation = get_recommendation(
                file_id
            )

            if recommendation is None:

                continue

            add_reason(
                recommendation,
                "duplicate"
            )

            recommendation["duplicate_status"] = (
                confirmation_status
            )

            recommendation[
                "duplicate_group_signature"
            ] = group["group_signature"]

    # 2. Обработка потенциальных версий.

    for group in version_groups:

        for file_data in group["files"]:

            file_id = file_data["id"]

            if file_data["is_latest"]:

                protect_file(
                    file_id,
                    "latest_version"
                )

                continue

            if not file_data["is_older_version"]:

                continue

            recommendation = get_recommendation(
                file_id
            )

            if recommendation is None:

                continue

            add_reason(
                recommendation,
                "older_version"
            )

            recommendation["version_label"] = (
                file_data["version_label"]
            )

    # 3. Обработка тёмных данных.

    for file_data in dark_data_result[
        "dark_files"
    ]:

        recommendation = get_recommendation(
            file_data["id"]
        )

        if recommendation is None:

            continue

        add_reason(
            recommendation,
            "dark_data"
        )

        recommendation["inactivity_days"] = (
            file_data["inactivity_days"]
        )

    # 4. Обработка неизвестных дат обращения.

    for file_data in dark_data_result[
        "unknown_files"
    ]:

        recommendation = get_recommendation(
            file_data["id"]
        )

        if recommendation is None:

            continue

        add_reason(
            recommendation,
            "unknown_access_date"
        )

    # 5. Обработка некорректных дат обращения.

    for file_data in dark_data_result[
        "invalid_files"
    ]:

        recommendation = get_recommendation(
            file_data["id"]
        )

        if recommendation is None:

            continue

        add_reason(
            recommendation,
            "invalid_access_date"
        )

    # 6. Применение правил защиты.

    for file_id, reasons in protected_files.items():

        recommendation = get_recommendation(
            file_id
        )

        if recommendation is None:

            continue

        for reason in sorted(reasons):

            add_protection(
                recommendation,
                reason
            )

    # 7. Формирование итогового решения.

    result = []

    for recommendation in recommendations.values():

        determine_recommendation_action(
            recommendation
        )

        result.append(recommendation)

    action_priority = {
        "delete": 0,

        "archive": 1,

        "review": 2,

        "keep": 3,
    }

    result.sort(
        key=lambda item: (
            action_priority[item["action"]],

            -item["potential_released_bytes"],

            -item["size_bytes"],

            item["relative_path"].casefold(),

            item["id"]
        )
    )

    return result


def calculate_recommendation_statistics(
    files,
    recommendations
):
    """Расчёт потенциально освобождаемого объёма."""

    total_files_count = len(files)

    total_size_bytes = sum(
        file_object.size_bytes

        for file_object in files
    )

    delete_candidates = [
        item

        for item in recommendations

        if item["action"] == "delete"
    ]

    archive_candidates = [
        item

        for item in recommendations

        if item["action"] == "archive"
    ]

    review_candidates = [
        item

        for item in recommendations

        if item["action"] == "review"
    ]

    protected_files = [
        item

        for item in recommendations

        if item["action"] == "keep"
    ]

    delete_size_bytes = sum(
        item["potential_released_bytes"]

        for item in delete_candidates
    )

    archive_size_bytes = sum(
        item["potential_released_bytes"]

        for item in archive_candidates
    )

    review_size_bytes = sum(
        item["size_bytes"]

        for item in review_candidates
    )

    protected_size_bytes = sum(
        item["size_bytes"]

        for item in protected_files
    )

    potential_released_bytes = (
        delete_size_bytes
        + archive_size_bytes
    )

    candidate_files_count = (
        len(delete_candidates)
        + len(archive_candidates)
    )

    projected_size_bytes = max(
        0,

        total_size_bytes
        - potential_released_bytes
    )

    overlapping_files_count = sum(
        1

        for item in recommendations

        if len(item["reasons"]) > 1
    )

    return {
        "total_files_count": (
            total_files_count
        ),

        "total_size_bytes": (
            total_size_bytes
        ),

        "recommendations_count": (
            len(recommendations)
        ),

        "candidate_files_count": (
            candidate_files_count
        ),

        "delete_candidates_count": (
            len(delete_candidates)
        ),

        "delete_size_bytes": (
            delete_size_bytes
        ),

        "archive_candidates_count": (
            len(archive_candidates)
        ),

        "archive_size_bytes": (
            archive_size_bytes
        ),

        "review_candidates_count": (
            len(review_candidates)
        ),

        "review_size_bytes": (
            review_size_bytes
        ),

        "protected_files_count": (
            len(protected_files)
        ),

        "protected_size_bytes": (
            protected_size_bytes
        ),

        "overlapping_files_count": (
            overlapping_files_count
        ),

        "potential_released_bytes": (
            potential_released_bytes
        ),

        "projected_size_bytes": (
            projected_size_bytes
        ),

        "potential_reduction_percent": (
            calculate_percentage(
                potential_released_bytes,

                total_size_bytes
            )
        ),

        "candidate_files_percent": (
            calculate_percentage(
                candidate_files_count,

                total_files_count
            )
        ),

        "projected_files_count": (
            total_files_count
            - candidate_files_count
        ),
    }


def check_analysis_permission(
    source,
    user_id
):
    """Проверка права запуска анализа."""

    user = db.session.get(
        User,
        user_id
    )

    if user is None or not user.is_active:

        raise AnalyticsError(
            "Пользователь не найден "
            "или отключён."
        )

    if user.has_role("admin", "steward"):

        return user

    if (
        user.has_role("owner")
        and source.owner_id == user.id
    ):

        return user

    raise AnalyticsError(
        "Недостаточно прав "
        "для запуска анализа."
    )


def check_history_permission(
    source,
    user_id
):
    """Проверка права просмотра истории."""

    user = db.session.get(
        User,
        user_id
    )

    if user is None or not user.is_active:

        raise AnalyticsError(
            "Пользователь не найден "
            "или отключён."
        )

    if user.has_role(
        "admin",
        "steward",
        "auditor"
    ):

        return user

    if (
        user.has_role("owner")
        and source.owner_id == user.id
    ):

        return user

    raise AnalyticsError(
        "Недостаточно прав "
        "для просмотра истории."
    )


def build_analysis_result(
    source_id,
    inactivity_days=DEFAULT_INACTIVITY_DAYS
):
    """Формирование комплексного результата."""

    started = time.perf_counter()

    inactivity_days = validate_inactivity_days(
        inactivity_days
    )

    source = get_analysis_source(
        source_id
    )

    reference_time = utc_now()

    files = get_analysis_files(
        source_id
    )

    # Анализ дубликатов.

    duplicate_groups = find_duplicate_groups(
        source_id=source_id,

        files=files
    )

    duplicate_statistics = (
        calculate_duplicate_statistics(
            files=files,

            duplicate_groups=duplicate_groups
        )
    )

    # Анализ версий.

    version_result = analyze_versions(
        source_id=source_id,

        files=files
    )

    # Анализ тёмных данных.

    dark_data_result = analyze_dark_data(
        source_id=source_id,

        inactivity_days=inactivity_days,

        files=files,

        reference_time=reference_time
    )

    # Объединение результатов.

    recommendations = build_recommendations(
        files=files,

        duplicate_groups=duplicate_groups,

        version_groups=version_result[
            "version_groups"
        ],

        dark_data_result=dark_data_result
    )

    recommendation_statistics = (
        calculate_recommendation_statistics(
            files=files,

            recommendations=recommendations
        )
    )

    last_scan_at = normalize_datetime(
        source.last_scan_at
    )

    result = {
        "analysis_id": uuid4().hex,

        "schema_version": 1,

        "source_id": source_id,

        "source_name": source.name,

        "analyzed_at": (
            reference_time.isoformat()
        ),

        "last_scan_at": (
            last_scan_at.isoformat()

            if last_scan_at is not None
            else None
        ),

        "inactivity_days": (
            inactivity_days
        ),

        "has_inventory": (
            last_scan_at is not None
        ),

        "duplicate_analysis": {
            "statistics": (
                duplicate_statistics
            ),

            "duplicate_groups": (
                duplicate_groups
            ),
        },

        "version_analysis": (
            version_result
        ),

        "dark_data_analysis": (
            dark_data_result
        ),

        "recommendations": (
            recommendations
        ),

        "statistics": (
            recommendation_statistics
        ),

        "duration_seconds": round(
            time.perf_counter() - started,
            6
        ),
    }

    return result


def save_analysis_snapshot(result):
    """Сохранение сводного анализа в MongoDB."""

    mongo_db = get_mongo_db()

    snapshot = {
        "_id": result["analysis_id"],

        "schema_version": (
            result["schema_version"]
        ),

        "source_id": result["source_id"],

        "source_name": result["source_name"],

        "user_id": result["user_id"],

        "username": result["username"],

        "analyzed_at": datetime.fromisoformat(
            result["analyzed_at"]
        ),

        "last_scan_at": (
            result["last_scan_at"]
        ),

        "inactivity_days": (
            result["inactivity_days"]
        ),

        "has_inventory": (
            result["has_inventory"]
        ),

        "duration_seconds": (
            result["duration_seconds"]
        ),

        "statistics": (
            result["statistics"]
        ),

        "duplicate_statistics": (
            result["duplicate_analysis"][
                "statistics"
            ]
        ),

        "version_statistics": (
            result["version_analysis"][
                "statistics"
            ]
        ),

        "dark_data_statistics": (
            result["dark_data_analysis"][
                "statistics"
            ]
        ),

        "inactivity_distribution": (
            result["dark_data_analysis"][
                "distribution"
            ]
        ),

        "recommendations_saved": False,
    }

    mongo_db.analysis_runs.insert_one(
        snapshot
    )

    # Каждая рекомендация сохраняется
    # отдельным документом MongoDB.
    #
    # Это предотвращает чрезмерное увеличение
    # размера одного BSON-документа.

    documents = []

    for recommendation in result[
        "recommendations"
    ]:

        document = {
            "_id": (
                f"{result['analysis_id']}:"
                f"{recommendation['id']}"
            ),

            "analysis_id": (
                result["analysis_id"]
            ),

            "source_id": (
                result["source_id"]
            ),

            "file_object_id": (
                recommendation["id"]
            ),

            "analyzed_at": (
                snapshot["analyzed_at"]
            ),

            "recommendation": (
                recommendation
            ),
        }

        documents.append(document)

        # Сохраняем документы пакетами.

        if len(documents) >= 500:

            mongo_db.recommendations.insert_many(
                documents
            )

            documents = []

    if documents:

        mongo_db.recommendations.insert_many(
            documents
        )

    mongo_db.analysis_runs.update_one(
        {
            "_id": result["analysis_id"]
        },
        {
            "$set": {
                "recommendations_saved": True
            }
        }
    )


def run_comprehensive_analysis(
    source_id,
    user_id,
    inactivity_days=DEFAULT_INACTIVITY_DAYS
):
    """Запуск анализа с журналированием."""

    source = get_analysis_source(
        source_id
    )

    user = check_analysis_permission(
        source=source,

        user_id=user_id
    )

    if source.last_scan_at is None:

        raise AnalyticsError(
            "Сначала выполните "
            "инвентаризацию источника."
        )

    result = build_analysis_result(
        source_id=source_id,

        inactivity_days=inactivity_days
    )

    result["user_id"] = user.id

    result["username"] = user.username

    details = {
        "analysis_id": (
            result["analysis_id"]
        ),

        "source_id": source_id,

        "inactivity_days": (
            result["inactivity_days"]
        ),

        "statistics": (
            result["statistics"]
        ),

        "duration_seconds": (
            result["duration_seconds"]
        ),
    }

    audit = AuditLog(
        user_id=user_id,

        action="comprehensive_analysis",

        entity_type="data_source",

        entity_id=source_id,

        details=json.dumps(
            details,

            ensure_ascii=False
        ),

        status="success"
    )

    try:

        db.session.add(audit)

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    result["snapshot_saved"] = True

    try:

        save_analysis_snapshot(
            result
        )

    except PyMongoError:

        result["snapshot_saved"] = False

        current_app.logger.exception(
            "Не удалось полностью сохранить "
            "результаты анализа в MongoDB."
        )

    return result


def get_analysis_history(
    source_id,
    user_id,
    limit=20
):
    """Получение истории комплексных анализов."""

    source = get_analysis_source(
        source_id
    )

    check_history_permission(
        source=source,

        user_id=user_id
    )

    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= 100
    ):

        raise AnalyticsError(
            "Количество записей должно "
            "составлять от 1 до 100."
        )

    mongo_db = get_mongo_db()

    try:

        history = list(
            mongo_db.analysis_runs.find(
                {
                    "source_id": source_id
                }
            ).sort(
                "analyzed_at",
                -1
            ).limit(limit)
        )

    except PyMongoError as error:

        raise AnalyticsError(
            "История анализа временно "
            "недоступна."
        ) from error

    return history


def get_saved_analysis(
    source_id,
    analysis_id,
    user_id
):
    """Получение сохранённого анализа."""

    source = get_analysis_source(
        source_id
    )

    check_history_permission(
        source=source,

        user_id=user_id
    )

    mongo_db = get_mongo_db()

    try:

        snapshot = mongo_db.analysis_runs.find_one(
            {
                "_id": analysis_id,

                "source_id": source_id,
            }
        )

        if snapshot is None:

            raise AnalyticsError(
                "Результат анализа не найден."
            )

        if snapshot.get(
            "recommendations_saved",
            False
        ):

            documents = list(
                mongo_db.recommendations.find(
                    {
                        "analysis_id": analysis_id,

                        "source_id": source_id,
                    }
                ).sort(
                    "recommendation.potential_released_bytes",
                    -1
                )
            )

            snapshot["recommendations"] = [
                document["recommendation"]

                for document in documents
            ]

        else:

            # Частично сохранённые результаты
            # не выдаются за полный перечень.

            snapshot["recommendations"] = []

    except PyMongoError as error:

        raise AnalyticsError(
            "Не удалось получить "
            "сохранённый анализ."
        ) from error

    return snapshot

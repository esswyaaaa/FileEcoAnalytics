
import hashlib
import json

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from pymongo.errors import ServerSelectionTimeoutError
from sqlalchemy import select, func

from app.extensions import db

from app.models import (
    User,
    Role,
    DataSource,
    FileObject,
    FileVersion,
    DuplicateConfirmation,
    AuditLog
)

from app.services import inventory as inventory_service
from app.services import recommendations as recommendations_service
from app.routes import inventory as inventory_routes

from app.services.inventory import inventory_source

from app.services.analytics import (
    AnalyticsError,
    get_analysis_files,
    analyze_duplicates,
    confirm_duplicate_group
)

from app.services.versions import (
    analyze_versions,
    parse_version_name,
    get_file_versions,
    get_source_version_history
)

from app.services.dark_data import (
    validate_inactivity_days,
    calculate_inactivity_days,
    analyze_dark_data
)

from app.services.recommendations import (
    build_analysis_result,
    run_comprehensive_analysis,
    get_analysis_history,
    get_saved_analysis
)


TEST_PASSWORD = "TestPassword2026!"

REFERENCE_TIME = datetime(
    2026, 12, 1, 12, 0, 0,
    tzinfo=timezone.utc
)


# ==========================================
# Подготовка тестовой среды
# ==========================================

@pytest.fixture
def analytics_env(app, tmp_path, monkeypatch):
    """Изолированная среда аналитического модуля."""

    root = tmp_path / "data_sources"
    root.mkdir()

    demo = root / "demo"
    demo.mkdir()

    documents = demo / "documents"
    documents.mkdir()

    archive = demo / "archive"
    archive.mkdir()

    test_files = {
        "report.txt": b"FileEco Analytics",
        "notes.txt": b"File system research",
        "documents/document.txt": b"Test document",
        "documents/copy.txt": b"Test document",
        "archive/old.txt": b"Archived data",
        "report_v1.txt": b"First report version",
        "report_v2.txt": b"Second report version",
    }

    for relative_path, content in test_files.items():

        (demo / relative_path).write_bytes(content)

    monkeypatch.setattr(
        inventory_service,
        "get_sources_root",
        lambda: root
    )

    monkeypatch.setattr(
        inventory_routes,
        "get_sources_root",
        lambda: root
    )

    # Имитация MongoDB.

    mongo = MagicMock()

    mongo.inventory_snapshots.find.return_value \
        .sort.return_value.limit.return_value = []

    mongo.analysis_runs.find.return_value \
        .sort.return_value.limit.return_value = []

    mongo.analysis_runs.find_one.return_value = None

    mongo.recommendations.find.return_value \
        .sort.return_value = []

    monkeypatch.setattr(
        inventory_service,
        "get_mongo_db",
        lambda: mongo
    )

    monkeypatch.setattr(
        inventory_routes,
        "get_mongo_db",
        lambda: mongo
    )

    monkeypatch.setattr(
        recommendations_service,
        "get_mongo_db",
        lambda: mongo
    )

    users = {}

    with app.app_context():

        owner = db.session.scalar(
            select(User).where(
                User.username == "existing_user"
            )
        )

        users["owner"] = owner.id

        for role_name in (
            "owner",
            "steward",
            "admin",
            "auditor"
        ):

            role = db.session.scalar(
                select(Role).where(
                    Role.name == role_name
                )
            )

            username = f"analytics_{role_name}"

            user = User(
                username=username,
                email=f"{username}@example.com",
                full_name=f"Test {role_name}",
                role=role,
                is_active=True
            )

            user.set_password(TEST_PASSWORD)

            db.session.add(user)
            db.session.flush()

            key = (
                "other_owner"
                if role_name == "owner"
                else role_name
            )

            users[key] = user.id

        source = DataSource(
            name="Analytics test source",
            relative_path="demo",
            description="Test analytics",
            owner_id=users["owner"],
            is_active=True
        )

        db.session.add(source)
        db.session.commit()

        source_id = source.id

    return {
        "root": root,
        "demo": demo,
        "mongo": mongo,
        "users": users,
        "source_id": source_id,
        "test_files": test_files
    }


@pytest.fixture
def scanned_source(app, analytics_env):
    """Источник после инвентаризации."""

    with app.app_context():

        inventory_source(
            analytics_env["source_id"],
            analytics_env["users"]["owner"]
        )

        # Фиксированные даты обеспечивают
        # воспроизводимость тестов Dark Data.

        files = get_analysis_files(
            analytics_env["source_id"]
        )

        for file in files:

            file.accessed_at = (
                REFERENCE_TIME
                - timedelta(days=10)
            )

        db.session.commit()

    return analytics_env["source_id"]


def login(client, username="existing_user"):
    """Авторизация тестового пользователя."""

    response = client.post(
        "/login",
        data={
            "username": username,
            "password": TEST_PASSWORD
        }
    )

    assert response.status_code == 302

    assert response.headers["Location"].endswith("/")


def get_file(source_id, name):
    """Получение файла из каталога SQLite."""

    return db.session.scalar(
        select(FileObject).where(
            FileObject.source_id == source_id,
            FileObject.name == name
        )
    )


def get_duplicate_group(source_id):
    """Получение тестовой группы дубликатов."""

    result = analyze_duplicates(source_id)

    assert len(result["duplicate_groups"]) == 1

    return result["duplicate_groups"][0]


def get_audit_count(action):
    """Количество записей указанного типа."""

    return db.session.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.action == action
        )
    )


def prepare_saved_analysis(
    source_id,
    user_id,
    mongo
):
    """Подготовка имитации сохранённого отчёта."""

    result = run_comprehensive_analysis(
        source_id=source_id,
        user_id=user_id,
        inactivity_days=90
    )

    snapshot = dict(
        mongo.analysis_runs.insert_one.call_args.args[0]
    )

    snapshot["recommendations_saved"] = True

    mongo.analysis_runs.find_one.return_value = snapshot

    mongo.analysis_runs.find.return_value \
        .sort.return_value.limit.return_value = [
            snapshot
        ]

    mongo.recommendations.find.return_value \
        .sort.return_value = [
            {
                "recommendation": recommendation
            }
            for recommendation in result["recommendations"]
        ]

    return result, snapshot


# ==========================================
# Отбор объектов для анализа
# ==========================================

def test_analysis_files(
    app,
    analytics_env,
    scanned_source
):
    """Анализируются только существующие файлы."""

    with app.app_context():

        files = get_analysis_files(scanned_source)

        assert len(files) == 7

        assert all(file.is_file for file in files)

        assert all(
            file.is_automatic for file in files
        )

        assert all(file.is_present for file in files)


def test_manual_objects_excluded(
    app,
    analytics_env,
    scanned_source
):
    """Ручные записи не включаются в анализ."""

    with app.app_context():

        item = FileObject(
            source_id=scanned_source,
            name="manual.txt",
            relative_path="manual.txt",
            object_type="file",
            extension=".txt",
            size_bytes=1000,
            origin="manual",
            is_present=False
        )

        db.session.add(item)
        db.session.commit()

        files = get_analysis_files(scanned_source)

        assert len(files) == 7

        assert all(
            file.name != "manual.txt"
            for file in files
        )


def test_missing_objects_excluded(
    app,
    analytics_env,
    scanned_source
):
    """Исчезнувшие файлы исключаются."""

    with app.app_context():

        item = get_file(
            scanned_source,
            "notes.txt"
        )

        item.is_present = False

        db.session.commit()

        files = get_analysis_files(scanned_source)

        assert len(files) == 6

        assert all(
            file.name != "notes.txt"
            for file in files
        )


def test_analysis_missing_source(app):
    """Обработка отсутствующего источника."""

    with app.app_context():

        with pytest.raises(AnalyticsError):

            get_analysis_files(999999)


def test_analysis_disabled_source(
    app,
    analytics_env,
    scanned_source
):
    """Анализ отключённого источника запрещён."""

    with app.app_context():

        source = db.session.get(
            DataSource,
            scanned_source
        )

        source.is_active = False

        db.session.commit()

        with pytest.raises(AnalyticsError):

            build_analysis_result(scanned_source)


# ==========================================
# Обнаружение дубликатов
# ==========================================

def test_duplicate_detection(
    app,
    analytics_env,
    scanned_source
):
    """Обнаружение файлов с одинаковым SHA-256."""

    with app.app_context():

        result = analyze_duplicates(scanned_source)

        groups = result["duplicate_groups"]

        assert len(groups) == 1

        group = groups[0]

        assert group["files_count"] == 2

        assert group["checksum"] == hashlib.sha256(
            b"Test document"
        ).hexdigest()

        assert {
            file["name"]
            for file in group["files"]
        } == {
            "document.txt",
            "copy.txt"
        }


def test_duplicate_statistics(
    app,
    analytics_env,
    scanned_source
):
    """Проверка расчёта избыточного объёма."""

    with app.app_context():

        result = analyze_duplicates(scanned_source)

        stats = result["statistics"]

        assert stats["total_files_count"] == 7

        assert stats["duplicate_groups_count"] == 1

        assert stats["duplicate_files_count"] == 2

        assert stats["redundant_files_count"] == 1

        assert stats["redundant_size_bytes"] == len(
            b"Test document"
        )

        assert stats["pending_groups_count"] == 1

        assert stats["confirmed_groups_count"] == 0


def test_preferred_duplicate(
    app,
    analytics_env,
    scanned_source
):
    """В группе сохраняется один экземпляр."""

    with app.app_context():

        document = get_file(
            scanned_source,
            "document.txt"
        )

        copy = get_file(
            scanned_source,
            "copy.txt"
        )

        document.accessed_at = REFERENCE_TIME

        copy.accessed_at = (
            REFERENCE_TIME
            - timedelta(days=100)
        )

        db.session.commit()

        group = get_duplicate_group(scanned_source)

        assert group["preferred_file_id"] == document.id

        assert sum(
            file["is_preferred"]
            for file in group["files"]
        ) == 1

        assert sum(
            file["is_redundant"]
            for file in group["files"]
        ) == 1


def test_duplicate_group_signature(
    app,
    analytics_env,
    scanned_source
):
    """Идентификатор группы воспроизводим."""

    with app.app_context():

        first = get_duplicate_group(scanned_source)

        second = get_duplicate_group(scanned_source)

        assert len(first["group_signature"]) == 64

        assert first["group_signature"] == (
            second["group_signature"]
        )


def test_different_sizes_not_duplicates(
    app,
    analytics_env,
    scanned_source
):
    """Одинаковая сумма при разных размерах."""

    with app.app_context():

        copy = get_file(
            scanned_source,
            "copy.txt"
        )

        copy.size_bytes += 1

        db.session.commit()

        result = analyze_duplicates(scanned_source)

        assert result["duplicate_groups"] == []


@pytest.mark.parametrize(
    "checksum",
    [
        None,
        "",
        "invalid_checksum",
        "z" * 64
    ]
)
def test_invalid_checksum(
    app,
    analytics_env,
    scanned_source,
    checksum
):
    """Некорректные суммы не образуют дубликаты."""

    with app.app_context():

        for name in (
            "copy.txt",
            "document.txt"
        ):

            file = get_file(
                scanned_source,
                name
            )

            file.checksum = checksum

        db.session.commit()

        result = analyze_duplicates(scanned_source)

        assert result["duplicate_groups"] == []

        assert result["statistics"][
            "files_without_checksum_count"
        ] == 2


def test_duplicate_group_changes(
    app,
    analytics_env,
    scanned_source
):
    """Изменение состава группы меняет подпись."""

    with app.app_context():

        original = get_duplicate_group(
            scanned_source
        )

        document = get_file(
            scanned_source,
            "document.txt"
        )

        extra = FileObject(
            source_id=scanned_source,
            name="extra.txt",
            relative_path="extra.txt",
            object_type="file",
            extension=".txt",
            size_bytes=document.size_bytes,
            checksum=document.checksum,
            origin="automatic",
            is_present=True
        )

        db.session.add(extra)
        db.session.commit()

        changed = get_duplicate_group(
            scanned_source
        )

        assert changed["files_count"] == 3

        assert changed["redundant_files_count"] == 2

        assert changed["group_signature"] != (
            original["group_signature"]
        )


# ==========================================
# Подтверждение дубликатов
# ==========================================

def test_confirm_duplicate_group(
    app,
    analytics_env,
    scanned_source
):
    """Дата-стюард подтверждает группу."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        confirmation = confirm_duplicate_group(
            source_id=scanned_source,
            group_signature=group["group_signature"],
            user_id=analytics_env["users"]["steward"],
            status="confirmed",
            comment="Проверено"
        )

        assert confirmation.is_confirmed

        assert confirmation.comment == "Проверено"

        assert confirmation.confirmed_by_id == (
            analytics_env["users"]["steward"]
        )

        result = analyze_duplicates(scanned_source)

        assert result["statistics"][
            "confirmed_groups_count"
        ] == 1

        assert result["statistics"][
            "confirmed_redundant_size_bytes"
        ] == len(b"Test document")


def test_reject_duplicate_group(
    app,
    analytics_env,
    scanned_source
):
    """Дата-стюард отклоняет группу."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        confirmation = confirm_duplicate_group(
            source_id=scanned_source,
            group_signature=group["group_signature"],
            user_id=analytics_env["users"]["steward"],
            status="rejected",
            comment="Не удалять"
        )

        assert confirmation.is_rejected

        result = analyze_duplicates(scanned_source)

        assert result["statistics"][
            "rejected_groups_count"
        ] == 1

        assert result["statistics"][
            "candidate_redundant_size_bytes"
        ] == 0


def test_change_duplicate_decision(
    app,
    analytics_env,
    scanned_source
):
    """Изменение ранее принятого решения."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        parameters = {
            "source_id": scanned_source,
            "group_signature": group["group_signature"],
            "user_id": analytics_env["users"]["steward"]
        }

        first = confirm_duplicate_group(
            **parameters,
            status="confirmed"
        )

        first_id = first.id

        second = confirm_duplicate_group(
            **parameters,
            status="rejected"
        )

        assert second.id == first_id

        assert second.is_rejected

        count = db.session.scalar(
            select(func.count(DuplicateConfirmation.id))
        )

        assert count == 1


def test_duplicate_confirmation_audit(
    app,
    analytics_env,
    scanned_source
):
    """Решение фиксируется в журнале."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        confirmation = confirm_duplicate_group(
            source_id=scanned_source,
            group_signature=group["group_signature"],
            user_id=analytics_env["users"]["steward"],
            status="confirmed"
        )

        audit = db.session.scalar(
            select(AuditLog).where(
                AuditLog.action == "duplicate_confirmation"
            )
        )

        assert audit is not None

        assert audit.entity_id == confirmation.id

        assert audit.user_id == (
            analytics_env["users"]["steward"]
        )

        assert audit.status == "success"

        details = json.loads(audit.details)

        assert details["after"]["status"] == "confirmed"


@pytest.mark.parametrize(
    "role_name",
    [
        "owner",
        "other_owner",
        "admin",
        "auditor"
    ]
)
def test_confirmation_forbidden_roles(
    app,
    analytics_env,
    scanned_source,
    role_name
):
    """Только дата-стюард подтверждает дубликаты."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        with pytest.raises(AnalyticsError):

            confirm_duplicate_group(
                source_id=scanned_source,
                group_signature=group["group_signature"],
                user_id=analytics_env["users"][role_name],
                status="confirmed"
            )


def test_invalid_duplicate_signature(
    app,
    analytics_env,
    scanned_source
):
    """Несуществующая группа не подтверждается."""

    with app.app_context():

        with pytest.raises(AnalyticsError):

            confirm_duplicate_group(
                source_id=scanned_source,
                group_signature="0" * 64,
                user_id=analytics_env["users"]["steward"],
                status="confirmed"
            )


def test_invalid_confirmation_status(
    app,
    analytics_env,
    scanned_source
):
    """Недопустимое решение отклоняется."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        with pytest.raises(AnalyticsError):

            confirm_duplicate_group(
                source_id=scanned_source,
                group_signature=group["group_signature"],
                user_id=analytics_env["users"]["steward"],
                status="invalid"
            )


# ==========================================
# Регистрация версий файлов
# ==========================================

def test_initial_file_versions(
    app,
    analytics_env,
    scanned_source
):
    """Первая инвентаризация регистрирует версии."""

    with app.app_context():

        versions = get_source_version_history(
            scanned_source
        )

        assert len(versions) == 7

        assert all(
            version["version_number"] == 1
            for version in versions
        )


def test_unchanged_file_versions(
    app,
    analytics_env,
    scanned_source
):
    """Повторное сканирование не создаёт лишние версии."""

    with app.app_context():

        result = inventory_source(
            scanned_source,
            analytics_env["users"]["owner"]
        )

        assert result["registered_versions"] == 0

        versions = get_source_version_history(
            scanned_source
        )

        assert len(versions) == 7


def test_changed_file_version(
    app,
    analytics_env,
    scanned_source
):
    """Изменение содержимого создаёт новую версию."""

    path = analytics_env["demo"] / "report.txt"

    path.write_bytes(b"Updated report content")

    with app.app_context():

        result = inventory_source(
            scanned_source,
            analytics_env["users"]["owner"]
        )

        assert result["changed_versions"] == 1

        file = get_file(
            scanned_source,
            "report.txt"
        )

        versions = get_file_versions(
            scanned_source,
            file.id
        )

        assert len(versions) == 2

        assert [
            version["version_number"]
            for version in versions
        ] == [1, 2]

        assert versions[0]["checksum"] == hashlib.sha256(
            b"FileEco Analytics"
        ).hexdigest()

        assert versions[1]["checksum"] == hashlib.sha256(
            b"Updated report content"
        ).hexdigest()


def test_same_size_content_change(
    app,
    analytics_env,
    scanned_source
):
    """Изменение SHA-256 при неизменном размере."""

    path = analytics_env["demo"] / "report.txt"

    original_size = path.stat().st_size

    path.write_bytes(b"X" * original_size)

    with app.app_context():

        result = inventory_source(
            scanned_source,
            analytics_env["users"]["owner"]
        )

        assert result["changed_versions"] == 1

        file = get_file(
            scanned_source,
            "report.txt"
        )

        versions = get_file_versions(
            scanned_source,
            file.id
        )

        assert len(versions) == 2

        assert versions[0]["size_bytes"] == (
            versions[1]["size_bytes"]
        )

        assert versions[0]["checksum"] != (
            versions[1]["checksum"]
        )


def test_new_file_initial_version(
    app,
    analytics_env,
    scanned_source
):
    """Новый файл получает начальную версию."""

    path = analytics_env["demo"] / "new.txt"

    path.write_bytes(b"New file content")

    with app.app_context():

        result = inventory_source(
            scanned_source,
            analytics_env["users"]["owner"]
        )

        assert result["initial_versions"] == 1

        assert result["changed_versions"] == 0

        file = get_file(
            scanned_source,
            "new.txt"
        )

        versions = get_file_versions(
            scanned_source,
            file.id
        )

        assert len(versions) == 1

        assert versions[0]["version_number"] == 1


def test_missing_file_preserves_history(
    app,
    analytics_env,
    scanned_source
):
    """Исчезновение файла не уничтожает историю."""

    path = analytics_env["demo"] / "notes.txt"

    path.unlink()

    with app.app_context():

        inventory_source(
            scanned_source,
            analytics_env["users"]["owner"]
        )

        file = get_file(
            scanned_source,
            "notes.txt"
        )

        assert file.is_present is False

        versions = get_file_versions(
            scanned_source,
            file.id
        )

        assert len(versions) == 1


def test_deleted_catalog_object_preserves_version(
    app,
    analytics_env,
    scanned_source
):
    """Удаление записи каталога сохраняет историю."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "report.txt"
        )

        db.session.delete(file)
        db.session.commit()

        version = db.session.scalar(
            select(FileVersion).where(
                FileVersion.source_id == scanned_source,
                FileVersion.name == "report.txt"
            )
        )

        assert version is not None

        assert version.file_object_id is None


# ==========================================
# Потенциальные версии по названиям
# ==========================================

@pytest.mark.parametrize(
    "filename, expected",
    [
        ("report_v1.txt", (1,)),
        ("report_v2.txt", (2,)),
        ("report_v10.txt", (10,)),
        ("report_ver3.txt", (3,)),
        ("report_version4.txt", (4,)),
        ("report_v2.5.txt", (2, 5)),
        ("report_v2.0.txt", (2,)),
        ("report_версия3.txt", (3,))
    ]
)
def test_parse_version_name(filename, expected):
    """Распознавание поддерживаемых форматов."""

    result = parse_version_name(filename)

    assert result is not None

    assert result["base_name"] == "report"

    assert result["version_number"] == expected


@pytest.mark.parametrize(
    "filename",
    [
        "report.txt",
        "notes.txt",
        "document2026.txt",
        "version.txt",
        "report_final.txt",
        ""
    ]
)
def test_non_version_filename(filename):
    """Обычные имена не считаются версиями."""

    assert parse_version_name(filename) is None


def test_potential_version_groups(
    app,
    analytics_env,
    scanned_source
):
    """Обнаружение потенциальных версионных копий."""

    with app.app_context():

        result = analyze_versions(scanned_source)

        assert result["statistics"][
            "version_groups_count"
        ] == 1

        group = result["version_groups"][0]

        assert group["base_name"] == "report"

        assert group["versions_count"] == 2

        assert group["latest_version_label"] == "2"

        assert group["older_files_count"] == 1

        assert group["older_size_bytes"] == len(
            b"First report version"
        )

        assert group["status"] == "potential"


def test_numeric_version_order(
    app,
    analytics_env,
    scanned_source
):
    """Версия 10 должна быть новее версии 2."""

    path = analytics_env["demo"] / "report_v10.txt"

    path.write_bytes(b"Version ten")

    with app.app_context():

        inventory_source(
            scanned_source,
            analytics_env["users"]["owner"]
        )

        result = analyze_versions(scanned_source)

        group = result["version_groups"][0]

        assert group["latest_version_label"] == "10"

        assert group["older_files_count"] == 2


# ==========================================
# Dark Data
# ==========================================

@pytest.mark.parametrize(
    "value, expected",
    [
        (1, 1),
        (90, 90),
        (3650, 3650),
        ("90", 90),
        (" 180 ", 180)
    ]
)
def test_valid_inactivity_period(value, expected):
    """Допустимые периоды неактивности."""

    assert validate_inactivity_days(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1,
        3651,
        None,
        True,
        False,
        1.5,
        "",
        "abc",
        "1.5"
    ]
)
def test_invalid_inactivity_period(value):
    """Недопустимые периоды неактивности."""

    with pytest.raises(AnalyticsError):

        validate_inactivity_days(value)


def test_inactivity_days_calculation():
    """Расчёт количества полных дней."""

    accessed_at = (
        REFERENCE_TIME
        - timedelta(days=120, hours=5)
    )

    assert calculate_inactivity_days(
        accessed_at,
        REFERENCE_TIME
    ) == 120


def test_dark_data_detection(
    app,
    analytics_env,
    scanned_source
):
    """Обнаружение неиспользуемого файла."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "old.txt"
        )

        file.accessed_at = (
            REFERENCE_TIME
            - timedelta(days=120)
        )

        db.session.commit()

        result = analyze_dark_data(
            source_id=scanned_source,
            inactivity_days=90,
            reference_time=REFERENCE_TIME
        )

        assert result["statistics"][
            "dark_files_count"
        ] == 1

        assert result["statistics"][
            "dark_size_bytes"
        ] == file.size_bytes

        assert result["dark_files"][0]["id"] == file.id

        assert result["dark_files"][0][
            "inactivity_days"
        ] == 120


@pytest.mark.parametrize(
    "days, expected_dark",
    [
        (89, False),
        (90, True),
        (91, True)
    ]
)
def test_dark_data_boundary(
    app,
    analytics_env,
    scanned_source,
    days,
    expected_dark
):
    """Проверка точной границы неактивности."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "old.txt"
        )

        file.accessed_at = (
            REFERENCE_TIME
            - timedelta(days=days)
        )

        db.session.commit()

        result = analyze_dark_data(
            source_id=scanned_source,
            inactivity_days=90,
            reference_time=REFERENCE_TIME
        )

        classified = next(
            item
            for item in result["classified_files"]
            if item["id"] == file.id
        )

        assert classified["is_dark_data"] is expected_dark


def test_unknown_access_date(
    app,
    analytics_env,
    scanned_source
):
    """Неизвестная дата не означает Dark Data."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "old.txt"
        )

        file.accessed_at = None

        db.session.commit()

        result = analyze_dark_data(
            source_id=scanned_source,
            reference_time=REFERENCE_TIME
        )

        assert result["statistics"][
            "unknown_files_count"
        ] == 1

        assert result["statistics"][
            "dark_files_count"
        ] == 0


def test_future_access_date(
    app,
    analytics_env,
    scanned_source
):
    """Дата из будущего считается некорректной."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "old.txt"
        )

        file.accessed_at = (
            REFERENCE_TIME
            + timedelta(days=1)
        )

        db.session.commit()

        result = analyze_dark_data(
            source_id=scanned_source,
            reference_time=REFERENCE_TIME
        )

        assert result["statistics"][
            "invalid_files_count"
        ] == 1

        assert result["statistics"][
            "dark_files_count"
        ] == 0


def test_inactivity_distribution(
    app,
    analytics_env,
    scanned_source
):
    """Проверка распределения по интервалам."""

    with app.app_context():

        files = get_analysis_files(scanned_source)

        periods = [
            0, 29, 30, 90, 180, 365, 500
        ]

        for file, days in zip(files, periods):

            file.accessed_at = (
                REFERENCE_TIME
                - timedelta(days=days)
            )

        db.session.commit()

        result = analyze_dark_data(
            source_id=scanned_source,
            reference_time=REFERENCE_TIME
        )

        distribution = result["distribution"]

        assert len(distribution) == 5

        assert [
            item["files_count"]
            for item in distribution
        ] == [2, 1, 1, 1, 2]

        assert sum(
            item["files_count"]
            for item in distribution
        ) == 7


# ==========================================
# Комплексные рекомендации
# ==========================================

def test_comprehensive_analysis(
    app,
    analytics_env,
    scanned_source
):
    """Объединение результатов трёх алгоритмов."""

    with app.app_context():

        result = build_analysis_result(
            source_id=scanned_source,
            inactivity_days=90
        )

        assert result["source_id"] == scanned_source

        assert result["has_inventory"] is True

        assert result["statistics"][
            "total_files_count"
        ] == 7

        assert result["duplicate_analysis"][
            "statistics"
        ]["duplicate_groups_count"] == 1

        assert result["version_analysis"][
            "statistics"
        ]["version_groups_count"] == 1

        assert len(result["analysis_id"]) == 32

        assert result["duration_seconds"] >= 0


def test_pending_duplicate_recommendation(
    app,
    analytics_env,
    scanned_source
):
    """Неподтверждённый дубликат требует проверки."""

    with app.app_context():

        result = build_analysis_result(
            scanned_source
        )

        duplicates = [
            item
            for item in result["recommendations"]
            if "duplicate" in item["reasons"]
        ]

        assert len(duplicates) == 1

        assert duplicates[0]["action"] == "review"

        assert duplicates[0][
            "potential_released_bytes"
        ] == 0


def test_confirmed_duplicate_recommendation(
    app,
    analytics_env,
    scanned_source
):
    """Подтверждённый дубликат становится кандидатом."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        confirm_duplicate_group(
            source_id=scanned_source,
            group_signature=group["group_signature"],
            user_id=analytics_env["users"]["steward"],
            status="confirmed"
        )

        result = build_analysis_result(
            scanned_source
        )

        assert result["statistics"][
            "delete_candidates_count"
        ] == 1

        assert result["statistics"][
            "delete_size_bytes"
        ] == len(b"Test document")


def test_older_version_recommendation(
    app,
    analytics_env,
    scanned_source
):
    """Старая потенциальная версия архивируется."""

    with app.app_context():

        result = build_analysis_result(
            scanned_source
        )

        recommendation = next(
            item
            for item in result["recommendations"]
            if item["name"] == "report_v1.txt"
        )

        assert recommendation["action"] == "archive"

        assert "older_version" in (
            recommendation["reasons"]
        )


def test_latest_version_protection(
    app,
    analytics_env,
    scanned_source
):
    """Последняя версия защищена от рекомендаций."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "report_v2.txt"
        )

        file.accessed_at = (
            datetime.now(timezone.utc)
            - timedelta(days=200)
        )

        db.session.commit()

        result = build_analysis_result(
            scanned_source
        )

        recommendation = next(
            item
            for item in result["recommendations"]
            if item["id"] == file.id
        )

        assert recommendation["is_protected"] is True

        assert recommendation["action"] == "keep"

        assert recommendation[
            "potential_released_bytes"
        ] == 0


def test_no_double_counting(
    app,
    analytics_env,
    scanned_source
):
    """Файл с несколькими причинами учитывается один раз."""

    with app.app_context():

        file = get_file(
            scanned_source,
            "report_v1.txt"
        )

        file.accessed_at = (
            datetime.now(timezone.utc)
            - timedelta(days=200)
        )

        db.session.commit()

        result = build_analysis_result(
            scanned_source
        )

        recommendations = result["recommendations"]

        ids = [
            item["id"]
            for item in recommendations
        ]

        assert len(ids) == len(set(ids))

        recommendation = next(
            item
            for item in recommendations
            if item["id"] == file.id
        )

        assert "older_version" in (
            recommendation["reasons"]
        )

        assert "dark_data" in (
            recommendation["reasons"]
        )

        assert recommendation[
            "potential_released_bytes"
        ] == file.size_bytes

        assert result["statistics"][
            "overlapping_files_count"
        ] >= 1


def test_projected_size(
    app,
    analytics_env,
    scanned_source
):
    """Проверка формулы прогнозируемого объёма."""

    with app.app_context():

        result = build_analysis_result(
            scanned_source
        )

        stats = result["statistics"]

        assert stats["potential_released_bytes"] == (
            stats["delete_size_bytes"]
            + stats["archive_size_bytes"]
        )

        assert stats["projected_size_bytes"] == (
            stats["total_size_bytes"]
            - stats["potential_released_bytes"]
        )

        assert 0 <= (
            stats["potential_reduction_percent"]
        ) <= 100


def test_analysis_does_not_modify_files(
    app,
    analytics_env,
    scanned_source
):
    """Анализ не удаляет и не изменяет файлы."""

    before = {
        str(path.relative_to(analytics_env["demo"])):
            path.read_bytes()
        for path in analytics_env["demo"].rglob("*")
        if path.is_file()
    }

    with app.app_context():

        run_comprehensive_analysis(
            source_id=scanned_source,
            user_id=analytics_env["users"]["owner"]
        )

    after = {
        str(path.relative_to(analytics_env["demo"])):
            path.read_bytes()
        for path in analytics_env["demo"].rglob("*")
        if path.is_file()
    }

    assert before == after


def test_empty_analysis(
    app,
    analytics_env,
    scanned_source
):
    """Пустой набор файлов не вызывает деления на ноль."""

    with app.app_context():

        for file in get_analysis_files(scanned_source):

            file.is_present = False

        db.session.commit()

        result = build_analysis_result(
            scanned_source
        )

        stats = result["statistics"]

        assert stats["total_files_count"] == 0

        assert stats["total_size_bytes"] == 0

        assert stats["potential_released_bytes"] == 0

        assert stats["potential_reduction_percent"] == 0

        assert result["recommendations"] == []


# ==========================================
# MongoDB и журналирование
# ==========================================

def test_analysis_mongo_snapshot(
    app,
    analytics_env,
    scanned_source
):
    """Сохранение аналитического снимка."""

    with app.app_context():

        result = run_comprehensive_analysis(
            source_id=scanned_source,
            user_id=analytics_env["users"]["owner"]
        )

        assert result["snapshot_saved"] is True

        mongo = analytics_env["mongo"]

        mongo.analysis_runs.insert_one.assert_called_once()

        snapshot = (
            mongo.analysis_runs.insert_one.call_args.args[0]
        )

        assert snapshot["_id"] == result["analysis_id"]

        assert snapshot["source_id"] == scanned_source

        assert snapshot["statistics"] == (
            result["statistics"]
        )

        mongo.recommendations.insert_many.assert_called_once()

        mongo.analysis_runs.update_one.assert_called_once_with(
            {"_id": result["analysis_id"]},
            {
                "$set": {
                    "recommendations_saved": True
                }
            }
        )


def test_analysis_audit_log(
    app,
    analytics_env,
    scanned_source
):
    """Запуск анализа фиксируется в SQLite."""

    with app.app_context():

        result = run_comprehensive_analysis(
            source_id=scanned_source,
            user_id=analytics_env["users"]["owner"]
        )

        audit = db.session.scalar(
            select(AuditLog).where(
                AuditLog.action == "comprehensive_analysis"
            )
        )

        assert audit is not None

        assert audit.entity_id == scanned_source

        assert audit.user_id == (
            analytics_env["users"]["owner"]
        )

        assert audit.status == "success"

        details = json.loads(audit.details)

        assert details["analysis_id"] == (
            result["analysis_id"]
        )


def test_analysis_mongo_unavailable(
    app,
    analytics_env,
    scanned_source
):
    """Ошибка MongoDB не уничтожает результаты расчёта."""

    analytics_env["mongo"].analysis_runs \
        .insert_one.side_effect = (
            ServerSelectionTimeoutError(
                "Simulated MongoDB failure"
            )
        )

    with app.app_context():

        result = run_comprehensive_analysis(
            source_id=scanned_source,
            user_id=analytics_env["users"]["owner"]
        )

        assert result["snapshot_saved"] is False

        assert result["statistics"][
            "total_files_count"
        ] == 7

        assert get_audit_count(
            "comprehensive_analysis"
        ) == 1


def test_partial_mongo_snapshot(
    app,
    analytics_env,
    scanned_source
):
    """Неполный снимок не отмечается как завершённый."""

    mongo = analytics_env["mongo"]

    mongo.recommendations.insert_many.side_effect = (
        ServerSelectionTimeoutError(
            "Simulated recommendations failure"
        )
    )

    with app.app_context():

        result = run_comprehensive_analysis(
            source_id=scanned_source,
            user_id=analytics_env["users"]["owner"]
        )

        assert result["snapshot_saved"] is False

        snapshot = (
            mongo.analysis_runs.insert_one.call_args.args[0]
        )

        assert snapshot["recommendations_saved"] is False

        mongo.analysis_runs.update_one.assert_not_called()


def test_analysis_history(
    app,
    analytics_env,
    scanned_source
):
    """Получение списка сохранённых анализов."""

    with app.app_context():

        result, snapshot = prepare_saved_analysis(
            scanned_source,
            analytics_env["users"]["owner"],
            analytics_env["mongo"]
        )

        history = get_analysis_history(
            source_id=scanned_source,
            user_id=analytics_env["users"]["owner"]
        )

        assert len(history) == 1

        assert history[0]["_id"] == result["analysis_id"]


def test_saved_analysis(
    app,
    analytics_env,
    scanned_source
):
    """Получение сохранённого отчёта."""

    with app.app_context():

        result, snapshot = prepare_saved_analysis(
            scanned_source,
            analytics_env["users"]["owner"],
            analytics_env["mongo"]
        )

        saved = get_saved_analysis(
            source_id=scanned_source,
            analysis_id=result["analysis_id"],
            user_id=analytics_env["users"]["owner"]
        )

        assert saved["_id"] == result["analysis_id"]

        assert saved["statistics"] == result["statistics"]

        assert saved["recommendations"] == (
            result["recommendations"]
        )


def test_history_mongo_unavailable(
    app,
    analytics_env,
    scanned_source
):
    """Обработка ошибки получения истории."""

    analytics_env["mongo"].analysis_runs \
        .find.side_effect = (
            ServerSelectionTimeoutError(
                "Simulated MongoDB failure"
            )
        )

    with app.app_context():

        with pytest.raises(AnalyticsError):

            get_analysis_history(
                source_id=scanned_source,
                user_id=analytics_env["users"]["owner"]
            )


# ==========================================
# Права доступа на уровне сервисов
# ==========================================

@pytest.mark.parametrize(
    "role_name",
    ["owner", "steward", "admin"]
)
def test_allowed_analysis_roles(
    app,
    analytics_env,
    scanned_source,
    role_name
):
    """Разрешённые роли запускают анализ."""

    with app.app_context():

        result = run_comprehensive_analysis(
            source_id=scanned_source,
            user_id=analytics_env["users"][role_name]
        )

        assert result["snapshot_saved"] is True


@pytest.mark.parametrize(
    "role_name",
    ["other_owner", "auditor"]
)
def test_forbidden_analysis_roles(
    app,
    analytics_env,
    scanned_source,
    role_name
):
    """Запрещённые роли не запускают анализ."""

    with app.app_context():

        with pytest.raises(AnalyticsError):

            run_comprehensive_analysis(
                source_id=scanned_source,
                user_id=analytics_env["users"][role_name]
            )

        assert get_audit_count(
            "comprehensive_analysis"
        ) == 0


def test_analysis_before_inventory(
    app,
    analytics_env
):
    """Анализ требует предварительной инвентаризации."""

    with app.app_context():

        with pytest.raises(AnalyticsError):

            run_comprehensive_analysis(
                source_id=analytics_env["source_id"],
                user_id=analytics_env["users"]["owner"]
            )


# ==========================================
# Веб-интерфейс
# ==========================================

def test_analytics_requires_login(client):
    """Анонимный пользователь не имеет доступа."""

    response = client.get("/analytics/")

    assert response.status_code == 302

    assert "/login" in response.headers["Location"]


def test_analytics_index(
    client,
    analytics_env,
    scanned_source
):
    """Страница выбора источников."""

    login(client)

    response = client.get("/analytics/")

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Аналитика файловой системы" in html

    assert "Analytics test source" in html


def test_analytics_source_page(
    client,
    analytics_env,
    scanned_source
):
    """Отображение комплексной аналитики."""

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Сводные показатели" in html

    assert "Полные дубликаты" in html

    assert "Тёмные данные" in html

    assert "Итоговые рекомендации" in html

    assert "document.txt" in html

    assert "report_v1.txt" in html


def test_analytics_versions_page(
    client,
    analytics_env,
    scanned_source
):
    """Отображение зарегистрированных версий."""

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}/versions"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "История версий файлов" in html

    assert "report.txt" in html

    assert "report_v1.txt" in html

    assert "report_v2.txt" in html


def test_analytics_empty_history(
    client,
    analytics_env,
    scanned_source
):
    """Отображение пустой истории."""

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}/history"
    )

    assert response.status_code == 200

    assert "История анализов пока отсутствует" in (
        response.get_data(as_text=True)
    )


def test_analytics_saved_page(
    app,
    client,
    analytics_env,
    scanned_source
):
    """Отображение сохранённого отчёта."""

    with app.app_context():

        result, snapshot = prepare_saved_analysis(
            scanned_source,
            analytics_env["users"]["owner"],
            analytics_env["mongo"]
        )

        analysis_id = result["analysis_id"]

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}/history/{analysis_id}"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Сохранённый анализ" in html

    assert "Сохранённые рекомендации" in html


def test_run_analysis_route(
    client,
    analytics_env,
    scanned_source
):
    """Запуск анализа через POST."""

    login(client)

    response = client.post(
        f"/analytics/{scanned_source}/run",
        data={
            "inactivity_days": 90
        }
    )

    assert response.status_code == 302

    assert "/history/" in response.headers["Location"]


def test_invalid_analysis_form(
    client,
    analytics_env,
    scanned_source
):
    """Отклонение некорректного периода."""

    login(client)

    response = client.post(
        f"/analytics/{scanned_source}/run",
        data={
            "inactivity_days": 0
        }
    )

    assert response.status_code == 400

    analytics_env["mongo"].analysis_runs \
        .insert_one.assert_not_called()


def test_invalid_preview_period(
    client,
    analytics_env,
    scanned_source
):
    """Некорректный GET-параметр не вызывает сбой."""

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}",
        query_string={
            "inactivity_days": "invalid"
        }
    )

    assert response.status_code == 200


def test_analytics_preview_not_saved(
    app,
    client,
    analytics_env,
    scanned_source
):
    """Предварительная оценка не сохраняется."""

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}"
    )

    assert response.status_code == 200

    analytics_env["mongo"].analysis_runs \
        .insert_one.assert_not_called()

    with app.app_context():

        assert get_audit_count(
            "comprehensive_analysis"
        ) == 0


def test_analytics_mongo_failure_page(
    client,
    analytics_env,
    scanned_source
):
    """При сбое MongoDB результат остаётся доступен."""

    analytics_env["mongo"].analysis_runs \
        .insert_one.side_effect = (
            ServerSelectionTimeoutError(
                "Simulated MongoDB failure"
            )
        )

    login(client)

    response = client.post(
        f"/analytics/{scanned_source}/run",
        data={
            "inactivity_days": 90
        }
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Сводные показатели" in html

    assert "не удалось" in html


# ==========================================
# Права доступа к маршрутам
# ==========================================

@pytest.mark.parametrize(
    "username, expected_status",
    [
        ("existing_user", 200),
        ("analytics_owner", 403),
        ("analytics_steward", 200),
        ("analytics_admin", 200),
        ("analytics_auditor", 200)
    ]
)
def test_analytics_view_permissions(
    client,
    analytics_env,
    scanned_source,
    username,
    expected_status
):
    """Права просмотра аналитики."""

    login(client, username)

    response = client.get(
        f"/analytics/{scanned_source}"
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "username, expected_status",
    [
        ("existing_user", 302),
        ("analytics_owner", 403),
        ("analytics_steward", 302),
        ("analytics_admin", 302),
        ("analytics_auditor", 403)
    ]
)
def test_analysis_run_permissions(
    client,
    analytics_env,
    scanned_source,
    username,
    expected_status
):
    """Права запуска комплексного анализа."""

    login(client, username)

    response = client.post(
        f"/analytics/{scanned_source}/run",
        data={
            "inactivity_days": 90
        }
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "username, expected_status",
    [
        ("existing_user", 403),
        ("analytics_owner", 403),
        ("analytics_steward", 302),
        ("analytics_admin", 403),
        ("analytics_auditor", 403)
    ]
)
def test_confirmation_route_permissions(
    app,
    client,
    analytics_env,
    scanned_source,
    username,
    expected_status
):
    """Права принятия решения по дубликатам."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        signature = group["group_signature"]

    login(client, username)

    response = client.post(
        f"/analytics/{scanned_source}/duplicates/confirm",
        data={
            "group_signature": signature,
            "status": "confirmed",
            "comment": "Test confirmation",
            "confirm": "y"
        }
    )

    assert response.status_code == expected_status

    with app.app_context():

        count = db.session.scalar(
            select(func.count(DuplicateConfirmation.id))
        )

        assert count == (
            1 if username == "analytics_steward" else 0
        )


def test_confirmation_checkbox_required(
    app,
    client,
    analytics_env,
    scanned_source
):
    """Решение требует явного подтверждения."""

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        signature = group["group_signature"]

    login(client, "analytics_steward")

    response = client.post(
        f"/analytics/{scanned_source}/duplicates/confirm",
        data={
            "group_signature": signature,
            "status": "confirmed"
        }
    )

    assert response.status_code == 302

    with app.app_context():

        count = db.session.scalar(
            select(func.count(DuplicateConfirmation.id))
        )

        assert count == 0


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "/versions",
        "/history",
        "/history/" + "a" * 32
    ]
)
def test_other_owner_access_denied(
    client,
    analytics_env,
    scanned_source,
    suffix
):
    """Владелец не получает чужие отчёты."""

    login(client, "analytics_owner")

    response = client.get(
        f"/analytics/{scanned_source}{suffix}"
    )

    assert response.status_code == 403


def test_auditor_read_only(
    client,
    analytics_env,
    scanned_source
):
    """Аудитор не видит формы изменения данных."""

    login(client, "analytics_auditor")

    response = client.get(
        f"/analytics/{scanned_source}"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Запустить анализ" not in html

    assert "Сохранить решение" not in html


# ==========================================
# Безопасность и обработка ошибок
# ==========================================

@pytest.mark.parametrize(
    "suffix",
    [
        "/run",
        "/duplicates/confirm"
    ]
)
def test_analytics_post_only(
    client,
    analytics_env,
    scanned_source,
    suffix
):
    """Операции изменения требуют POST."""

    login(client, "analytics_steward")

    response = client.get(
        f"/analytics/{scanned_source}{suffix}"
    )

    assert response.status_code == 405


@pytest.mark.parametrize(
    "suffix",
    [
        "/run",
        "/duplicates/confirm"
    ]
)
def test_analytics_csrf_protection(
    app,
    client,
    analytics_env,
    scanned_source,
    suffix
):
    """Запросы без CSRF-токена отклоняются."""

    login(client, "analytics_steward")

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        f"/analytics/{scanned_source}{suffix}",
        data={
            "inactivity_days": 90
        }
    )

    assert response.status_code == 400

    analytics_env["mongo"].analysis_runs \
        .insert_one.assert_not_called()


def test_confirmation_comment_xss(
    app,
    client,
    analytics_env,
    scanned_source
):
    """Комментарий отображается без исполнения HTML."""

    payload = "<script>alert('xss')</script>"

    with app.app_context():

        group = get_duplicate_group(
            scanned_source
        )

        confirm_duplicate_group(
            source_id=scanned_source,
            group_signature=group["group_signature"],
            user_id=analytics_env["users"]["steward"],
            status="confirmed",
            comment=payload
        )

    login(client, "analytics_steward")

    response = client.get(
        f"/analytics/{scanned_source}"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert payload not in html

    assert "&lt;script&gt;" in html


def test_missing_analytics_source(
    client,
    analytics_env
):
    """Несуществующий источник возвращает 404."""

    login(client)

    response = client.get("/analytics/999999")

    assert response.status_code == 404


def test_invalid_analysis_id(
    client,
    analytics_env,
    scanned_source
):
    """Некорректный идентификатор отчёта."""

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}/history/invalid"
    )

    assert response.status_code == 404


def test_missing_saved_analysis(
    client,
    analytics_env,
    scanned_source
):
    """Несуществующий сохранённый анализ."""

    login(client)

    analysis_id = "a" * 32

    response = client.get(
        f"/analytics/{scanned_source}/history/{analysis_id}"
    )

    assert response.status_code == 404


def test_history_failure_page(
    client,
    analytics_env,
    scanned_source
):
    """Недоступность истории обрабатывается интерфейсом."""

    analytics_env["mongo"].analysis_runs \
        .find.side_effect = (
            ServerSelectionTimeoutError(
                "Simulated MongoDB failure"
            )
        )

    login(client)

    response = client.get(
        f"/analytics/{scanned_source}/history"
    )

    assert response.status_code == 200

    assert "История анализов недоступна" in (
        response.get_data(as_text=True)
    )

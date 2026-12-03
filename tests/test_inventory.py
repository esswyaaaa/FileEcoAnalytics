
import hashlib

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
    AuditLog
)

from app.services import inventory as inventory_service
from app.routes import inventory as inventory_routes

from app.services.inventory import (
    InventoryError,
    resolve_source_path,
    inventory_source
)


TEST_PASSWORD = "TestPassword2026!"


# ==========================================
# Подготовка тестовой среды
# ==========================================

@pytest.fixture
def inventory_env(app, tmp_path, monkeypatch):
    """Изолированная среда инвентаризации."""

    root = tmp_path / "data_sources"
    root.mkdir()

    demo = root / "demo"
    demo.mkdir()

    documents = demo / "documents"
    documents.mkdir()

    archive = demo / "archive"
    archive.mkdir()

    (demo / "report.txt").write_bytes(
        b"FileEco Analytics"
    )

    (demo / "notes.txt").write_bytes(
        b"File system research"
    )

    (documents / "document.txt").write_bytes(
        b"Test document"
    )

    (documents / "copy.txt").write_bytes(
        b"Test document"
    )

    (archive / "old.txt").write_bytes(
        b"Archived data"
    )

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

    # Имитация MongoDB без обращения
    # к рабочей базе данных.
    mongo = MagicMock()

    collection = mongo.inventory_snapshots

    collection.find.return_value.sort.return_value \
        .limit.return_value = []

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

            username = (
                f"inventory_{role_name}"
            )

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

        db.session.commit()

    return {
        "root": root,
        "demo": demo,
        "mongo": mongo,
        "users": users
    }


@pytest.fixture
def source_id(app, inventory_env):
    """Создание тестового источника."""

    with app.app_context():

        source = DataSource(
            name="Test source",
            relative_path="demo",
            description="Inventory test source",
            owner_id=inventory_env["users"]["owner"],
            is_active=True
        )

        db.session.add(source)
        db.session.commit()

        return source.id


@pytest.fixture
def scanned_source(app, inventory_env, source_id):
    """Источник после первой инвентаризации."""

    with app.app_context():

        inventory_source(
            source_id,
            inventory_env["users"]["owner"]
        )

    return source_id


def login(client, username="existing_user"):
    """Вход тестового пользователя."""

    response = client.post(
        "/login",
        data={
            "username": username,
            "password": TEST_PASSWORD
        }
    )

    assert response.status_code == 302

    assert response.headers["Location"].endswith("/")


# ==========================================
# Подключение источников
# ==========================================

def test_inventory_requires_login(client):
    """Анонимный пользователь не имеет доступа."""

    response = client.get("/inventory/")

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_add_source(app, client, inventory_env):
    """Подключение корректного каталога."""

    login(client)

    response = client.post(
        "/inventory/add",
        data={
            "name": "Demo source",
            "relative_path": "demo",
            "description": "Test description"
        }
    )

    assert response.status_code == 302

    with app.app_context():

        source = db.session.scalar(
            select(DataSource).where(
                DataSource.relative_path == "demo"
            )
        )

        assert source is not None

        assert source.owner_id == (
            inventory_env["users"]["owner"]
        )

        audit = db.session.scalar(
            select(AuditLog).where(
                AuditLog.action == "source_create"
            )
        )

        assert audit is not None
        assert audit.entity_id == source.id
        assert audit.user_id == source.owner_id


@pytest.mark.parametrize(
    "invalid_path",
    [
        "..",
        "../outside",
        "demo/../../outside",
        "nonexistent",
        "demo/report.txt",
        "C:/Windows",
        "."
    ]
)
def test_invalid_source_path(
    app,
    inventory_env,
    invalid_path
):
    """Запрет недопустимых путей."""

    with app.app_context():

        with pytest.raises(InventoryError):

            resolve_source_path(invalid_path)


def test_duplicate_source(
    app,
    client,
    inventory_env,
    source_id
):
    """Запрет повторного подключения каталога."""

    login(client)

    response = client.post(
        "/inventory/add",
        data={
            "name": "Duplicate source",
            "relative_path": "demo"
        }
    )

    assert response.status_code == 200

    with app.app_context():

        count = db.session.scalar(
            select(func.count(DataSource.id))
        )

        assert count == 1


def test_overlapping_source(
    app,
    client,
    inventory_env,
    source_id
):
    """Запрет пересекающихся источников."""

    login(client)

    response = client.post(
        "/inventory/add",
        data={
            "name": "Nested source",
            "relative_path": "demo/documents"
        }
    )

    assert response.status_code == 200

    with app.app_context():

        count = db.session.scalar(
            select(func.count(DataSource.id))
        )

        assert count == 1


# ==========================================
# Сканирование файловой системы
# ==========================================

def test_first_scan(app, inventory_env, source_id):
    """Первое сканирование источника."""

    with app.app_context():

        result = inventory_source(
            source_id,
            inventory_env["users"]["owner"]
        )

        assert result["objects_count"] == 7
        assert result["files_count"] == 5
        assert result["directories_count"] == 2

        assert result["new_objects"] == 7
        assert result["updated_objects"] == 0
        assert result["missing_objects"] == 0

        assert result["duration_seconds"] >= 0
        assert result["snapshot_saved"] is True

        objects = db.session.scalars(
            select(FileObject).where(
                FileObject.source_id == source_id
            )
        ).all()

        assert len(objects) == 7

        expected_size = sum(
            path.stat().st_size
            for path in inventory_env["demo"].rglob("*")
            if path.is_file()
        )

        assert result["total_size_bytes"] == expected_size

        source = db.session.get(
            DataSource,
            source_id
        )

        assert source.last_scan_at is not None


def test_file_metadata(
    app,
    inventory_env,
    scanned_source
):
    """Проверка метаданных и контрольной суммы."""

    with app.app_context():

        item = db.session.scalar(
            select(FileObject).where(
                FileObject.source_id == scanned_source,
                FileObject.relative_path == "report.txt"
            )
        )

        expected_checksum = hashlib.sha256(
            b"FileEco Analytics"
        ).hexdigest()

        assert item is not None
        assert item.name == "report.txt"
        assert item.object_type == "file"
        assert item.extension == ".txt"

        assert item.size_bytes == len(
            b"FileEco Analytics"
        )

        assert item.checksum == expected_checksum
        assert len(item.checksum) == 64

        assert item.created_at is not None
        assert item.modified_at is not None
        assert item.accessed_at is not None
        assert item.scanned_at is not None
        assert item.is_present is True


def test_directory_metadata(
    app,
    inventory_env,
    scanned_source
):
    """Проверка метаданных каталога."""

    with app.app_context():

        item = db.session.scalar(
            select(FileObject).where(
                FileObject.source_id == scanned_source,
                FileObject.relative_path == "documents"
            )
        )

        assert item.object_type == "directory"
        assert item.extension is None
        assert item.checksum is None

        assert item.size_bytes == (
            len(b"Test document") * 2
        )


def test_identical_checksums(
    app,
    inventory_env,
    scanned_source
):
    """Одинаковое содержимое даёт одинаковый SHA-256."""

    with app.app_context():

        objects = db.session.scalars(
            select(FileObject).where(
                FileObject.source_id == scanned_source,
                FileObject.name.in_(
                    ["document.txt", "copy.txt"]
                )
            )
        ).all()

        assert len(objects) == 2

        assert objects[0].checksum is not None

        assert (
            objects[0].checksum
            == objects[1].checksum
        )


def test_repeat_scan(
    app,
    inventory_env,
    scanned_source
):
    """Повторное сканирование без дублирования."""

    with app.app_context():

        result = inventory_source(
            scanned_source,
            inventory_env["users"]["owner"]
        )

        assert result["objects_count"] == 7
        assert result["new_objects"] == 0
        assert result["missing_objects"] == 0

        count = db.session.scalar(
            select(func.count(FileObject.id))
            .where(
                FileObject.source_id == scanned_source
            )
        )

        assert count == 7


def test_modified_file(
    app,
    inventory_env,
    scanned_source
):
    """Обнаружение изменённого файла."""

    path = inventory_env["demo"] / "report.txt"

    path.write_bytes(
        b"Updated file content"
    )

    with app.app_context():

        result = inventory_source(
            scanned_source,
            inventory_env["users"]["owner"]
        )

        assert result["updated_objects"] >= 1

        item = db.session.scalar(
            select(FileObject).where(
                FileObject.source_id == scanned_source,
                FileObject.name == "report.txt"
            )
        )

        assert item.checksum == hashlib.sha256(
            b"Updated file content"
        ).hexdigest()

        assert item.size_bytes == len(
            b"Updated file content"
        )


def test_new_file(
    app,
    inventory_env,
    scanned_source
):
    """Обнаружение нового файла."""

    path = inventory_env["demo"] / "new.txt"

    path.write_bytes(b"New file")

    with app.app_context():

        result = inventory_source(
            scanned_source,
            inventory_env["users"]["owner"]
        )

        assert result["new_objects"] == 1
        assert result["objects_count"] == 8
        assert result["files_count"] == 6


def test_missing_file(
    app,
    inventory_env,
    scanned_source
):
    """Обнаружение исчезнувшего файла."""

    path = inventory_env["demo"] / "notes.txt"

    path.unlink()

    with app.app_context():

        result = inventory_source(
            scanned_source,
            inventory_env["users"]["owner"]
        )

        assert result["missing_objects"] == 1
        assert result["objects_count"] == 6

        item = db.session.scalar(
            select(FileObject).where(
                FileObject.source_id == scanned_source,
                FileObject.name == "notes.txt"
            )
        )

        assert item is not None
        assert item.is_present is False


def test_disabled_source(
    app,
    inventory_env,
    source_id
):
    """Запрет сканирования отключённого источника."""

    with app.app_context():

        source = db.session.get(
            DataSource,
            source_id
        )

        source.is_active = False
        db.session.commit()

        with pytest.raises(InventoryError):

            inventory_source(
                source_id,
                inventory_env["users"]["owner"]
            )


# ==========================================
# Журналирование и MongoDB
# ==========================================

def test_scan_audit_log(
    app,
    inventory_env,
    scanned_source
):
    """Фиксация сканирования в журнале."""

    with app.app_context():

        audit = db.session.scalar(
            select(AuditLog).where(
                AuditLog.action == "inventory_scan",
                AuditLog.entity_id == scanned_source
            )
        )

        assert audit is not None

        assert audit.user_id == (
            inventory_env["users"]["owner"]
        )

        assert audit.entity_type == "data_source"
        assert audit.status == "success"
        assert audit.created_at is not None
        assert audit.details is not None


def test_mongo_snapshot(
    inventory_env,
    scanned_source
):
    """Формирование снимка инвентаризации."""

    collection = (
        inventory_env["mongo"]
        .inventory_snapshots
    )

    collection.insert_one.assert_called_once()

    snapshot = (
        collection.insert_one.call_args.args[0]
    )

    assert snapshot["source_id"] == scanned_source
    assert snapshot["objects_count"] == 7
    assert snapshot["files_count"] == 5
    assert snapshot["directories_count"] == 2
    assert snapshot["new_objects"] == 7


def test_mongo_unavailable(
    app,
    inventory_env,
    source_id
):
    """Сохранение SQLite при недоступности MongoDB."""

    collection = (
        inventory_env["mongo"]
        .inventory_snapshots
    )

    collection.insert_one.side_effect = (
        ServerSelectionTimeoutError(
            "Simulated MongoDB failure"
        )
    )

    with app.app_context():

        result = inventory_source(
            source_id,
            inventory_env["users"]["owner"]
        )

        assert result["snapshot_saved"] is False
        assert result["objects_count"] == 7

        count = db.session.scalar(
            select(func.count(FileObject.id))
            .where(
                FileObject.source_id == source_id
            )
        )

        assert count == 7


# ==========================================
# Поиск, фильтрация и сортировка
# ==========================================

def test_search(
    client,
    inventory_env,
    scanned_source
):
    """Поиск объектов по названию."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={"search": "report"}
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "report.txt" in html
    assert "notes.txt" not in html


def test_type_filter(
    client,
    inventory_env,
    scanned_source
):
    """Фильтрация по типу объекта."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={"type": "directory"}
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "documents" in html
    assert "archive" in html
    assert "report.txt" not in html


def test_extension_filter(
    client,
    inventory_env,
    scanned_source
):
    """Фильтрация по расширению."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={"extension": "txt"}
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "report.txt" in html
    assert "notes.txt" in html
    assert "Найдено записей: 5" in html


def test_size_filter(
    client,
    inventory_env,
    scanned_source
):
    """Фильтрация по размеру."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={
            "type": "file",
            "min_size": 16
        }
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "report.txt" in html
    assert "notes.txt" in html
    assert "copy.txt" not in html


def test_access_date_filter(
    client,
    inventory_env,
    scanned_source
):
    """Фильтрация по дате последнего обращения."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={
            "accessed_before": "2000-01-01"
        }
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Объекты не найдены" in html


def test_sorting(
    client,
    inventory_env,
    scanned_source
):
    """Сортировка файлов по названию."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={
            "type": "file",
            "sort": "name",
            "order": "desc"
        }
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert html.index("report.txt") < (
        html.index("notes.txt")
    )


def test_empty_search(
    client,
    inventory_env,
    scanned_source
):
    """Корректное отображение пустого результата."""

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={
            "search": "nonexistent_file_12345"
        }
    )

    assert response.status_code == 200

    assert "Объекты не найдены" in (
        response.get_data(as_text=True)
    )


# ==========================================
# Разграничение прав доступа
# ==========================================

@pytest.mark.parametrize(
    "username, expected_status",
    [
        ("existing_user", 200),
        ("inventory_owner", 403),
        ("inventory_steward", 200),
        ("inventory_admin", 200),
        ("inventory_auditor", 200)
    ]
)
def test_source_view_permissions(
    client,
    inventory_env,
    source_id,
    username,
    expected_status
):
    """Права просмотра источника."""

    login(client, username)

    response = client.get(
        f"/inventory/{source_id}"
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "username, expected_status",
    [
        ("existing_user", 302),
        ("inventory_owner", 403),
        ("inventory_steward", 302),
        ("inventory_admin", 302),
        ("inventory_auditor", 403)
    ]
)
def test_scan_permissions(
    client,
    inventory_env,
    source_id,
    username,
    expected_status
):
    """Права запуска сканирования."""

    login(client, username)

    response = client.post(
        f"/inventory/{source_id}/scan"
    )

    assert response.status_code == expected_status


def test_auditor_cannot_add_source(
    client,
    inventory_env
):
    """Аудитор не может подключать источники."""

    login(client, "inventory_auditor")

    response = client.post(
        "/inventory/add",
        data={
            "name": "Forbidden source",
            "relative_path": "demo"
        }
    )

    assert response.status_code == 403


def test_scan_requires_post(
    client,
    inventory_env,
    source_id
):
    """Запрет запуска сканирования через GET."""

    login(client)

    response = client.get(
        f"/inventory/{source_id}/scan"
    )

    assert response.status_code == 405


def test_scan_csrf_protection(
    app,
    client,
    inventory_env,
    source_id
):
    """Защита запуска сканирования через CSRF."""

    login(client)

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        f"/inventory/{source_id}/scan"
    )

    assert response.status_code == 400

    inventory_env["mongo"].inventory_snapshots \
        .insert_one.assert_not_called()


def test_missing_source(
    client,
    inventory_env
):
    """Обработка отсутствующего источника."""

    login(client)

    response = client.get(
        "/inventory/999999"
    )

    assert response.status_code == 404

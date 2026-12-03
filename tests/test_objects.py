
import json

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from sqlalchemy import select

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

from app.services.objects import (
    ObjectManagementError,
    create_object,
    update_object,
    delete_object
)


PASSWORD = "TestPassword2026!"


@pytest.fixture
def objects_env(app, tmp_path, monkeypatch):
    """Подготовка изолированного окружения."""

    root = tmp_path / "object_sources"
    root.mkdir()

    demo = root / "demo"
    demo.mkdir()

    (demo / "report.txt").write_bytes(
        b"FileEco Analytics"
    )

    (demo / "notes.txt").write_bytes(
        b"Research data"
    )

    documents = demo / "documents"
    documents.mkdir()

    (documents / "document.txt").write_bytes(
        b"Test document"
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

    mongo = MagicMock()

    mongo.inventory_snapshots.find.return_value \
        .sort.return_value.limit.return_value = []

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

    with app.app_context():

        owner = User.query.filter_by(
            username="existing_user"
        ).one()

        users = {
            "owner": owner.id
        }

        for key, role_name in [
            ("other_owner", "owner"),
            ("steward", "steward"),
            ("admin", "admin"),
            ("auditor", "auditor")
        ]:

            role = Role.query.filter_by(
                name=role_name
            ).one()

            user = User(
                username=f"objects_{key}",
                email=f"objects_{key}@example.com",
                full_name=f"Test {key}",
                role=role,
                is_active=True
            )

            user.set_password(PASSWORD)

            db.session.add(user)
            db.session.flush()

            users[key] = user.id

        source = DataSource(
            name="Тестовый источник",
            relative_path="demo",
            description="Источник для тестирования CRUD",
            owner_id=owner.id,
            is_active=True
        )

        db.session.add(source)
        db.session.commit()

        source_id = source.id

    return {
        "root": root,
        "demo": demo,
        "source_id": source_id,
        "users": users,
        "mongo": mongo
    }


@pytest.fixture
def object_data():
    """Корректные метаданные ручной записи."""

    return {
        "relative_path": "manual_file.txt",
        "object_type": "file",
        "size_bytes": 1024,
        "owner_name": "Test Owner",
        "created_at": datetime(2026, 1, 1, 10, 0),
        "modified_at": datetime(2026, 1, 2, 10, 0),
        "accessed_at": datetime(2026, 1, 3, 10, 0),
        "checksum": "a" * 64,
        "description": "Тестовая ручная запись"
    }


@pytest.fixture
def manual_object(app, objects_env, object_data):
    """Создание ручной записи для тестов."""

    with app.app_context():

        item = create_object(
            source_id=objects_env["source_id"],
            user_id=objects_env["users"]["owner"],
            data=object_data
        )

        return item.id


@pytest.fixture
def scanned_source(app, objects_env):
    """Первичная инвентаризация источника."""

    with app.app_context():

        inventory_service.inventory_source(
            source_id=objects_env["source_id"],
            user_id=objects_env["users"]["owner"]
        )

    return objects_env["source_id"]


def login(client, role="owner"):
    """Вход пользователя с заданной ролью."""

    username = (
        "existing_user"
        if role == "owner"
        else f"objects_{role}"
    )

    response = client.post(
        "/login",
        data={
            "username": username,
            "password": PASSWORD
        }
    )

    assert response.status_code == 302

    assert response.headers["Location"].endswith("/")


def form_data(data):
    """Преобразование метаданных в данные HTML-формы."""

    result = {}

    for key, value in data.items():

        if isinstance(value, datetime):

            result[key] = value.strftime(
                "%Y-%m-%dT%H:%M"
            )

        elif value is None:

            result[key] = ""

        else:

            result[key] = str(value)

    return result


# =========================================
# Создание объектов
# =========================================


def test_create_object(app, objects_env, object_data):

    with app.app_context():

        item = create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            object_data
        )

        assert item.id is not None
        assert item.name == "manual_file.txt"
        assert item.relative_path == "manual_file.txt"
        assert item.object_type == "file"
        assert item.extension == ".txt"
        assert item.size_bytes == 1024
        assert item.owner_name == "Test Owner"
        assert item.checksum == "a" * 64
        assert item.is_manual
        assert not item.is_present
        assert item.scanned_at is None
        assert item.description == object_data["description"]

        assert item.created_by_id == (
            objects_env["users"]["owner"]
        )


def test_create_directory(app, objects_env, object_data):

    object_data.update({
        "relative_path": "new_directory",
        "object_type": "directory"
    })

    with app.app_context():

        item = create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            object_data
        )

        assert item.is_directory
        assert item.extension is None
        assert item.checksum is None


def test_create_zero_size(app, objects_env, object_data):

    object_data["size_bytes"] = 0

    with app.app_context():

        item = create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            object_data
        )

        assert item.size_bytes == 0


def test_create_without_optional_fields(
    app,
    objects_env
):

    with app.app_context():

        item = create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            {
                "relative_path": "empty.txt",
                "object_type": "file",
                "size_bytes": 0
            }
        )

        assert item.owner_name is None
        assert item.created_at is None
        assert item.modified_at is None
        assert item.accessed_at is None
        assert item.checksum is None
        assert item.description is None


def test_create_does_not_create_physical_file(
    app,
    objects_env,
    manual_object
):

    path = objects_env["demo"] / "manual_file.txt"

    assert not path.exists()


# =========================================
# Проверка входных данных
# =========================================


@pytest.mark.parametrize(
    "invalid_path",
    [
        "",
        ".",
        "..",
        "../outside.txt",
        "documents/../../outside.txt",
        "C:/Windows/test.txt",
        "/absolute.txt",
        "invalid?.txt",
        "CON.txt",
        "folder./file.txt"
    ]
)
def test_invalid_object_path(
    app,
    objects_env,
    object_data,
    invalid_path
):

    object_data["relative_path"] = invalid_path

    with app.app_context():

        with pytest.raises(ObjectManagementError):

            create_object(
                objects_env["source_id"],
                objects_env["users"]["owner"],
                object_data
            )


@pytest.mark.parametrize(
    "field,value",
    [
        ("object_type", "unknown"),
        ("size_bytes", -1),
        ("size_bytes", 1.5),
        ("size_bytes", True),
        ("size_bytes", 9223372036854775808),
        ("checksum", "invalid"),
        ("checksum", "g" * 64),
        ("owner_name", "a" * 256),
        ("description", "a" * 2001),
        ("created_at", "invalid-date"),
        ("modified_at", datetime(2025, 1, 1)),
        ("accessed_at", datetime(2025, 1, 1))
    ]
)
def test_invalid_metadata(
    app,
    objects_env,
    object_data,
    field,
    value
):

    object_data[field] = value

    with app.app_context():

        with pytest.raises(ObjectManagementError):

            create_object(
                objects_env["source_id"],
                objects_env["users"]["owner"],
                object_data
            )


@pytest.mark.parametrize(
    "duplicate_path",
    [
        "manual_file.txt",
        "MANUAL_FILE.TXT",
        "./manual_file.txt"
    ]
)
def test_duplicate_object(
    app,
    objects_env,
    object_data,
    manual_object,
    duplicate_path
):

    object_data["relative_path"] = duplicate_path

    with app.app_context():

        with pytest.raises(ObjectManagementError):

            create_object(
                objects_env["source_id"],
                objects_env["users"]["owner"],
                object_data
            )


# =========================================
# Редактирование объектов
# =========================================


def test_update_manual_object(
    app,
    objects_env,
    object_data,
    manual_object
):

    object_data.update({
        "relative_path": "renamed.pdf",
        "size_bytes": 2048,
        "description": "Обновлённое описание"
    })

    with app.app_context():

        item = update_object(
            manual_object,
            objects_env["users"]["owner"],
            object_data
        )

        assert item.name == "renamed.pdf"
        assert item.extension == ".pdf"
        assert item.size_bytes == 2048

        assert item.description == (
            "Обновлённое описание"
        )

        assert item.updated_at is not None

        assert item.updated_by_id == (
            objects_env["users"]["owner"]
        )

        assert item.is_manual


def test_update_automatic_object(
    app,
    objects_env,
    scanned_source
):

    with app.app_context():

        item = FileObject.query.filter_by(
            source_id=scanned_source,
            relative_path="report.txt"
        ).one()

        original_size = item.size_bytes
        original_checksum = item.checksum

        updated = update_object(
            item.id,
            objects_env["users"]["owner"],
            {
                "description": "Описание отчёта",
                "relative_path": "changed.txt",
                "size_bytes": 999999,
                "checksum": "b" * 64
            }
        )

        assert updated.description == "Описание отчёта"
        assert updated.relative_path == "report.txt"
        assert updated.size_bytes == original_size
        assert updated.checksum == original_checksum
        assert updated.is_automatic


def test_update_duplicate_path(
    app,
    objects_env,
    object_data,
    manual_object
):

    with app.app_context():

        second_data = {
            **object_data,
            "relative_path": "second.txt"
        }

        create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            second_data
        )

        object_data["relative_path"] = "SECOND.TXT"

        with pytest.raises(ObjectManagementError):

            update_object(
                manual_object,
                objects_env["users"]["owner"],
                object_data
            )


def test_update_without_changes(
    app,
    objects_env,
    object_data,
    manual_object
):

    with app.app_context():

        item = update_object(
            manual_object,
            objects_env["users"]["owner"],
            object_data
        )

        assert item.updated_at is None

        assert AuditLog.query.filter_by(
            entity_type="file_object",
            entity_id=manual_object,
            action="object_update"
        ).count() == 0


# =========================================
# Удаление объектов
# =========================================


def test_delete_manual_object(
    app,
    objects_env,
    manual_object
):

    with app.app_context():

        source_id = delete_object(
            manual_object,
            objects_env["users"]["owner"]
        )

        assert source_id == objects_env["source_id"]

        assert db.session.get(
            FileObject,
            manual_object
        ) is None


def test_delete_automatic_keeps_file(
    app,
    objects_env,
    scanned_source
):

    path = objects_env["demo"] / "report.txt"

    original_content = path.read_bytes()

    with app.app_context():

        item = FileObject.query.filter_by(
            source_id=scanned_source,
            relative_path="report.txt"
        ).one()

        object_id = item.id

        delete_object(
            object_id,
            objects_env["users"]["owner"]
        )

        assert db.session.get(
            FileObject,
            object_id
        ) is None

    assert path.exists()
    assert path.read_bytes() == original_content


# =========================================
# Журналирование операций
# =========================================


def test_create_audit_log(
    app,
    objects_env,
    manual_object
):

    with app.app_context():

        audit = AuditLog.query.filter_by(
            action="object_create",
            entity_type="file_object",
            entity_id=manual_object
        ).one()

        details = json.loads(audit.details)

        assert audit.user_id == (
            objects_env["users"]["owner"]
        )

        assert audit.created_at is not None
        assert audit.status == "success"
        assert details["before"] is None

        assert details["after"]["relative_path"] == (
            "manual_file.txt"
        )

        assert details["after"]["origin"] == "manual"


def test_update_audit_log(
    app,
    objects_env,
    object_data,
    manual_object
):

    object_data["size_bytes"] = 4096

    with app.app_context():

        update_object(
            manual_object,
            objects_env["users"]["owner"],
            object_data
        )

        audit = AuditLog.query.filter_by(
            action="object_update",
            entity_type="file_object",
            entity_id=manual_object
        ).one()

        details = json.loads(audit.details)

        assert details["before"]["size_bytes"] == 1024
        assert details["after"]["size_bytes"] == 4096

        assert audit.user_id == (
            objects_env["users"]["owner"]
        )

        assert audit.created_at is not None


def test_delete_audit_log(
    app,
    objects_env,
    manual_object
):

    with app.app_context():

        delete_object(
            manual_object,
            objects_env["users"]["owner"]
        )

        audit = AuditLog.query.filter_by(
            action="object_delete",
            entity_type="file_object",
            entity_id=manual_object
        ).one()

        details = json.loads(audit.details)

        assert details["before"]["id"] == manual_object
        assert details["after"] is None

        assert audit.user_id == (
            objects_env["users"]["owner"]
        )

        assert audit.created_at is not None


def test_create_rollback_on_audit_error(
    app,
    objects_env,
    object_data,
    monkeypatch
):

    from app.services import objects as objects_service

    def broken_audit(*args, **kwargs):

        raise RuntimeError("Test audit failure")

    monkeypatch.setattr(
        objects_service,
        "write_audit_log",
        broken_audit
    )

    with app.app_context():

        with pytest.raises(RuntimeError):

            create_object(
                objects_env["source_id"],
                objects_env["users"]["owner"],
                object_data
            )

        assert FileObject.query.filter_by(
            source_id=objects_env["source_id"]
        ).count() == 0


# =========================================
# Взаимодействие с инвентаризацией
# =========================================


def test_scan_preserves_manual_object(
    app,
    objects_env,
    manual_object
):

    with app.app_context():

        result = inventory_service.inventory_source(
            objects_env["source_id"],
            objects_env["users"]["owner"]
        )

        item = db.session.get(
            FileObject,
            manual_object
        )

        assert item.is_manual
        assert not item.is_present
        assert item.scanned_at is None

        assert result["objects_count"] == 4
        assert result["confirmed_objects"] == 0
        assert result["missing_objects"] == 0


def test_scan_confirms_manual_object(
    app,
    objects_env,
    manual_object
):

    path = objects_env["demo"] / "manual_file.txt"

    path.write_bytes(b"Real file content")

    with app.app_context():

        result = inventory_service.inventory_source(
            objects_env["source_id"],
            objects_env["users"]["owner"]
        )

        item = db.session.get(
            FileObject,
            manual_object
        )

        assert item.is_automatic
        assert item.is_present
        assert item.scanned_at is not None
        assert item.size_bytes == path.stat().st_size
        assert item.checksum != "a" * 64

        assert item.description == (
            "Тестовая ручная запись"
        )

        assert item.created_by_id == (
            objects_env["users"]["owner"]
        )

        assert result["confirmed_objects"] == 1
        assert result["objects_count"] == 5
        assert result["new_objects"] == 4
        assert result["updated_objects"] == 1


def test_scan_matches_windows_path(
    app,
    objects_env,
    object_data
):

    object_data["relative_path"] = "REPORT.TXT"

    with app.app_context():

        item = create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            object_data
        )

        object_id = item.id

        result = inventory_service.inventory_source(
            objects_env["source_id"],
            objects_env["users"]["owner"]
        )

        item = db.session.get(
            FileObject,
            object_id
        )

        assert item.is_automatic
        assert item.relative_path == "report.txt"
        assert result["confirmed_objects"] == 1

        assert FileObject.query.filter_by(
            source_id=objects_env["source_id"]
        ).count() == 4


def test_scan_preserves_description(
    app,
    objects_env,
    scanned_source
):

    with app.app_context():

        item = FileObject.query.filter_by(
            source_id=scanned_source,
            relative_path="report.txt"
        ).one()

        update_object(
            item.id,
            objects_env["users"]["owner"],
            {"description": "Важный отчёт"}
        )

        inventory_service.inventory_source(
            scanned_source,
            objects_env["users"]["owner"]
        )

        assert item.description == "Важный отчёт"


def test_scan_restores_deleted_record(
    app,
    objects_env,
    scanned_source
):

    with app.app_context():

        item = FileObject.query.filter_by(
            source_id=scanned_source,
            relative_path="report.txt"
        ).one()

        delete_object(
            item.id,
            objects_env["users"]["owner"]
        )

        result = inventory_service.inventory_source(
            scanned_source,
            objects_env["users"]["owner"]
        )

        restored = FileObject.query.filter_by(
            source_id=scanned_source,
            relative_path="report.txt"
        ).one()

        assert restored.is_present
        assert restored.is_automatic
        assert result["new_objects"] == 1


# =========================================
# Веб-интерфейс
# =========================================


def test_add_object_page(client, objects_env):

    login(client)

    response = client.get(
        f"/inventory/{objects_env['source_id']}/objects/add"
    )

    assert response.status_code == 200

    assert "Добавление объекта" in (
        response.get_data(as_text=True)
    )


def test_add_object_post(
    app,
    client,
    objects_env,
    object_data
):

    login(client)

    response = client.post(
        f"/inventory/{objects_env['source_id']}/objects/add",
        data=form_data(object_data)
    )

    assert response.status_code == 302

    assert "presence=unconfirmed" in (
        response.headers["Location"]
    )

    with app.app_context():

        item = FileObject.query.filter_by(
            source_id=objects_env["source_id"],
            relative_path="manual_file.txt"
        ).one()

        assert item.is_manual


def test_edit_object_page(
    client,
    objects_env,
    manual_object
):

    login(client)

    response = client.get(
        f"/inventory/objects/{manual_object}/edit"
    )

    assert response.status_code == 200

    assert "Редактирование объекта" in (
        response.get_data(as_text=True)
    )


def test_edit_object_post(
    app,
    client,
    objects_env,
    object_data,
    manual_object
):

    login(client)

    object_data["description"] = "Новое описание"

    response = client.post(
        f"/inventory/objects/{manual_object}/edit",
        data=form_data(object_data)
    )

    assert response.status_code == 302

    with app.app_context():

        item = db.session.get(
            FileObject,
            manual_object
        )

        assert item.description == "Новое описание"


def test_delete_object_page(
    client,
    objects_env,
    manual_object
):

    login(client)

    response = client.get(
        f"/inventory/objects/{manual_object}/delete"
    )

    assert response.status_code == 200

    assert "Удаление объекта" in (
        response.get_data(as_text=True)
    )


def test_delete_without_confirmation(
    app,
    client,
    objects_env,
    manual_object
):

    login(client)

    response = client.post(
        f"/inventory/objects/{manual_object}/delete",
        data={}
    )

    assert response.status_code == 200

    with app.app_context():

        assert db.session.get(
            FileObject,
            manual_object
        ) is not None


def test_delete_object_post(
    app,
    client,
    objects_env,
    manual_object
):

    login(client)

    response = client.post(
        f"/inventory/objects/{manual_object}/delete",
        data={"confirm": "y"}
    )

    assert response.status_code == 302

    with app.app_context():

        assert db.session.get(
            FileObject,
            manual_object
        ) is None


# =========================================
# Поиск, фильтрация и статистика
# =========================================


def test_manual_objects_filter(
    client,
    objects_env,
    manual_object,
    scanned_source
):

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={
            "presence": "unconfirmed"
        }
    )

    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "manual_file.txt" in html
    assert "Не подтверждён" in html
    assert "Найдено записей: 1" in html
    assert "report.txt" not in html


def test_automatic_objects_filter(
    client,
    objects_env,
    manual_object,
    scanned_source
):

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}",
        query_string={
            "presence": "all",
            "origin": "automatic"
        }
    )

    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "report.txt" in html
    assert "manual_file.txt" not in html
    assert "Найдено записей: 4" in html


def test_search_by_description(
    client,
    objects_env,
    manual_object
):

    login(client)

    response = client.get(
        f"/inventory/{objects_env['source_id']}",
        query_string={
            "presence": "all",
            "search": "Тестовая ручная запись"
        }
    )

    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "manual_file.txt" in html
    assert "Найдено записей: 1" in html


def test_manual_records_excluded_from_statistics(
    client,
    objects_env,
    manual_object,
    scanned_source,
    monkeypatch
):

    captured = {}

    original_render = inventory_routes.render_template

    def capture_template(template, **context):

        captured.update(context)

        return original_render(
            template,
            **context
        )

    monkeypatch.setattr(
        inventory_routes,
        "render_template",
        capture_template
    )

    login(client)

    response = client.get(
        f"/inventory/{scanned_source}"
    )

    assert response.status_code == 200

    statistics = captured["statistics"]

    assert statistics["files_count"] == 3
    assert statistics["directories_count"] == 1
    assert statistics["objects_count"] == 4
    assert statistics["manual_count"] == 1
    assert statistics["missing_count"] == 0
    assert statistics["catalog_count"] == 5

    expected_size = sum(
        path.stat().st_size
        for path in objects_env["demo"].rglob("*")
        if path.is_file()
    )

    assert statistics["total_size_bytes"] == expected_size


# =========================================
# Разграничение прав доступа
# =========================================


@pytest.mark.parametrize(
    "role,expected_status",
    [
        ("owner", 200),
        ("other_owner", 403),
        ("steward", 200),
        ("admin", 200),
        ("auditor", 403)
    ]
)
def test_add_permissions(
    client,
    objects_env,
    role,
    expected_status
):

    login(client, role)

    response = client.get(
        f"/inventory/{objects_env['source_id']}/objects/add"
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "role,expected_status",
    [
        ("owner", 302),
        ("other_owner", 403),
        ("steward", 302),
        ("admin", 302),
        ("auditor", 403)
    ]
)
def test_edit_permissions(
    client,
    objects_env,
    object_data,
    manual_object,
    role,
    expected_status
):

    login(client, role)

    object_data["description"] = "Изменение записи"

    response = client.post(
        f"/inventory/objects/{manual_object}/edit",
        data=form_data(object_data)
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "role,expected_status",
    [
        ("owner", 302),
        ("other_owner", 403),
        ("steward", 302),
        ("admin", 302),
        ("auditor", 403)
    ]
)
def test_delete_permissions(
    app,
    client,
    objects_env,
    manual_object,
    role,
    expected_status
):

    login(client, role)

    response = client.post(
        f"/inventory/objects/{manual_object}/delete",
        data={"confirm": "y"}
    )

    assert response.status_code == expected_status

    with app.app_context():

        item = db.session.get(
            FileObject,
            manual_object
        )

        if expected_status == 302:

            assert item is None

        else:

            assert item is not None


def test_auditor_cannot_create(
    app,
    client,
    objects_env,
    object_data
):

    login(client, "auditor")

    response = client.post(
        f"/inventory/{objects_env['source_id']}/objects/add",
        data=form_data(object_data)
    )

    assert response.status_code == 403

    with app.app_context():

        assert FileObject.query.filter_by(
            source_id=objects_env["source_id"]
        ).count() == 0


def test_auditor_has_no_management_buttons(
    client,
    objects_env,
    manual_object
):

    login(client, "auditor")

    response = client.get(
        f"/inventory/{objects_env['source_id']}",
        query_string={"presence": "all"}
    )

    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Режим просмотра" in html
    assert "manual_file.txt" in html
    assert "+ Добавить объект" not in html

    assert (
        f"/inventory/objects/{manual_object}/edit"
        not in html
    )

    assert (
        f"/inventory/objects/{manual_object}/delete"
        not in html
    )


def test_disabled_source(
    app,
    client,
    objects_env
):

    with app.app_context():

        source = db.session.get(
            DataSource,
            objects_env["source_id"]
        )

        source.is_active = False

        db.session.commit()

    login(client)

    response = client.get(
        f"/inventory/{objects_env['source_id']}/objects/add"
    )

    assert response.status_code == 403


# =========================================
# Авторизация и безопасность
# =========================================


def test_objects_require_login(
    client,
    objects_env,
    manual_object
):

    urls = [
        f"/inventory/{objects_env['source_id']}/objects/add",
        f"/inventory/objects/{manual_object}/edit",
        f"/inventory/objects/{manual_object}/delete"
    ]

    for url in urls:

        response = client.get(url)

        assert response.status_code == 302
        assert "/login" in response.headers["Location"]


@pytest.mark.parametrize(
    "action",
    ["edit", "delete"]
)
def test_missing_object(
    client,
    objects_env,
    action
):

    login(client)

    response = client.get(
        f"/inventory/objects/999999/{action}"
    )

    assert response.status_code == 404


def test_missing_source(client, objects_env):

    login(client)

    response = client.get(
        "/inventory/999999/objects/add"
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "action",
    ["add", "edit", "delete"]
)
def test_objects_csrf(
    app,
    client,
    objects_env,
    manual_object,
    object_data,
    action
):

    login(client)

    app.config["WTF_CSRF_ENABLED"] = True

    if action == "add":

        url = (
            f"/inventory/{objects_env['source_id']}"
            f"/objects/add"
        )

        data = form_data(object_data)

    elif action == "edit":

        url = f"/inventory/objects/{manual_object}/edit"

        data = form_data(object_data)

    else:

        url = f"/inventory/objects/{manual_object}/delete"

        data = {"confirm": "y"}

    response = client.post(
        url,
        data=data
    )

    assert response.status_code == 400


def test_description_xss_escaped(
    app,
    client,
    objects_env,
    object_data
):

    object_data["description"] = (
        "<script>alert('XSS')</script>"
    )

    with app.app_context():

        create_object(
            objects_env["source_id"],
            objects_env["users"]["owner"],
            object_data
        )

    login(client)

    response = client.get(
        f"/inventory/{objects_env['source_id']}",
        query_string={"presence": "all"}
    )

    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<script>alert('XSS')</script>" not in html
    assert "&lt;script&gt;" in html

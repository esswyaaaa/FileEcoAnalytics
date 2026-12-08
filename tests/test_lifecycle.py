
"""Комплексное тестирование жизненного цикла данных."""

import hashlib
import os
import zipfile

from app.utils.file_encryption import is_encrypted_file
from app.utils.protected_archive import open_protected_archive

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.extensions import db

from app.models import (
    User,
    Role,
    DataSource,
    FileObject,
    RetentionPolicy,
    LifecycleRequest,
    ArchivedObject,
    AuditLog,
)

from app.services.lifecycle import (
    filesystem,
    archiving,
)

from app.services.lifecycle.categories import (
    classify_file_object,
    is_eligible_for_lifecycle,
)

from app.services.lifecycle.policies import (
    create_retention_policy,
    update_retention_policy,
    deactivate_retention_policy,
    activate_retention_policy,
    RetentionPolicyError,
)

from app.services.lifecycle.expiration import (
    evaluate_file_expiration,
    get_expiration_report,
)

from app.services.lifecycle.requests import (
    create_manual_request,
    create_retention_request,
    LifecycleRequestError,
    LifecyclePermissionError,
)

from app.services.lifecycle.decisions import (
    approve_request,
    reject_request,
    cancel_request,
)

from app.services.lifecycle.archiving import (
    execute_archive_request,
)

from app.services.lifecycle.deletion import (
    execute_deletion_request,
)

from app.services.lifecycle.automation import (
    run_retention_automation,
    preview_retention_automation,
)

from app.services.lifecycle.automatic_archiving import (
    run_automatic_archiving,
    preview_automatic_archiving,
    get_automatic_archiving_overview,
)

from app.services.lifecycle.permissions import (
    get_lifecycle_permissions,
)
from app.utils.stream_encryption import STREAM_MAGIC


PASSWORD = "TestPassword2026!"


# ==========================================================
# Изолированная тестовая среда
# ==========================================================

@pytest.fixture
def lifecycle_env(app, tmp_path, monkeypatch):

    with app.app_context():

        assert app.config["TESTING"] is True

        assert app.extensions[
            "mongo_db"
        ].name.startswith("fileeco_test_")

        database_path = Path(
            db.engine.url.database
        ).resolve()

        assert database_path.is_relative_to(
            tmp_path.resolve()
        )

        data_root = tmp_path / "lifecycle_sources"

        data_root.mkdir()

        archive_root = tmp_path / "archives"

        archive_root.mkdir(exist_ok=True)

        app.config["ARCHIVE_DIR"] = archive_root

        monkeypatch.setattr(
            filesystem,
            "DATA_SOURCES_ROOT",
            data_root,
        )

        monkeypatch.setattr(
            archiving,
            "DATA_SOURCES_ROOT",
            data_root,
        )

        users = {}

        for role_name in (
            "owner",
            "steward",
            "admin",
            "auditor",
        ):

            role = Role.query.filter_by(
                name=role_name
            ).one()

            user = User(
                username=f"lifecycle_{role_name}",
                email=(
                    f"lifecycle_{role_name}"
                    "@example.com"
                ),
                full_name=f"Test {role_name}",
                role=role,
                is_active=True,
            )

            user.set_password(PASSWORD)

            db.session.add(user)

            users[role_name] = user

        db.session.commit()

        source_directory = data_root / "test_source"

        source_directory.mkdir()

        source = DataSource(
            name="Lifecycle test source",
            relative_path="test_source",
            owner_id=users["owner"].id,
            is_active=True,
            last_scan_at=datetime.now(
                timezone.utc
            ).replace(tzinfo=None),
        )

        db.session.add(source)

        db.session.commit()

        yield {
            "app": app,
            "users": users,
            "source": source,
            "source_directory": source_directory,
            "data_root": data_root,
            "archive_root": archive_root,
            "tmp_path": tmp_path,
        }

        db.session.rollback()


# ==========================================================
# Вспомогательные функции
# ==========================================================

def user_id(env, role):

    return env["users"][role].id


def create_test_file(
    env,
    name="document.txt",
    content=b"FileEco lifecycle test\n" * 100,
    age_days=100,
):

    path = env["source_directory"] / name

    assert path.resolve().is_relative_to(
        env["tmp_path"].resolve()
    )

    path.write_bytes(content)

    date = (
        datetime.now(timezone.utc)
        - timedelta(days=age_days)
    )

    os.utime(
        path,
        (
            date.timestamp(),
            date.timestamp(),
        ),
    )

    date = date.replace(tzinfo=None)

    file_object = FileObject(
        source_id=env["source"].id,
        name=name,
        relative_path=name,
        object_type="file",
        extension=path.suffix.lower(),
        size_bytes=len(content),
        owner_name="Test owner",
        created_at=date,
        modified_at=date,
        accessed_at=date,
        checksum=hashlib.sha256(
            content
        ).hexdigest(),
        scanned_at=datetime.now(
            timezone.utc
        ).replace(tzinfo=None),
        is_present=True,
        origin="automatic",
    )

    db.session.add(file_object)

    db.session.commit()

    return file_object, path, content


def create_policy(
    env,
    retention_days=30,
    automatic_archive=True,
    is_active=True,
):

    return create_retention_policy(
        user_id=user_id(env, "steward"),
        name="Test retention policy",
        category="documents",
        retention_days=retention_days,
        date_basis="modified_at",
        expiration_action="archive",
        automatic_archive=automatic_archive,
        is_active=is_active,
    )


def create_request(
    env,
    file_object,
    action="archive",
):

    return create_manual_request(
        user_id=user_id(env, "owner"),
        file_object_id=file_object.id,
        action=action,
        reason="Test lifecycle operation",
    )


def approve(env, lifecycle_request):

    return approve_request(
        user_id=user_id(env, "steward"),
        request_id=lifecycle_request.id,
        comment="Test approval",
    )


def refresh_request(request_id):

    db.session.expire_all()

    return db.session.get(
        LifecycleRequest,
        request_id,
    )


def login_as(client, env, role):

    response = client.post(
        "/login",
        data={
            "username": (
                env["users"][role].username
            ),
            "password": PASSWORD,
        },
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)

    with client.session_transaction() as session:

        assert session.get("_user_id") == str(
            user_id(env, role)
        )


# ==========================================================
# 1. Категоризация
# ==========================================================

@pytest.mark.parametrize(
    "filename, expected_category",
    [
        ("document.txt", "documents"),
        ("report.pdf", "documents"),
        ("table.xlsx", "spreadsheets"),
        ("presentation.pptx", "presentations"),
        ("photo.png", "images"),
        ("photo.jpg", "images"),
        ("audio.mp3", "audio"),
        ("video.mp4", "video"),
        ("archive.zip", "archives"),
        ("script.py", "source_code"),
        ("database.sqlite", "databases"),
        ("data.json", "structured_data"),
        ("application.log", "logs"),
        ("cache.tmp", "temporary"),
        ("program.exe", "executables"),
    ],
)
def test_file_category(
    lifecycle_env,
    filename,
    expected_category,
):

    file_object, _, _ = create_test_file(
        lifecycle_env,
        name=filename,
    )

    assert classify_file_object(
        file_object
    ) == expected_category


def test_automatic_file_is_eligible(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    assert is_eligible_for_lifecycle(
        file_object
    )


def test_missing_file_is_not_eligible(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    file_object.is_present = False

    db.session.commit()

    assert not is_eligible_for_lifecycle(
        file_object
    )


def test_manual_file_is_not_eligible(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    file_object.origin = "manual"

    file_object.is_present = False

    db.session.commit()

    assert not is_eligible_for_lifecycle(
        file_object
    )


def test_invalid_checksum_is_not_eligible(
    lifecycle_env,
):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    file_object.checksum = "invalid"

    assert not is_eligible_for_lifecycle(
        file_object
    )

    db.session.rollback()


# ==========================================================
# 2. Правила хранения
# ==========================================================

def test_create_retention_policy(lifecycle_env):

    policy = create_policy(lifecycle_env)

    assert policy.id is not None

    assert policy.category == "documents"

    assert policy.retention_days == 30

    assert policy.is_active

    assert policy.automatic_archive


@pytest.mark.parametrize(
    "retention_days",
    [0, -1, 36501],
)
def test_invalid_retention_days(
    lifecycle_env,
    retention_days,
):

    with pytest.raises(RetentionPolicyError):

        create_policy(
            lifecycle_env,
            retention_days=retention_days,
        )


@pytest.mark.parametrize(
    "role",
    ["owner", "admin", "auditor"],
)
def test_policy_creation_permission(
    lifecycle_env,
    role,
):

    with pytest.raises(RetentionPolicyError):

        create_retention_policy(
            user_id=user_id(
                lifecycle_env,
                role,
            ),
            name="Unauthorized policy",
            category="documents",
            retention_days=30,
        )


def test_duplicate_category_policy(lifecycle_env):

    create_policy(lifecycle_env)

    with pytest.raises(RetentionPolicyError):

        create_policy(lifecycle_env)


def test_update_retention_policy(lifecycle_env):

    policy = create_policy(lifecycle_env)

    updated = update_retention_policy(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        policy_id=policy.id,
        name="Updated retention policy",
        category="documents",
        retention_days=60,
        date_basis="modified_at",
        expiration_action="archive",
        automatic_archive=True,
        is_active=True,
    )

    assert updated.retention_days == 60

    assert updated.name == (
        "Updated retention policy"
    )


def test_activate_deactivate_policy(lifecycle_env):

    policy = create_policy(lifecycle_env)

    deactivate_retention_policy(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        policy_id=policy.id,
    )

    db.session.refresh(policy)

    assert not policy.is_active

    activate_retention_policy(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        policy_id=policy.id,
    )

    db.session.refresh(policy)

    assert policy.is_active


# ==========================================================
# 3. Контроль сроков хранения
# ==========================================================

@pytest.mark.parametrize(
    "age_days, expected_status",
    [
        (1, "valid"),
        (25, "expiring_soon"),
        (31, "expired"),
        (100, "expired"),
    ],
)
def test_expiration_status(
    lifecycle_env,
    age_days,
    expected_status,
):

    file_object, _, _ = create_test_file(
        lifecycle_env,
        age_days=age_days,
    )

    policy = create_policy(lifecycle_env)

    result = evaluate_file_expiration(
        file_object=file_object,
        policy=policy,
        warning_days=10,
        lookup_policy=False,
    )

    assert result["status"] == expected_status


def test_expiration_without_policy(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    result = evaluate_file_expiration(
        file_object=file_object,
    )

    assert result["status"] == "no_policy"


def test_expiration_missing_date(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    policy = create_policy(lifecycle_env)

    file_object.modified_at = None

    result = evaluate_file_expiration(
        file_object=file_object,
        policy=policy,
        lookup_policy=False,
    )

    assert result["status"] == "unknown_date"


def test_expiration_future_date(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env,
        age_days=-10,
    )

    policy = create_policy(lifecycle_env)

    result = evaluate_file_expiration(
        file_object=file_object,
        policy=policy,
        lookup_policy=False,
    )

    assert result["status"] == "invalid_date"


def test_expiration_report(lifecycle_env):

    create_test_file(lifecycle_env)

    create_policy(lifecycle_env)

    report = get_expiration_report(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        source_id=lifecycle_env["source"].id,
    )

    assert report["results_count"] == 1

    assert report["results"][0]["status"] == (
        "expired"
    )


# ==========================================================
# 4. Запросы жизненного цикла
# ==========================================================

@pytest.mark.parametrize(
    "action",
    ["archive", "delete"],
)
def test_create_manual_request(
    lifecycle_env,
    action,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    assert lifecycle_request.status == "pending"

    assert lifecycle_request.action == action

    assert lifecycle_request.origin == "manual"

    assert path.exists()


def test_duplicate_active_request(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    create_request(
        lifecycle_env,
        file_object,
    )

    with pytest.raises(LifecycleRequestError):

        create_request(
            lifecycle_env,
            file_object,
        )


def test_auditor_cannot_create_request(
    lifecycle_env,
):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    with pytest.raises(LifecyclePermissionError):

        create_manual_request(
            user_id=user_id(
                lifecycle_env,
                "auditor",
            ),
            file_object_id=file_object.id,
            action="archive",
            reason="Unauthorized operation",
        )


def test_owner_cannot_request_foreign_file(
    lifecycle_env,
):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    other_owner = User.query.filter_by(
        username="existing_user"
    ).one()

    with pytest.raises(LifecycleRequestError):

        create_manual_request(
            user_id=other_owner.id,
            file_object_id=file_object.id,
            action="archive",
            reason="Foreign file operation",
        )


def test_approve_request(lifecycle_env):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    db.session.refresh(lifecycle_request)

    assert lifecycle_request.status == "approved"

    assert lifecycle_request.approved_by_id == (
        user_id(lifecycle_env, "steward")
    )

    assert lifecycle_request.approved_at is not None

    assert path.exists()


@pytest.mark.parametrize(
    "role",
    ["owner", "admin", "auditor"],
)
def test_approval_permission(
    lifecycle_env,
    role,
):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    with pytest.raises(LifecyclePermissionError):

        approve_request(
            user_id=user_id(
                lifecycle_env,
                role,
            ),
            request_id=lifecycle_request.id,
            comment="Unauthorized approval",
        )


def test_reject_request(lifecycle_env):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    reject_request(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        request_id=lifecycle_request.id,
        comment="Test rejection",
    )

    db.session.refresh(lifecycle_request)

    assert lifecycle_request.status == "rejected"

    assert path.exists()


def test_cancel_request(lifecycle_env):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    cancel_request(
        user_id=user_id(
            lifecycle_env,
            "owner",
        ),
        request_id=lifecycle_request.id,
        reason="Test cancellation",
    )

    db.session.refresh(lifecycle_request)

    assert lifecycle_request.status == "cancelled"

    assert path.exists()


# ==========================================================
# 5. Физическое архивирование
# ==========================================================

def test_physical_archiving(lifecycle_env):

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    request_id = lifecycle_request.id

    execute_archive_request(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        request_id=request_id,
    )

    lifecycle_request = refresh_request(
        request_id
    )

    assert lifecycle_request.status == "completed"

    assert not path.exists()

    db.session.refresh(file_object)

    assert not file_object.is_present

    archive = ArchivedObject.query.filter_by(
        request_id=request_id
    ).one()

    assert archive.is_verified

    assert archive.status == "archived"

    archive_path = (
        lifecycle_env["archive_root"]
        / archive.archive_relative_path
    )

    assert archive_path.exists()

    assert archive_path.resolve().is_relative_to(
        lifecycle_env["archive_root"].resolve()
    )

    assert archive.archive_checksum == (
        hashlib.sha256(
            archive_path.read_bytes()
        ).hexdigest()
    )

    assert archive_path.name.endswith(".zip.enc")
    with archive_path.open('rb') as encrypted:
        assert encrypted.read(len(STREAM_MAGIC)) == STREAM_MAGIC
    assert not zipfile.is_zipfile(archive_path)

    with open_protected_archive(archive_path) as zip_file:

        assert zip_file.testzip() is None

        restored_content = zip_file.read(
            archive.archive_member_name
        )

    assert restored_content == content

    assert archive.original_checksum == (
        hashlib.sha256(content).hexdigest()
    )

    assert archive.original_size_bytes == (
        len(content)
    )

    assert archive.archive_size_bytes == (
        archive_path.stat().st_size
    )


def test_pending_archive_cannot_execute(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    with pytest.raises(LifecycleRequestError):

        execute_archive_request(
            user_id=user_id(
                lifecycle_env,
                "admin",
            ),
            request_id=lifecycle_request.id,
        )

    assert path.exists()


@pytest.mark.parametrize(
    "role",
    ["owner", "steward", "auditor"],
)
def test_archive_execution_permission(
    lifecycle_env,
    role,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    with pytest.raises(LifecyclePermissionError):

        execute_archive_request(
            user_id=user_id(
                lifecycle_env,
                role,
            ),
            request_id=lifecycle_request.id,
        )

    assert path.exists()


def test_modified_file_cannot_be_archived(
    lifecycle_env,
):

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    changed_content = b"X" * len(content)

    path.write_bytes(changed_content)

    try:

        execute_archive_request(
            user_id=user_id(
                lifecycle_env,
                "admin",
            ),
            request_id=lifecycle_request.id,
        )

    except LifecycleRequestError:

        pass

    assert path.exists()

    assert path.read_bytes() == changed_content

    request = refresh_request(
        lifecycle_request.id
    )

    assert request.status != "completed"


def test_archive_cannot_execute_twice(
    lifecycle_env,
):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    request_id = lifecycle_request.id

    execute_archive_request(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        request_id=request_id,
    )

    with pytest.raises(LifecycleRequestError):

        execute_archive_request(
            user_id=user_id(
                lifecycle_env,
                "admin",
            ),
            request_id=request_id,
        )

    assert ArchivedObject.query.filter_by(
        request_id=request_id
    ).count() == 1


# ==========================================================
# 6. Физическое удаление
# ==========================================================

def test_confirmed_deletion(lifecycle_env):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
        action="delete",
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    execute_deletion_request(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        request_id=lifecycle_request.id,
    )

    request = refresh_request(
        lifecycle_request.id
    )

    assert request.status == "completed"

    assert not path.exists()

    db.session.refresh(file_object)

    assert not file_object.is_present


def test_unapproved_deletion_is_forbidden(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
        action="delete",
    )

    with pytest.raises(LifecycleRequestError):

        execute_deletion_request(
            user_id=user_id(
                lifecycle_env,
                "admin",
            ),
            request_id=lifecycle_request.id,
        )

    assert path.exists()


@pytest.mark.parametrize(
    "role",
    ["owner", "steward", "auditor"],
)
def test_deletion_execution_permission(
    lifecycle_env,
    role,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
        action="delete",
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    with pytest.raises(LifecyclePermissionError):

        execute_deletion_request(
            user_id=user_id(
                lifecycle_env,
                role,
            ),
            request_id=lifecycle_request.id,
        )

    assert path.exists()


def test_changed_file_cannot_be_deleted(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    lifecycle_request = create_request(
        lifecycle_env,
        file_object,
        action="delete",
    )

    approve(
        lifecycle_env,
        lifecycle_request,
    )

    path.write_bytes(b"Changed file")

    try:

        execute_deletion_request(
            user_id=user_id(
                lifecycle_env,
                "admin",
            ),
            request_id=lifecycle_request.id,
        )

    except LifecycleRequestError:

        pass

    assert path.exists()

    assert path.read_bytes() == b"Changed file"

    request = refresh_request(
        lifecycle_request.id
    )

    assert request.status != "completed"


# ==========================================================
# 7. Автоматизация правил хранения
# ==========================================================

def test_retention_automation_preview(
    lifecycle_env,
):

    _, path, _ = create_test_file(
        lifecycle_env
    )

    create_policy(lifecycle_env)

    count_before = LifecycleRequest.query.count()

    result = preview_retention_automation(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        source_id=lifecycle_env["source"].id,
    )

    assert result["dry_run"]

    assert result["ready_candidates"] == 1

    assert LifecycleRequest.query.count() == (
        count_before
    )

    assert path.exists()


def test_retention_automation_creates_request(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    create_policy(lifecycle_env)

    result = run_retention_automation(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        source_id=lifecycle_env["source"].id,
        dry_run=False,
    )

    assert result["created_requests"] == 1

    request = LifecycleRequest.query.filter_by(
        file_object_id=file_object.id
    ).one()

    assert request.status == "pending"

    assert request.action == "archive"

    assert request.origin == "retention"

    assert path.exists()


def test_retention_automation_is_idempotent(
    lifecycle_env,
):

    create_test_file(lifecycle_env)

    create_policy(lifecycle_env)

    parameters = {
        "user_id": user_id(
            lifecycle_env,
            "steward",
        ),
        "source_id": (
            lifecycle_env["source"].id
        ),
        "dry_run": False,
    }

    first = run_retention_automation(
        **parameters
    )

    second = run_retention_automation(
        **parameters
    )

    assert first["created_requests"] == 1

    assert second["created_requests"] == 0

    assert LifecycleRequest.query.count() == 1


def test_disabled_policy_creates_no_request(
    lifecycle_env,
):

    create_test_file(lifecycle_env)

    create_policy(
        lifecycle_env,
        is_active=False,
    )

    result = run_retention_automation(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        dry_run=False,
    )

    assert result["created_requests"] == 0


def test_unexpired_file_creates_no_request(
    lifecycle_env,
):

    create_test_file(
        lifecycle_env,
        age_days=1,
    )

    create_policy(lifecycle_env)

    result = run_retention_automation(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        dry_run=False,
    )

    assert result["created_requests"] == 0


# ==========================================================
# 8. Автоматическое исполнение архивирования
# ==========================================================

def create_approved_retention_request(env):

    file_object, path, content = create_test_file(
        env
    )

    policy = create_policy(env)

    lifecycle_request = create_retention_request(
        user_id=user_id(env, "steward"),
        file_object_id=file_object.id,
        policy_id=policy.id,
    )

    approve(
        env,
        lifecycle_request,
    )

    return lifecycle_request, path, content


def test_automatic_archiving_preview(
    lifecycle_env,
):

    request, path, _ = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    result = preview_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
    )

    assert result["dry_run"]

    assert result["ready_candidates"] == 1

    assert result["completed_archives"] == 0

    assert path.exists()

    db.session.refresh(request)

    assert request.status == "approved"

    assert ArchivedObject.query.count() == 0


def test_automatic_archiving_execution(
    lifecycle_env,
):

    request, path, content = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    result = run_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        dry_run=False,
    )

    assert result["completed_archives"] == 1

    assert result["failed_candidates"] == 0

    assert result["reconciliation_required"] == 0

    assert result["audit_saved"] is True

    assert not path.exists()

    archive = ArchivedObject.query.filter_by(
        request_id=request.id
    ).one()

    archive_path = (
        lifecycle_env["archive_root"]
        / archive.archive_relative_path
    )

    assert archive_path.name.endswith(".zip.enc")
    with archive_path.open('rb') as encrypted:
        assert encrypted.read(len(STREAM_MAGIC)) == STREAM_MAGIC
    assert not zipfile.is_zipfile(archive_path)

    with open_protected_archive(archive_path) as file:

        assert file.read(
            archive.archive_member_name
        ) == content


def test_automatic_archiving_overview(
    lifecycle_env,
):

    create_approved_retention_request(
        lifecycle_env
    )

    overview = get_automatic_archiving_overview(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
    )

    assert overview["total_candidates"] == 1

    assert overview["candidate_size_bytes"] > 0


def test_automatic_archiving_ignores_pending(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    policy = create_policy(lifecycle_env)

    create_retention_request(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        file_object_id=file_object.id,
        policy_id=policy.id,
    )

    result = run_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        dry_run=False,
    )

    assert result["completed_archives"] == 0

    assert path.exists()


def test_automatic_archiving_never_deletes(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action="delete",
    )

    approve(
        lifecycle_env,
        request,
    )

    result = run_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        dry_run=False,
    )

    assert result["completed_archives"] == 0

    assert path.exists()


def test_automatic_archiving_ignores_manual_request(
    lifecycle_env,
):

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action="archive",
    )

    approve(
        lifecycle_env,
        request,
    )

    result = run_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        dry_run=False,
    )

    assert result["completed_archives"] == 0

    assert path.exists()


def test_automatic_archiving_disabled_policy(
    lifecycle_env,
):

    request, path, _ = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    deactivate_retention_policy(
        user_id=user_id(
            lifecycle_env,
            "steward",
        ),
        policy_id=request.policy_id,
    )

    result = run_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        dry_run=False,
    )

    assert result["completed_archives"] == 0

    assert path.exists()


@pytest.mark.parametrize(
    "role",
    ["owner", "steward", "auditor"],
)
def test_automatic_archiving_permission(
    lifecycle_env,
    role,
):

    with pytest.raises(LifecyclePermissionError):

        run_automatic_archiving(
            user_id=user_id(
                lifecycle_env,
                role,
            ),
        )


@pytest.mark.parametrize(
    "batch_limit",
    [0, -1, 1001, True, 1.5],
)
def test_invalid_automatic_archive_batch(
    lifecycle_env,
    batch_limit,
):

    with pytest.raises(LifecycleRequestError):

        run_automatic_archiving(
            user_id=user_id(
                lifecycle_env,
                "admin",
            ),
            batch_limit=batch_limit,
        )


# ==========================================================
# 9. Безопасность файловых путей
# ==========================================================

@pytest.mark.parametrize(
    "path",
    [
        "../outside.txt",
        "../../outside.txt",
        "folder/../../outside.txt",
        "C:/Windows/system.ini",
        "/outside.txt",
        "C:\\Windows\\system.ini",
        "\\\\server\\share\\file.txt",
    ],
)
def test_unsafe_relative_path(path):

    with pytest.raises(LifecycleRequestError):

        filesystem.validate_relative_path(
            path
        )


def test_symbolic_link_is_rejected(
    lifecycle_env,
):

    outside = (
        lifecycle_env["tmp_path"]
        / "outside.txt"
    )

    outside.write_bytes(b"Protected test file")

    link = (
        lifecycle_env["source_directory"]
        / "link.txt"
    )

    try:

        link.symlink_to(outside)

    except OSError:

        pytest.skip(
            "Symbolic links are unavailable."
        )

    with pytest.raises(LifecycleRequestError):

        filesystem.validate_regular_file(
            link
        )

    assert outside.read_bytes() == (
        b"Protected test file"
    )


# ==========================================================
# 10. Разграничение полномочий
# ==========================================================

@pytest.mark.parametrize(
    "role, can_manage, can_approve, can_execute",
    [
        ("owner", False, False, False),
        ("steward", True, True, False),
        ("admin", False, False, True),
        ("auditor", False, False, False),
    ],
)
def test_role_permissions(
    lifecycle_env,
    role,
    can_manage,
    can_approve,
    can_execute,
):

    permissions = get_lifecycle_permissions(
        lifecycle_env["users"][role]
    )

    assert permissions["can_access"]

    assert permissions["can_manage_policies"] == (
        can_manage
    )

    assert permissions["can_approve_requests"] == (
        can_approve
    )

    assert permissions["can_execute_requests"] == (
        can_execute
    )


# ==========================================================
# 11. Журналирование
# ==========================================================

def test_archive_audit_log(lifecycle_env):

    request, _, _ = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    execute_archive_request(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        request_id=request.id,
    )

    audit = AuditLog.query.filter_by(
        action="lifecycle_archive_complete",
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
    ).first()

    assert audit is not None

    assert audit.status == "success"


def test_automatic_archive_batch_audit(
    lifecycle_env,
):

    create_approved_retention_request(
        lifecycle_env
    )

    result = run_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
        dry_run=False,
    )

    assert result["audit_saved"] is True

    audit = AuditLog.query.filter_by(
        action="lifecycle_automatic_archive",
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
    ).first()

    assert audit is not None

    assert audit.status == "success"


def test_preview_does_not_log_execution(
    lifecycle_env,
):

    create_approved_retention_request(
        lifecycle_env
    )

    before = AuditLog.query.filter_by(
        action="lifecycle_automatic_archive"
    ).count()

    preview_automatic_archiving(
        user_id=user_id(
            lifecycle_env,
            "admin",
        ),
    )

    after = AuditLog.query.filter_by(
        action="lifecycle_automatic_archive"
    ).count()

    assert before == after


# ==========================================================
# 12. Веб-интерфейс
# ==========================================================

@pytest.mark.parametrize(
    "url",
    [
        "/lifecycle/",
        "/lifecycle/policies",
        "/lifecycle/expiration",
        "/lifecycle/requests",
        "/lifecycle/archives",
        "/lifecycle/automation",
        "/lifecycle/automatic-archiving",
        "/lifecycle/audit",
    ],
)
def test_admin_lifecycle_pages(
    lifecycle_env,
    url,
):

    create_test_file(lifecycle_env)

    create_policy(lifecycle_env)

    client = lifecycle_env["app"].test_client()

    login_as(
        client,
        lifecycle_env,
        "admin",
    )

    response = client.get(url)

    assert response.status_code == 200, (
        f"Page {url}: "
        f"HTTP {response.status_code}"
    )


@pytest.mark.parametrize(
    "role",
    ["owner", "steward", "auditor"],
)
def test_automatic_archive_page_access(
    lifecycle_env,
    role,
):

    client = lifecycle_env["app"].test_client()

    login_as(
        client,
        lifecycle_env,
        role,
    )

    response = client.get(
        "/lifecycle/automatic-archiving"
    )

    assert response.status_code == 403


def test_anonymous_lifecycle_access(
    lifecycle_env,
):

    client = lifecycle_env["app"].test_client()

    response = client.get(
        "/lifecycle/"
    )

    assert response.status_code in (302, 303)


def test_request_detail_page(lifecycle_env):

    file_object, _, _ = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
    )

    client = lifecycle_env["app"].test_client()

    login_as(
        client,
        lifecycle_env,
        "admin",
    )

    response = client.get(
        f"/lifecycle/requests/{request.id}"
    )

    assert response.status_code == 200


def test_automatic_archive_web_preview(
    lifecycle_env,
):

    _, path, _ = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    client = lifecycle_env["app"].test_client()

    login_as(
        client,
        lifecycle_env,
        "admin",
    )

    response = client.post(
        "/lifecycle/automatic-archiving",
        data={
            "source_id": "0",
            "batch_limit": "100",
            "preview": "1",
        },
    )

    assert response.status_code == 200

    assert path.exists()

    assert ArchivedObject.query.count() == 0

    assert (
        "Результаты обработки"
        in response.get_data(as_text=True)
    )


def test_web_execution_requires_confirmation(
    lifecycle_env,
):

    request, path, _ = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    client = lifecycle_env["app"].test_client()

    login_as(
        client,
        lifecycle_env,
        "admin",
    )

    response = client.post(
        "/lifecycle/automatic-archiving",
        data={
            "source_id": "0",
            "batch_limit": "100",
            "execute": "1",
        },
    )

    assert response.status_code == 200

    assert path.exists()

    db.session.refresh(request)

    assert request.status == "approved"


# ==========================================================
# 13. CLI-команда
# ==========================================================

def test_automatic_archive_cli_registered(
    lifecycle_env,
):

    runner = lifecycle_env[
        "app"
    ].test_cli_runner()

    result = runner.invoke(
        args=[
            "automatic-archive",
            "--help",
        ]
    )

    assert result.exit_code == 0

    assert "--dry-run" in result.output

    assert "--execute" in result.output

    assert "--scheduled" in result.output


def test_automatic_archive_cli_preview(
    lifecycle_env,
):

    _, path, _ = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    runner = lifecycle_env[
        "app"
    ].test_cli_runner()

    result = runner.invoke(
        args=[
            "automatic-archive",
            "--username",
            "lifecycle_admin",
            "--dry-run",
        ],
        input=PASSWORD + "\n",
    )

    assert result.exit_code == 0, result.output

    assert path.exists()

    assert ArchivedObject.query.count() == 0


def test_cli_rejects_wrong_password(
    lifecycle_env,
):

    runner = lifecycle_env[
        "app"
    ].test_cli_runner()

    result = runner.invoke(
        args=[
            "automatic-archive",
            "--username",
            "lifecycle_admin",
            "--dry-run",
        ],
        input="WrongPassword\n",
    )

    assert result.exit_code != 0


def test_cli_rejects_non_admin(
    lifecycle_env,
):

    runner = lifecycle_env[
        "app"
    ].test_cli_runner()

    result = runner.invoke(
        args=[
            "automatic-archive",
            "--username",
            "lifecycle_owner",
            "--dry-run",
        ],
    )

    assert result.exit_code != 0


def test_cli_conflicting_modes(lifecycle_env):

    runner = lifecycle_env[
        "app"
    ].test_cli_runner()

    result = runner.invoke(
        args=[
            "automatic-archive",
            "--username",
            "lifecycle_admin",
            "--dry-run",
            "--execute",
        ],
    )

    assert result.exit_code != 0


def test_scheduled_archiving_disabled(
    lifecycle_env,
    monkeypatch,
):

    monkeypatch.setenv(
        "AUTO_ARCHIVE_SCHEDULED_ENABLED",
        "false",
    )

    runner = lifecycle_env[
        "app"
    ].test_cli_runner()

    result = runner.invoke(
        args=[
            "automatic-archive",
            "--username",
            "lifecycle_admin",
            "--scheduled",
            "--execute",
        ],
    )

    assert result.exit_code != 0

    assert (
        "отключено"
        in result.output.lower()
    )


# ==========================================================
# 14. Дополнительные проверки безопасности
# ==========================================================


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_missing_physical_file(lifecycle_env, action):
    """Исчезновение файла после согласования запроса."""

    file_object, path, _ = create_test_file(lifecycle_env)

    request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    approve(lifecycle_env, request)

    request_id = request.id

    path.unlink()

    executor = (
        execute_archive_request
        if action == "archive"
        else execute_deletion_request
    )

    try:
        executor(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request_id,
        )
    except LifecycleRequestError:
        pass

    request = refresh_request(request_id)

    assert request.status != "completed"

    assert ArchivedObject.query.filter_by(
        request_id=request_id
    ).count() == 0


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_same_size_modified_content(
    lifecycle_env,
    action,
):
    """Подмена содержимого с сохранением размера и mtime."""

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    approve(lifecycle_env, request)

    request_id = request.id

    original_stat = path.stat()

    modified_content = bytes(
        value ^ 255 for value in content
    )

    path.write_bytes(modified_content)

    os.utime(
        path,
        ns=(
            original_stat.st_atime_ns,
            original_stat.st_mtime_ns,
        ),
    )

    assert path.stat().st_size == len(content)

    executor = (
        execute_archive_request
        if action == "archive"
        else execute_deletion_request
    )

    try:
        executor(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request_id,
        )
    except LifecycleRequestError:
        pass

    assert path.exists()

    assert path.read_bytes() == modified_content

    request = refresh_request(request_id)

    assert request.status != "completed"


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_hard_link_protection(
    lifecycle_env,
    action,
):
    """Запрет обработки файлов с жёсткими ссылками."""

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    approve(lifecycle_env, request)

    request_id = request.id

    external_link = (
        lifecycle_env["tmp_path"] / "hard_link.txt"
    )

    try:
        os.link(path, external_link)
    except OSError as error:
        pytest.skip(
            f"Hard links unavailable: {error}"
        )

    assert path.stat().st_nlink >= 2

    executor = (
        execute_archive_request
        if action == "archive"
        else execute_deletion_request
    )

    try:
        executor(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request_id,
        )
    except LifecycleRequestError:
        pass

    assert path.exists()

    assert external_link.exists()

    assert path.read_bytes() == content

    assert external_link.read_bytes() == content

    request = refresh_request(request_id)

    assert request.status != "completed"


def test_deletion_cannot_execute_twice(
    lifecycle_env,
):
    """Повторное исполнение завершённого удаления."""

    file_object, path, _ = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action="delete",
    )

    approve(lifecycle_env, request)

    request_id = request.id

    execute_deletion_request(
        user_id=user_id(lifecycle_env, "admin"),
        request_id=request_id,
    )

    assert not path.exists()

    with pytest.raises(LifecycleRequestError):
        execute_deletion_request(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request_id,
        )

    request = refresh_request(request_id)

    assert request.status == "completed"

    assert AuditLog.query.filter_by(
        action="lifecycle_delete_complete",
        user_id=user_id(lifecycle_env, "admin"),
    ).count() == 1


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_rejected_request_cannot_execute(
    lifecycle_env,
    action,
):
    """Запрет исполнения отклонённого запроса."""

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    reject_request(
        user_id=user_id(lifecycle_env, "steward"),
        request_id=request.id,
        comment="Security test rejection",
    )

    executor = (
        execute_archive_request
        if action == "archive"
        else execute_deletion_request
    )

    with pytest.raises(LifecycleRequestError):
        executor(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request.id,
        )

    assert path.exists()

    assert path.read_bytes() == content


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_cancelled_request_cannot_execute(
    lifecycle_env,
    action,
):
    """Запрет исполнения отменённого запроса."""

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    cancel_request(
        user_id=user_id(lifecycle_env, "owner"),
        request_id=request.id,
        reason="Security test cancellation",
    )

    executor = (
        execute_archive_request
        if action == "archive"
        else execute_deletion_request
    )

    with pytest.raises(LifecycleRequestError):
        executor(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request.id,
        )

    assert path.exists()

    assert path.read_bytes() == content


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_inactive_admin_cannot_execute(
    lifecycle_env,
    action,
):
    """Деактивированный администратор не может выполнять операции."""

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
        action=action,
    )

    approve(lifecycle_env, request)

    admin = lifecycle_env["users"]["admin"]

    admin.is_active = False

    db.session.commit()

    executor = (
        execute_archive_request
        if action == "archive"
        else execute_deletion_request
    )

    with pytest.raises(LifecycleRequestError):
        executor(
            user_id=admin.id,
            request_id=request.id,
        )

    assert path.exists()

    assert path.read_bytes() == content


# ==========================================================
# 15. CSRF protection
# ==========================================================


@pytest.mark.parametrize(
    "token",
    [None, "invalid-csrf-token"],
)
def test_automatic_archive_csrf_protection(
    lifecycle_env,
    monkeypatch,
    token,
):
    """Запрет POST-запросов без действительного CSRF-токена."""

    request, path, content = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    request_id = request.id

    app = lifecycle_env["app"]

    client = app.test_client()

    login_as(client, lifecycle_env, "admin")

    monkeypatch.setitem(
        app.config,
        "WTF_CSRF_ENABLED",
        True,
    )

    monkeypatch.setitem(
        app.config,
        "WTF_CSRF_CHECK_DEFAULT",
        True,
    )

    data = {
        "source_id": "0",
        "batch_limit": "100",
        "execute": "1",
    }

    if token is not None:
        data["csrf_token"] = token

    response = client.post(
        "/lifecycle/automatic-archiving",
        data=data,
    )

    assert response.status_code == 400

    assert path.exists()

    assert path.read_bytes() == content

    assert ArchivedObject.query.count() == 0

    request = refresh_request(request_id)

    assert request.status == "approved"


# ==========================================================
# 16. Archive failure handling
# ==========================================================


def test_archive_creation_failure_preserves_original(
    lifecycle_env,
    monkeypatch,
):
    """Ошибка создания архива не уничтожает исходный файл."""

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(lifecycle_env, request)

    request_id = request.id

    def simulated_archive_failure(*args, **kwargs):
        raise OSError("Simulated archive creation failure")

    monkeypatch.setattr(
        archiving,
        "create_verified_archive",
        simulated_archive_failure,
    )

    try:
        execute_archive_request(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request_id,
        )
    except (LifecycleRequestError, OSError):
        pass

    assert path.exists()

    assert path.read_bytes() == content

    request = refresh_request(request_id)

    assert request.status != "completed"

    db.session.refresh(file_object)

    assert file_object.is_present

    assert AuditLog.query.filter_by(
        action="lifecycle_archive_complete",
    ).count() == 0


# ==========================================================
# 17. Automatic archiving batch limits
# ==========================================================


def test_automatic_archiving_batch_limit(
    lifecycle_env,
):
    """Пакетная обработка соблюдает заданный лимит."""

    policy = create_policy(lifecycle_env)

    requests = []

    for index in range(3):

        # Каждый файл имеет уникальное содержимое
        # и собственную контрольную сумму SHA-256.

        unique_content = (
            f"Unique FileEco batch document {index}\n"
            * 100
        ).encode("utf-8")

        file_object, path, content = create_test_file(
            lifecycle_env,
            name=f"document_{chr(97 + index)}.txt",
            content=unique_content,
        )

        request = create_retention_request(
            user_id=user_id(lifecycle_env, "steward"),
            file_object_id=file_object.id,
            policy_id=policy.id,
        )

        approve(lifecycle_env, request)

        requests.append(
            (request.id, path, content)
        )

    # Проверяем уникальность контрольных сумм.

    checksums = {
        hashlib.sha256(content).hexdigest()
        for _, _, content in requests
    }

    assert len(checksums) == 3

    # Первый запуск: архивируем только два файла.

    result = run_automatic_archiving(
        user_id=user_id(lifecycle_env, "admin"),
        dry_run=False,
        batch_limit=2,
    )

    assert result["completed_archives"] == 2

    assert result["failed_candidates"] == 0

    assert ArchivedObject.query.count() == 2

    remaining = 0

    for request_id, path, content in requests:

        request = refresh_request(request_id)

        if request.status == "approved":

            remaining += 1

            assert path.exists()

            assert path.read_bytes() == content

        else:

            assert request.status == "completed"

            assert not path.exists()

    assert remaining == 1

    # Второй запуск: архивируем оставшийся файл.

    second_result = run_automatic_archiving(
        user_id=user_id(lifecycle_env, "admin"),
        dry_run=False,
        batch_limit=2,
    )

    assert second_result["completed_archives"] == 1

    assert second_result["failed_candidates"] == 0

    assert ArchivedObject.query.count() == 3

    # Проверяем итоговое состояние всех файлов.

    for request_id, path, content in requests:

        assert not path.exists()

        assert refresh_request(
            request_id
        ).status == "completed"

        archive = ArchivedObject.query.filter_by(
            request_id=request_id
        ).one()

        assert archive.is_verified

        archive_path = (
            lifecycle_env["archive_root"]
            / archive.archive_relative_path
        )

        assert archive_path.exists()

        assert archive_path.name.endswith(".zip.enc")
        with archive_path.open('rb') as encrypted:
            assert encrypted.read(len(STREAM_MAGIC)) == STREAM_MAGIC
        assert not zipfile.is_zipfile(archive_path)

        with open_protected_archive(archive_path) as zip_file:

            assert zip_file.testzip() is None

            assert zip_file.read(
                archive.archive_member_name
            ) == content

    # Третий запуск: необработанных запросов нет.

    third_result = run_automatic_archiving(
        user_id=user_id(lifecycle_env, "admin"),
        dry_run=False,
        batch_limit=2,
    )

    assert third_result["completed_archives"] == 0

    assert third_result["failed_candidates"] == 0

    assert ArchivedObject.query.count() == 3


def test_automatic_archive_preview_preserves_files(
    lifecycle_env,
):
    """Предварительный просмотр не изменяет файлы."""

    request, path, content = (
        create_approved_retention_request(
            lifecycle_env
        )
    )

    request_id = request.id

    original_checksum = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

    original_mtime = path.stat().st_mtime_ns

    for _ in range(3):

        result = preview_automatic_archiving(
            user_id=user_id(lifecycle_env, "admin"),
        )

        assert result["dry_run"]

        assert result["completed_archives"] == 0

        assert path.exists()

        assert path.read_bytes() == content

        assert path.stat().st_mtime_ns == original_mtime

        assert hashlib.sha256(
            path.read_bytes()
        ).hexdigest() == original_checksum

        assert ArchivedObject.query.count() == 0

        assert refresh_request(
            request_id
        ).status == "approved"

def test_encryption_failure_preserves_original(
    lifecycle_env,
    monkeypatch,
):
    from app.utils.encryption import EncryptionError

    file_object, path, content = create_test_file(
        lifecycle_env
    )

    request = create_request(
        lifecycle_env,
        file_object,
    )

    approve(lifecycle_env, request)

    request_id = request.id

    def simulated_encryption_failure(*args, **kwargs):
        raise EncryptionError(
            "Simulated encryption failure"
        )

    monkeypatch.setattr(
        archiving,
        "encrypt_stream",
        simulated_encryption_failure,
    )

    try:
        execute_archive_request(
            user_id=user_id(lifecycle_env, "admin"),
            request_id=request_id,
        )
    except LifecycleRequestError:
        pass

    assert path.exists()
    assert path.read_bytes() == content

    request = refresh_request(request_id)

    assert request.status != "completed"

    db.session.refresh(file_object)

    assert file_object.is_present

    assert AuditLog.query.filter_by(
        action="lifecycle_archive_complete",
    ).count() == 0

    assert ArchivedObject.query.filter_by(
        request_id=request_id,
        status="archived",
    ).count() == 0

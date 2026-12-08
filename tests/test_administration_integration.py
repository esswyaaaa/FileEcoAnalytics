
import csv
import io

import pytest

from sqlalchemy import select

from app.extensions import db
from app.models import User, Role, AuditLog

from app.services.administration.audit import (
    action_title,
    safe_csv_cell,
)


BASE = "/administration"

NEW_PASSWORD = "NewAdminTestPassword2026!"


def get_role_id(app, name):

    with app.app_context():

        role = db.session.scalar(
            select(Role).where(Role.name == name)
        )

        assert role is not None

        return role.id


def get_user(app, username):

    with app.app_context():

        user = db.session.scalar(
            select(User).where(
                User.username == username
            )
        )

        if user is None:
            return None

        return {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role.name,
            "is_active": user.is_active,
        }


def user_data(app, **overrides):

    data = {
        "username": "administration_demo",
        "full_name": "Тестовый пользователь",
        "email": "administration_demo@example.com",
        "role_id": get_role_id(app, "owner"),
        "password": NEW_PASSWORD,
        "confirm_password": NEW_PASSWORD,
    }

    data.update(overrides)

    return data


def create_demo_user(app, client):

    response = client.post(
        f"{BASE}/users/create",
        data=user_data(app),
    )

    assert response.status_code == 302

    user = get_user(app, "administration_demo")

    assert user is not None

    return user["id"]


def count_events(app, action):

    with app.app_context():

        records = db.session.scalars(
            select(AuditLog).where(
                AuditLog.action == action
            )
        ).all()

        return len(records)


@pytest.mark.parametrize(
    "endpoint",
    [
        "/",
        "/users",
        "/users/create",
        "/roles",
        "/audit",
    ],
)
def test_admin_pages(
    app,
    client,
    admin_id,
    login_as,
    endpoint,
):

    login_as(admin_id)

    response = client.get(BASE + endpoint)

    assert response.status_code == 200


@pytest.mark.parametrize(
    "endpoint",
    [
        "/",
        "/users",
        "/users/create",
        "/roles",
        "/audit",
    ],
)
def test_anonymous_access(client, endpoint):

    response = client.get(BASE + endpoint)

    assert response.status_code == 302


@pytest.mark.parametrize(
    "role_fixture",
    ["owner_id", "steward_id"],
)
@pytest.mark.parametrize(
    "endpoint",
    [
        "/",
        "/users",
        "/users/create",
        "/roles",
        "/audit",
    ],
)
def test_restricted_access(
    client,
    login_as,
    request,
    role_fixture,
    endpoint,
):

    user_id = request.getfixturevalue(role_fixture)

    login_as(user_id)

    response = client.get(BASE + endpoint)

    assert response.status_code == 403


def test_auditor_can_read_audit(
    client,
    auditor_id,
    login_as,
):

    login_as(auditor_id)

    response = client.get(f"{BASE}/audit")

    assert response.status_code == 200


@pytest.mark.parametrize(
    "endpoint",
    [
        "/",
        "/users",
        "/users/create",
        "/roles",
    ],
)
def test_auditor_cannot_manage_users(
    client,
    auditor_id,
    login_as,
    endpoint,
):

    login_as(auditor_id)

    response = client.get(BASE + endpoint)

    assert response.status_code == 403


@pytest.mark.parametrize(
    "role_fixture",
    ["owner_id", "steward_id", "auditor_id"],
)
def test_non_admin_cannot_create_user(
    app,
    client,
    login_as,
    request,
    role_fixture,
):

    login_as(
        request.getfixturevalue(role_fixture)
    )

    response = client.post(
        f"{BASE}/users/create",
        data=user_data(app),
    )

    assert response.status_code == 403

    assert get_user(
        app,
        "administration_demo",
    ) is None


def test_admin_creates_user(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    user_id = create_demo_user(app, client)

    user = get_user(
        app,
        "administration_demo",
    )

    assert user["id"] == user_id
    assert user["role"] == "owner"
    assert user["is_active"] is True

    assert count_events(app, "user_create") == 1

    with app.app_context():

        record = db.session.get(User, user_id)

        assert record.check_password(NEW_PASSWORD)
        assert record.password_hash != NEW_PASSWORD


def test_duplicate_username(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    create_demo_user(app, client)

    response = client.post(
        f"{BASE}/users/create",
        data=user_data(
            app,
            email="another_demo@example.com",
        ),
    )

    assert response.status_code in (200, 409)

    assert count_events(app, "user_create") == 1


def test_duplicate_email(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    create_demo_user(app, client)

    response = client.post(
        f"{BASE}/users/create",
        data=user_data(
            app,
            username="another_demo",
        ),
    )

    assert response.status_code in (200, 409)

    assert get_user(app, "another_demo") is None


@pytest.mark.parametrize(
    "password,confirmation",
    [
        ("short", "short"),
        (NEW_PASSWORD, "DifferentPassword2026!"),
        ("a" * 129, "a" * 129),
    ],
)
def test_invalid_password(
    app,
    client,
    admin_id,
    login_as,
    password,
    confirmation,
):

    login_as(admin_id)

    response = client.post(
        f"{BASE}/users/create",
        data=user_data(
            app,
            password=password,
            confirm_password=confirmation,
        ),
    )

    assert response.status_code == 200

    assert get_user(
        app,
        "administration_demo",
    ) is None


def test_edit_user_and_change_role(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    user_id = create_demo_user(app, client)

    response = client.post(
        f"{BASE}/users/{user_id}/edit",
        data={
            "username": "administration_demo",
            "full_name": "Обновлённое имя",
            "email": "updated_demo@example.com",
            "role_id": get_role_id(app, "steward"),
        },
    )

    assert response.status_code == 302

    user = get_user(
        app,
        "administration_demo",
    )

    assert user["role"] == "steward"
    assert user["full_name"] == "Обновлённое имя"

    assert count_events(
        app,
        "user_role_change",
    ) >= 1


def test_block_and_activate_user(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    user_id = create_demo_user(app, client)

    response = client.post(
        f"{BASE}/users/{user_id}/status",
        data={
            "status": "inactive",
            "confirmed": "y",
        },
    )

    assert response.status_code == 302

    assert get_user(
        app,
        "administration_demo",
    )["is_active"] is False

    response = client.post(
        f"{BASE}/users/{user_id}/status",
        data={
            "status": "active",
            "confirmed": "y",
        },
    )

    assert response.status_code == 302

    assert get_user(
        app,
        "administration_demo",
    )["is_active"] is True

    assert count_events(
        app,
        "user_deactivate",
    ) == 1

    assert count_events(
        app,
        "user_activate",
    ) == 1


def test_status_change_requires_confirmation(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    user_id = create_demo_user(app, client)

    response = client.post(
        f"{BASE}/users/{user_id}/status",
        data={"status": "inactive"},
    )

    assert response.status_code == 400

    assert get_user(
        app,
        "administration_demo",
    )["is_active"] is True


def test_admin_cannot_block_own_account(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    response = client.post(
        f"{BASE}/users/{admin_id}/status",
        data={
            "status": "inactive",
            "confirmed": "y",
        },
    )

    assert response.status_code in (400, 403, 409)

    with app.app_context():

        admin = db.session.get(User, admin_id)

        assert admin.is_active is True


def test_unknown_user_returns_404(
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    response = client.get(
        f"{BASE}/users/999999"
    )

    assert response.status_code == 404


def test_user_search(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    create_demo_user(app, client)

    response = client.get(
        f"{BASE}/users",
        query_string={
            "search": "administration_demo",
        },
    )

    assert response.status_code == 200

    assert "administration_demo" in (
        response.get_data(as_text=True)
    )


def test_audit_filter(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    create_demo_user(app, client)

    response = client.get(
        f"{BASE}/audit",
        query_string={
            "action": "user_create",
            "status": "success",
        },
    )

    assert response.status_code == 200

    assert "Создание пользователя" in (
        response.get_data(as_text=True)
    )


def test_invalid_audit_dates(
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    response = client.get(
        f"{BASE}/audit",
        query_string={
            "date_from": "2026-12-31",
            "date_to": "2026-01-01",
        },
    )

    assert response.status_code == 400


def test_minimum_audit_date(
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    response = client.get(
        f"{BASE}/audit",
        query_string={
            "date_from": "0001-01-01",
        },
    )

    assert response.status_code == 400


def test_unknown_audit_record(
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    response = client.get(
        f"{BASE}/audit/999999"
    )

    assert response.status_code == 404


def test_audit_export(
    app,
    client,
    admin_id,
    login_as,
):

    login_as(admin_id)

    create_demo_user(app, client)

    response = client.post(
        f"{BASE}/audit/export"
    )

    assert response.status_code == 200
    assert response.mimetype == "text/csv"

    assert "attachment" in (
        response.headers["Content-Disposition"]
    )

    assert response.data.startswith(
        b"\xef\xbb\xbf"
    )

    rows = list(
        csv.reader(
            io.StringIO(
                response.data.decode("utf-8-sig")
            ),
            delimiter=";",
        )
    )

    assert rows[0][0] == "ID"

    assert any(
        "user_create" in row
        for row in rows[1:]
    )

    assert count_events(app, "audit_export") == 1


def test_auditor_can_export(
    client,
    auditor_id,
    login_as,
):

    login_as(auditor_id)

    response = client.post(
        f"{BASE}/audit/export"
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "role_fixture",
    ["owner_id", "steward_id"],
)
def test_export_access_denied(
    client,
    login_as,
    request,
    role_fixture,
):

    login_as(
        request.getfixturevalue(role_fixture)
    )

    response = client.post(
        f"{BASE}/audit/export"
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+1+1",
        "-1+1",
        "@SUM(A1)",
        "\t=1+1",
        "\r=1+1",
        "  =1+1",
    ],
)
def test_csv_formula_protection(value):

    assert safe_csv_cell(value).startswith("'")


@pytest.mark.parametrize(
    "value",
    [
        "Обычный текст",
        "user_create",
        "123",
        "",
    ],
)
def test_csv_normal_values(value):

    assert safe_csv_cell(value) == value


@pytest.mark.parametrize(
    "code,title",
    [
        (
            "inventory_scan",
            "Инвентаризация файловой системы",
        ),
        (
            "comprehensive_analysis",
            "Комплексный анализ данных",
        ),
        (
            "source_create",
            "Создание источника данных",
        ),
        (
            "ecology_report_create",
            "Расчёт стоимости и энергопотребления",
        ),
        (
            "auth_login_failed",
            "Неудачная попытка входа",
        ),
    ],
)
def test_russian_operation_titles(code, title):

    assert action_title(code) == title

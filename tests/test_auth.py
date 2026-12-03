
import pytest

from app.models import User


def test_protected_page(client):
    """Защита главной страницы."""

    response = client.get("/")

    assert response.status_code == 302
    assert "/login" in response.location


def test_registration(app, client, registration_data):
    """Успешная регистрация и назначение роли."""

    response = client.post(
        "/register",
        data=registration_data,
        follow_redirects=True
    )

    assert response.status_code == 200
    assert "Регистрация успешно завершена" in (
        response.get_data(as_text=True)
    )

    with app.app_context():
        user = User.query.filter_by(
            username="new_user"
        ).one()

        assert user.role.name == "owner"
        assert user.is_active
        assert user.last_login_at is None

        assert user.password_hash != (
            registration_data["password"]
        )

        assert user.password_hash.startswith("scrypt:")
        assert len(user.password_hash.split("$")[1]) == 16

        assert user.check_password(
            registration_data["password"]
        )


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("full_name", "", "Введите полное имя."),
        ("username", "", "Введите логин."),
        ("username", "a", "Логин должен содержать"),
        ("username", "user@!", "Логин может содержать"),
        ("email", "incorrect-email", "Введите корректный email."),
        ("password", "123", "Пароль должен содержать"),
        ("confirm_password", "different", "Пароли не совпадают."),
    ]
)
def test_invalid_registration(
    app, client, registration_data, field, value, message
):
    """Отклонение некорректных данных."""

    registration_data[field] = value

    response = client.post(
        "/register",
        data=registration_data
    )

    assert response.status_code == 200
    assert message in response.get_data(as_text=True)

    with app.app_context():
        assert User.query.count() == 1


@pytest.mark.parametrize(
    "field,value,message",
    [
        (
            "username",
            "existing_user",
            "Этот логин уже используется."
        ),
        (
            "username",
            "EXISTING_USER",
            "Этот логин уже используется."
        ),
        (
            "email",
            "existing@example.com",
            "Этот email уже используется."
        ),
        (
            "email",
            "EXISTING@EXAMPLE.COM",
            "Этот email уже используется."
        ),
    ]
)
def test_duplicate_registration(
    app, client, registration_data, field, value, message
):
    """Защита от дублирования пользователей."""

    registration_data[field] = value

    response = client.post(
        "/register",
        data=registration_data
    )

    assert response.status_code == 200
    assert message in response.get_data(as_text=True)

    with app.app_context():
        assert User.query.count() == 1


def test_wrong_password(client):
    """Вход с неправильным паролем."""

    response = client.post(
        "/login",
        data={
            "username": "existing_user",
            "password": "wrong_password"
        }
    )

    assert response.status_code == 200
    assert "Неверный логин или пароль" in (
        response.get_data(as_text=True)
    )

    assert client.get("/").status_code == 302


def test_login_logout(app, client):
    """Вход, пользовательская сессия и выход."""

    response = client.post(
        "/login",
        data={
            "username": "existing_user",
            "password": "TestPassword2026!"
        },
        follow_redirects=True
    )

    assert response.status_code == 200
    assert "Вы успешно авторизованы" in (
        response.get_data(as_text=True)
    )

    assert client.get("/").status_code == 200

    with app.app_context():
        user = User.query.filter_by(
            username="existing_user"
        ).one()

        assert user.last_login_at is not None

    response = client.post("/logout")

    assert response.status_code == 302
    assert client.get("/").status_code == 302


def test_password_salt():
    """Проверка индивидуальной соли паролей."""

    first_user = User()
    second_user = User()

    password = "SamePassword2026!"

    first_user.set_password(password)
    second_user.set_password(password)

    assert first_user.password_hash != (
        second_user.password_hash
    )

    assert first_user.check_password(password)
    assert second_user.check_password(password)


def test_csrf_protection(app, client):
    """Проверка CSRF-защиты."""

    app.config["WTF_CSRF_ENABLED"] = True

    for path in ["/login", "/register", "/logout"]:
        response = client.post(path)

        assert response.status_code == 400
        assert "Ошибка безопасности запроса" in (
            response.get_data(as_text=True)
        )

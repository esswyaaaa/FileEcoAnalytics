
import pytest

from app import create_app
from app.extensions import db
from app.models import Role, User
from app.commands import DEFAULT_ROLES


@pytest.fixture
def app(tmp_path):
    """Создание изолированной тестовой среды."""

    database_path = tmp_path / "test_fileeco.db"

    app = create_app({
        "TESTING": True,
        "DEBUG": False,
        "SECRET_KEY": "test-secret-key",
        "SQLALCHEMY_DATABASE_URI": (
            f"sqlite:///{database_path.as_posix()}"
        ),
        "WTF_CSRF_ENABLED": False,
        "PROPAGATE_EXCEPTIONS": False,
    })

    with app.app_context():
        db.create_all()

        for role_data in DEFAULT_ROLES:
            db.session.add(Role(**role_data))

        db.session.commit()

        owner_role = Role.query.filter_by(
            name="owner"
        ).one()

        user = User(
            username="existing_user",
            email="existing@example.com",
            full_name="Тестовый пользователь",
            role=owner_role,
            is_active=True
        )

        user.set_password("TestPassword2026!")

        db.session.add(user)
        db.session.commit()

    yield app

    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    app.extensions["mongo_client"].close()


@pytest.fixture
def client(app):
    """Создание тестового HTTP-клиента."""

    return app.test_client()


@pytest.fixture
def registration_data():
    """Корректные данные для регистрации."""

    return {
        "full_name": "Новый пользователь",
        "username": "new_user",
        "email": "new@example.com",
        "password": "TestPassword2026!",
        "confirm_password": "TestPassword2026!"
    }

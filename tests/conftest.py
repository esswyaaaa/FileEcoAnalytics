
"""Общая конфигурация автоматических тестов FileEco Analytics."""

from uuid import uuid4

import pytest

from cryptography.fernet import Fernet

from flask import url_for

from app import create_app
from app.extensions import db
from app.models import Role, User
from app.commands import DEFAULT_ROLES


# ==================================================
# Константы тестовой среды
# ==================================================

TEST_PASSWORD = "TestPassword2026!"

TEST_ENCRYPTION_KEY = (
    Fernet.generate_key().decode("ascii")
)

TEST_MONGO_PREFIX = "fileeco_test_"


# ==================================================
# Изолированное приложение
# ==================================================

@pytest.fixture
def app(tmp_path):
    """Создание изолированной тестовой среды."""

    database_path = tmp_path / "test_fileeco.db"
    benchmark_path = tmp_path / "benchmark_data"
    backup_path = tmp_path / "backups"
    archive_path = tmp_path / "archives"

    mongo_database_name = (
        f"{TEST_MONGO_PREFIX}{uuid4().hex}"
    )

    app = create_app({
        "TESTING": True,
        "DEBUG": False,
        "SECRET_KEY": "test-secret-key",
        "ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,

        "SQLALCHEMY_DATABASE_URI": (
            f"sqlite:///{database_path.as_posix()}"
        ),

        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "WTF_CSRF_ENABLED": False,
        "PROPAGATE_EXCEPTIONS": False,

        # Изолированная база MongoDB.

        "MONGO_URI": "mongodb://127.0.0.1:27017/",
        "MONGO_DB_NAME": mongo_database_name,

        # Изолированные рабочие директории.

        "BENCHMARK_DIR": benchmark_path,
        "BACKUP_DIR": backup_path,
        "ARCHIVE_DIR": archive_path,

        # Параметры небольших тестовых экспериментов.

        "BENCHMARK_DEFAULT_FILE_COUNTS": (
            10,
            20,
            50
        ),

        "BENCHMARK_DEFAULT_FILE_SIZE": 1024,
        "BENCHMARK_DEFAULT_REPETITIONS": 3,

        "BENCHMARK_MIN_FILE_COUNT": 10,
        "BENCHMARK_MAX_FILE_COUNT": 1000,
        "BENCHMARK_MAX_DATASETS": 10,

        "BENCHMARK_MIN_FILE_SIZE": 1024,
        "BENCHMARK_MAX_FILE_SIZE": 1024 * 1024,

        "BENCHMARK_MIN_REPETITIONS": 3,
        "BENCHMARK_MAX_REPETITIONS": 20,

        "BENCHMARK_MAX_DATASET_BYTES": (
            16 * 1024 * 1024
        ),

        "BENCHMARK_MIN_FREE_SPACE_BYTES": (
            16 * 1024 * 1024
        ),

        "BENCHMARK_MAX_MEASUREMENTS": 1400,
        "BENCHMARK_HISTORY_PAGE_SIZE": 20,
        "BENCHMARK_METHODOLOGY_VERSION": "1.0"
    })

    mongo_client = app.extensions["mongo_client"]

    try:

        with app.app_context():

            db.create_all()

            # Создание стандартных ролей.

            for role_data in DEFAULT_ROLES:

                db.session.add(
                    Role(**role_data)
                )

            db.session.commit()

            # Существующий пользователь.
            # Сохраняется для совместимости
            # с ранее написанными тестами.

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

            user.set_password(TEST_PASSWORD)

            db.session.add(user)
            db.session.commit()

        yield app

    finally:

        try:

            with app.app_context():

                db.session.remove()
                db.drop_all()
                db.engine.dispose()

        finally:

            try:

                # Защита от случайного удаления
                # рабочей базы данных MongoDB.

                actual_database_name = (
                    app.extensions["mongo_db"].name
                )

                if (
                    actual_database_name
                    != mongo_database_name
                ):

                    raise RuntimeError(
                        "Имя тестовой базы MongoDB "
                        "не соответствует ожидаемому."
                    )

                if not actual_database_name.startswith(
                    TEST_MONGO_PREFIX
                ):

                    raise RuntimeError(
                        "Удаление нетестовой базы "
                        "MongoDB запрещено."
                    )

                mongo_client.drop_database(
                    actual_database_name
                )

            finally:

                mongo_client.close()


# ==================================================
# HTTP-клиент
# ==================================================

@pytest.fixture
def client(app):
    """Создание тестового HTTP-клиента."""

    return app.test_client()


# ==================================================
# Данные регистрации
# ==================================================

@pytest.fixture
def registration_data():
    """Корректные данные для регистрации."""

    return {
        "full_name": "Новый пользователь",
        "username": "new_user",
        "email": "new@example.com",
        "password": TEST_PASSWORD,
        "confirm_password": TEST_PASSWORD
    }


# ==================================================
# Контекст приложения
# ==================================================

@pytest.fixture
def app_context(app):
    """Активный контекст Flask."""

    with app.app_context():

        yield app


# ==================================================
# Фабрика тестовых пользователей
# ==================================================

@pytest.fixture
def user_factory(app):
    """Создаёт пользователей с заданными ролями."""

    def create_user(
        role_name="owner",
        username=None,
        is_active=True
    ):

        if username is None:

            username = (
                f"test_{role_name}_{uuid4().hex[:8]}"
            )

        with app.app_context():

            role = Role.query.filter_by(
                name=role_name
            ).one()

            user = User(
                username=username,
                email=f"{username}@example.com",
                full_name=(
                    f"Тестовый пользователь {role_name}"
                ),
                role=role,
                is_active=is_active
            )

            user.set_password(TEST_PASSWORD)

            db.session.add(user)
            db.session.commit()

            user_id = user.id

        return user_id

    return create_user


# ==================================================
# Пользователи различных ролей
# ==================================================

@pytest.fixture
def owner_id(app):
    """Идентификатор существующего владельца."""

    with app.app_context():

        user = User.query.filter_by(
            username="existing_user"
        ).one()

        return user.id


@pytest.fixture
def another_owner_id(user_factory):
    """Другой владелец данных."""

    return user_factory(
        role_name="owner",
        username="another_owner"
    )


@pytest.fixture
def steward_id(user_factory):
    """Тестовый дата-стюард."""

    return user_factory(
        role_name="steward",
        username="experiment_steward"
    )


@pytest.fixture
def admin_id(user_factory):
    """Тестовый администратор."""

    return user_factory(
        role_name="admin",
        username="experiment_admin"
    )


@pytest.fixture
def auditor_id(user_factory):
    """Тестовый аудитор."""

    return user_factory(
        role_name="auditor",
        username="experiment_auditor"
    )


@pytest.fixture
def inactive_user_id(user_factory):
    """Неактивный пользователь."""

    return user_factory(
        role_name="owner",
        username="inactive_experiment_user",
        is_active=False
    )


# ==================================================
# Авторизация тестовых пользователей
# ==================================================

@pytest.fixture
def login_as(app, client):
    """Выполняет вход через реальный маршрут авторизации."""

    def login(user_id):

        with app.app_context():

            user = db.session.get(
                User,
                user_id
            )

            if user is None:

                raise ValueError(
                    "Тестовый пользователь не найден."
                )

            username = user.username

        # Получаем фактический URL маршрута.
        # Не используем жёстко заданный адрес.

        with app.test_request_context():

            login_url = url_for("auth.login")

        # Выполняем вход через настоящий
        # механизм авторизации приложения.

        response = client.post(
            login_url,
            data={
                "username": username,
                "password": TEST_PASSWORD
            },
            follow_redirects=True
        )

        assert response.status_code == 200, (
            "Ошибка HTTP при авторизации "
            f"пользователя {username}: "
            f"{response.status_code}"
        )

        # Проверяем, что пользователь действительно
        # авторизован и его идентификатор сохранён
        # в сессии Flask-Login.

        with client.session_transaction() as session:

            authenticated_user_id = session.get(
                "_user_id"
            )

            assert authenticated_user_id == str(user_id), (
                "Не удалось авторизовать "
                f"тестового пользователя {username}. "
                f"Ожидаемый ID: {user_id}. "
                f"Фактический ID: "
                f"{authenticated_user_id}."
            )

        return response

    return login


# ==================================================
# Тестовая база MongoDB
# ==================================================

@pytest.fixture
def experiment_mongo(app):
    """Предоставляет изолированную базу MongoDB."""

    mongo_client = app.extensions[
        "mongo_client"
    ]

    mongo_database = app.extensions[
        "mongo_db"
    ]

    if not mongo_database.name.startswith(
        TEST_MONGO_PREFIX
    ):

        raise RuntimeError(
            "Использование рабочей базы "
            "MongoDB в тестах запрещено."
        )

    mongo_client.admin.command("ping")

    return mongo_database


# ==================================================
# Параметры тестового эксперимента
# ==================================================

@pytest.fixture
def experiment_parameters():
    """Небольшой эксперимент со всеми операциями."""

    from app.services.experiments.runner import (
        ExperimentParameters
    )

    from app.services.experiments.constants import (
        DEFAULT_OPERATIONS
    )

    return ExperimentParameters(
        file_counts=(10, 20),
        file_size_bytes=1024,
        repetitions=3,
        operations=DEFAULT_OPERATIONS,
        seed=2026
    )


# ==================================================
# Выполненный эксперимент
# ==================================================

@pytest.fixture
def completed_experiment_result(
    app_context,
    experiment_parameters
):
    """Выполняет небольшой реальный эксперимент."""

    from app.services.experiments.runner import (
        run_experiment
    )

    return run_experiment(
        parameters=experiment_parameters
    )


# ==================================================
# Рассчитанная статистика
# ==================================================

@pytest.fixture
def completed_experiment_statistics(
    completed_experiment_result
):
    """Рассчитывает статистику реальных измерений."""

    from app.services.experiments.statistics import (
        process_experiment_statistics
    )

    return process_experiment_statistics(
        completed_experiment_result
    )


# ==================================================
# Сохранённый эксперимент
# ==================================================

@pytest.fixture
def saved_experiment(
    app_context,
    experiment_mongo,
    owner_id,
    experiment_parameters
):
    """
    Выполняет и сохраняет эксперимент
    через существующий сервисный слой.
    """

    from app.services.experiments.service import (
        register_experiment,
        execute_experiment
    )

    experiment = register_experiment(
        user_id=owner_id,
        parameters=experiment_parameters,
        title="Тестовое исследование"
    )

    return execute_experiment(
        user_id=owner_id,
        experiment_id=experiment[
            "experiment_id"
        ],
        parameters=experiment_parameters
    )

from pathlib import Path

from flask import Flask
from sqlalchemy import event

from config import Config

from app.extensions import (
    db,
    login_manager,
    migrate,
    csrf,
)

from app.mongo import init_mongo

from app.utils.datetime_utils import (
    register_datetime_filters,
)

from app.utils.encryption import (
    validate_encryption_key,
)

from app.utils.security import (
    register_security_headers,
)

from app.services.login_security import (
    init_login_security,
)

import mimetypes

# Ensure correct JavaScript MIME types on Windows.
mimetypes.add_type("text/javascript", ".js", strict=True)
mimetypes.add_type("text/javascript", ".mjs", strict=True)


def create_app(test_config=None):
    """Создание и настройка Flask-приложения."""

    app = Flask(__name__)

    app.config.from_object(Config)

    if test_config is not None:

        app.config.update(
            test_config
        )

    if not app.config["SECRET_KEY"]:

        raise RuntimeError(
            "Не задан SECRET_KEY в файле .env"
        )

    if not app.config["ENCRYPTION_KEY"]:

        raise RuntimeError(
            "Не задан ENCRYPTION_KEY в файле .env"
        )

    validate_encryption_key(
        app.config["ENCRYPTION_KEY"]
    )

    Path(
        app.instance_path
    ).mkdir(
        parents=True,
        exist_ok=True,
    )

    # Инициализация расширений Flask.

    db.init_app(app)

    migrate.init_app(
        app,
        db,
    )

    login_manager.init_app(app)

    csrf.init_app(app)

    # Включение поддержки внешних ключей SQLite.

    with app.app_context():

        if db.engine.dialect.name == "sqlite":

            @event.listens_for(
                db.engine,
                "connect",
            )
            def enable_foreign_keys(
                dbapi_connection,
                connection_record,
            ):

                cursor = dbapi_connection.cursor()

                cursor.execute(
                    "PRAGMA foreign_keys=ON"
                )

                cursor.close()

    # Подключение моделей базы данных.

    from app import models

    # Инициализация MongoDB.

    init_mongo(app)

    # Регистрация фильтров даты и времени.

    register_datetime_filters(app)

    # Импорт Blueprint.

    from app.routes.main import main_bp

    from app.routes.auth import auth_bp

    from app.routes.inventory import inventory_bp

    from app.routes.objects import objects_bp

    from app.routes.analytics import analytics_bp

    from app.routes.experiments import experiments_bp

    from app.routes.lifecycle import lifecycle_bp

    from app.routes.backups import backups_bp

    from app.routes.ecology import ecology_bp

    # Регистрация Blueprint.

    app.register_blueprint(main_bp)

    app.register_blueprint(auth_bp)

    app.register_blueprint(inventory_bp)

    app.register_blueprint(objects_bp)

    app.register_blueprint(analytics_bp)

    app.register_blueprint(experiments_bp)

    app.register_blueprint(lifecycle_bp)

    app.register_blueprint(backups_bp)

    app.register_blueprint(ecology_bp)

    from app.routes.administration import administration_bp
    app.register_blueprint(administration_bp)

    # Регистрация команд Flask CLI.

    from app.commands import register_commands

    register_commands(app)

    # Регистрация обработчиков ошибок.

    from app.errors import register_error_handlers

    register_error_handlers(app)

    # Регистрация защитных HTTP-заголовков.

    register_security_headers(app)

    # Инициализация защиты от перебора паролей.

    init_login_security(app)

    return app
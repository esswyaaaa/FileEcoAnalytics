
from pathlib import Path

from flask import Flask

from config import Config
from app.extensions import (
    db,
    login_manager,
    migrate,
    csrf
)
from app.mongo import init_mongo


def create_app():
    """Создание и настройка приложения Flask."""

    app = Flask(__name__)
    app.config.from_object(Config)

    if not app.config["SECRET_KEY"]:
        raise RuntimeError(
            "Не задан SECRET_KEY в файле .env"
        )

    if not app.config["ENCRYPTION_KEY"]:
        raise RuntimeError(
            "Не задан ENCRYPTION_KEY в файле .env"
        )

    Path(app.instance_path).mkdir(
        parents=True,
        exist_ok=True
    )

    # Инициализация расширений Flask
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    # Инициализация MongoDB
    init_mongo(app)

    # Регистрация маршрутов
    from app.routes.main import main_bp

    app.register_blueprint(main_bp)

    return app

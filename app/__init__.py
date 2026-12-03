
from flask import Flask

from config import Config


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

    from app.routes.main import main_bp

    app.register_blueprint(main_bp)

    return app

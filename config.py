
import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


class Config:
    """Основная конфигурация приложения."""

    # Секретные ключи
    SECRET_KEY = os.getenv("SECRET_KEY")
    ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")

    # Настройки SQLite
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "sqlite:///fileeco.db"
    )

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Настройки MongoDB
    MONGO_URI = os.getenv(
        "MONGO_URI",
        "mongodb://127.0.0.1:27017/"
    )

    MONGO_DB_NAME = os.getenv(
        "MONGO_DB_NAME",
        "fileeco_analytics"
    )

    # Режим отладки
    DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"

    # Безопасность пользовательских сессий
    SESSION_COOKIE_NAME = "fileeco_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False

    # Безопасность постоянной авторизации
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = False

    # Защита форм от CSRF
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Максимальный размер входящего запроса (16 МБ)
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024

    # Рабочие каталоги приложения
    BENCHMARK_DIR = BASE_DIR / "benchmark_data"
    BACKUP_DIR = BASE_DIR / "backups"
    ARCHIVE_DIR = BASE_DIR / "archives"

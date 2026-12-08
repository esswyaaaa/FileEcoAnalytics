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
    SESSION_COOKIE_SECURE = (
        os.getenv("COOKIE_SECURE", "0") == "1"
    )

    # Безопасность постоянной авторизации
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE

    # Защита форм от CSRF
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600
    # Защита от перебора паролей
    LOGIN_RATE_LIMIT_ENABLED = True

    # Максимальное количество неудачных попыток
    # для комбинации IP-адреса и логина
    LOGIN_MAX_FAILED_ATTEMPTS = 5

    # Общий лимит неудачных попыток с одного IP
    LOGIN_MAX_IP_ATTEMPTS = 30

    # Период ограничения в секундах
    LOGIN_RATE_LIMIT_WINDOW = 15 * 60
    # Максимальный размер входящего запроса (16 МиБ)
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024

    # Рабочие каталоги приложения
    BENCHMARK_DIR = BASE_DIR / "benchmark_data"
    BACKUP_DIR = BASE_DIR / "backups"
    ARCHIVE_DIR = BASE_DIR / "archives"

    # ==================================================
    # Исследовательский модуль
    # ==================================================

    # Количество файлов в исследуемых наборах
    BENCHMARK_DEFAULT_FILE_COUNTS = (
        100,
        500,
        1000,
        5000,
        10000
    )

    BENCHMARK_MIN_FILE_COUNT = 10
    BENCHMARK_MAX_FILE_COUNT = 50000

    # Максимальное количество наборов
    BENCHMARK_MAX_DATASETS = 10

    # Размер одного файла в байтах
    BENCHMARK_DEFAULT_FILE_SIZE = 4 * 1024

    BENCHMARK_MIN_FILE_SIZE = 1024
    BENCHMARK_MAX_FILE_SIZE = 1024 * 1024

    # Количество повторений эксперимента
    BENCHMARK_DEFAULT_REPETITIONS = 5

    BENCHMARK_MIN_REPETITIONS = 3
    BENCHMARK_MAX_REPETITIONS = 20

    # Максимальный логический объём одного набора
    BENCHMARK_MAX_DATASET_BYTES = 512 * 1024 * 1024

    # Минимальный резерв свободного места
    BENCHMARK_MIN_FREE_SPACE_BYTES = 1024 * 1024 * 1024

    # Максимальное количество измерений
    # в рамках одного эксперимента
    BENCHMARK_MAX_MEASUREMENTS = 1400

    # Коллекции исследовательского модуля
    BENCHMARK_EXPERIMENTS_COLLECTION = "experiments"
    BENCHMARK_MEASUREMENTS_COLLECTION = "measurements"

    # Количество экспериментов на странице истории
    BENCHMARK_HISTORY_PAGE_SIZE = 20

    # Версия методики проведения экспериментов
    BENCHMARK_METHODOLOGY_VERSION = "1.0"
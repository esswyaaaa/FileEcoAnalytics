
from flask import current_app
from pymongo import MongoClient


def init_mongo(app):
    """Инициализация подключения к MongoDB."""

    client = MongoClient(
        app.config["MONGO_URI"],
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000
    )

    app.extensions["mongo_client"] = client

    app.extensions["mongo_db"] = client[
        app.config["MONGO_DB_NAME"]
    ]


def get_mongo_db():
    """Получение экземпляра базы данных MongoDB."""

    return current_app.extensions["mongo_db"]


def check_mongo_connection():
    """Проверка доступности сервера MongoDB."""

    client = current_app.extensions["mongo_client"]

    return client.admin.command("ping")["ok"] == 1

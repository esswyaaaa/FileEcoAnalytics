"""Криптографическая защита данных FileEco Analytics."""

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app


class EncryptionError(RuntimeError):
    """Ошибка шифрования или расшифровки данных."""


def validate_encryption_key(key):
    """Проверка корректности ключа Fernet."""

    try:
        Fernet(key)

    except (ValueError, TypeError) as error:

        raise EncryptionError(
            "Некорректный ключ шифрования."
        ) from error


def get_cipher():
    """Получение криптографического объекта."""

    key = current_app.config.get(
        "ENCRYPTION_KEY"
    )

    validate_encryption_key(key)

    return Fernet(key)


def encrypt_bytes(data):
    """Шифрование небольшого блока бинарных данных."""

    if not isinstance(data, bytes):

        raise EncryptionError(
            "Для шифрования требуются бинарные данные."
        )

    return get_cipher().encrypt(data)


def decrypt_bytes(data):
    """Расшифровка и проверка подлинности данных."""

    if not isinstance(data, bytes):

        raise EncryptionError(
            "Для расшифровки требуются бинарные данные."
        )

    try:

        return get_cipher().decrypt(data)

    except InvalidToken as error:

        raise EncryptionError(
            "Данные повреждены или использован "
            "неверный ключ шифрования."
        ) from error

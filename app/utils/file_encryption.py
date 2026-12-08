"""Безопасное шифрование физических файлов."""

import os

from pathlib import Path

from app.utils.encryption import (
    EncryptionError,
    encrypt_bytes,
    decrypt_bytes,
)


MAX_ENCRYPTION_FILE_BYTES = 64 * 1024 * 1024

ENCRYPTED_FILE_MAGIC = b"FILEECO-ENC-V1\n"

MAX_ENCRYPTED_FILE_BYTES = (
    2 * MAX_ENCRYPTION_FILE_BYTES + 1024
)


def read_limited_file(path, limit):
    """Чтение файла с ограничением размера."""

    path = Path(path)

    with path.open("rb") as stream:
        data = stream.read(limit + 1)

    if len(data) > limit:
        raise EncryptionError(
            "Превышен допустимый размер файла."
        )

    return data


def write_new_file(path, data):
    """Запись без перезаписи существующего файла."""

    path = Path(path)
    created = False

    try:
        with path.open("xb") as stream:
            created = True

            stream.write(data)
            stream.flush()

            os.fsync(stream.fileno())

    except Exception:
        if created:
            path.unlink(missing_ok=True)

        raise


def is_encrypted_file(path):
    """Проверка заголовка зашифрованного файла."""

    with Path(path).open("rb") as stream:
        header = stream.read(
            len(ENCRYPTED_FILE_MAGIC)
        )

    return header == ENCRYPTED_FILE_MAGIC


def encrypt_file(source_path, target_path):
    """Создание зашифрованной копии файла."""

    original = read_limited_file(
        source_path,
        MAX_ENCRYPTION_FILE_BYTES
    )

    encrypted = encrypt_bytes(original)

    payload = (
        ENCRYPTED_FILE_MAGIC + encrypted
    )

    write_new_file(
        target_path,
        payload
    )

    return Path(target_path)


def decrypt_file(source_path, target_path):
    """Создание проверенной расшифрованной копии."""

    payload = read_limited_file(
        source_path,
        MAX_ENCRYPTED_FILE_BYTES
    )

    if not payload.startswith(
        ENCRYPTED_FILE_MAGIC
    ):
        raise EncryptionError(
            "Неизвестный формат зашифрованного файла."
        )

    encrypted = payload[
        len(ENCRYPTED_FILE_MAGIC):
    ]

    original = decrypt_bytes(encrypted)

    if len(original) > MAX_ENCRYPTION_FILE_BYTES:
        raise EncryptionError(
            "Превышен допустимый размер данных."
        )

    write_new_file(
        target_path,
        original
    )

    return Path(target_path)

"""Потоковое аутентифицированное шифрование файлов."""

import base64
import os

from pathlib import Path
from tempfile import TemporaryFile
from contextlib import contextmanager

from flask import current_app

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import (
    Cipher,
    algorithms,
    modes,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.utils.encryption import (
    EncryptionError,
    validate_encryption_key,
)


STREAM_MAGIC = b"FILEECO-ENC-V2\n"

CHUNK_SIZE = 1024 * 1024
NONCE_SIZE = 12
TAG_SIZE = 16

HEADER_SIZE = len(STREAM_MAGIC) + NONCE_SIZE

MAX_GCM_BYTES = (2 ** 36) - 32


def get_stream_key():
    """Получение отдельного ключа AES-256."""

    key = current_app.config.get(
        "ENCRYPTION_KEY"
    )

    validate_encryption_key(key)

    if isinstance(key, str):
        key = key.encode("ascii")

    raw_key = base64.urlsafe_b64decode(key)

    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"FileEcoAnalytics-stream-v2",
    ).derive(raw_key)


def encrypt_stream(source, destination):
    """Шифрование потока блоками."""

    nonce = os.urandom(NONCE_SIZE)

    header = STREAM_MAGIC + nonce

    encryptor = Cipher(
        algorithms.AES(get_stream_key()),
        modes.GCM(nonce),
    ).encryptor()

    encryptor.authenticate_additional_data(
        header
    )

    destination.write(header)

    total_bytes = 0

    while True:

        chunk = source.read(CHUNK_SIZE)

        if not chunk:
            break

        total_bytes += len(chunk)

        if total_bytes > MAX_GCM_BYTES:
            raise EncryptionError(
                "Превышен допустимый размер потока."
            )

        destination.write(
            encryptor.update(chunk)
        )

    destination.write(
        encryptor.finalize()
    )

    destination.write(encryptor.tag)

    return total_bytes


def encrypt_stream_file(source_path, target_path):
    """Создание зашифрованного файла без перезаписи."""

    source_path = Path(source_path)
    target_path = Path(target_path)

    created = False

    try:

        with source_path.open("rb") as source:

            with target_path.open("xb") as target:

                created = True

                encrypt_stream(source, target)

                target.flush()

                os.fsync(target.fileno())

    except Exception:

        if created:
            target_path.unlink(missing_ok=True)

        raise

    return target_path


@contextmanager
def open_decrypted_stream(path):
    """Открытие потока после проверки подлинности."""

    path = Path(path)

    with path.open("rb") as source:

        source.seek(0, os.SEEK_END)

        total_size = source.tell()

        if total_size < HEADER_SIZE + TAG_SIZE:
            raise EncryptionError(
                "Зашифрованный файл повреждён."
            )

        remaining = (
            total_size
            - HEADER_SIZE
            - TAG_SIZE
        )

        if remaining > MAX_GCM_BYTES:
            raise EncryptionError(
                "Превышен допустимый размер потока."
            )

        source.seek(0)

        header = source.read(HEADER_SIZE)

        if not header.startswith(STREAM_MAGIC):
            raise EncryptionError(
                "Неизвестный формат шифрования."
            )

        nonce = header[len(STREAM_MAGIC):]

        source.seek(-TAG_SIZE, os.SEEK_END)

        tag = source.read(TAG_SIZE)

        source.seek(HEADER_SIZE)

        decryptor = Cipher(
            algorithms.AES(get_stream_key()),
            modes.GCM(nonce, tag),
        ).decryptor()

        decryptor.authenticate_additional_data(
            header
        )

        with TemporaryFile(mode="w+b") as output:

            try:

                while remaining > 0:

                    chunk = source.read(
                        min(CHUNK_SIZE, remaining)
                    )

                    if not chunk:
                        raise EncryptionError(
                            "Зашифрованный файл обрезан."
                        )

                    remaining -= len(chunk)

                    output.write(
                        decryptor.update(chunk)
                    )

                output.write(
                    decryptor.finalize()
                )

            except InvalidTag as error:

                raise EncryptionError(
                    "Неверный ключ или повреждение данных."
                ) from error

            output.seek(0)

            yield output

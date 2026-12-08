"""Чтение обычных и зашифрованных ZIP-архивов."""

import io
import zipfile

from pathlib import Path
from contextlib import contextmanager

from app.utils.encryption import (
    EncryptionError,
    decrypt_bytes,
)

from app.utils.file_encryption import (
    ENCRYPTED_FILE_MAGIC,
    MAX_ENCRYPTION_FILE_BYTES,
    MAX_ENCRYPTED_FILE_BYTES,
    read_limited_file,
)

from app.utils.stream_encryption import (
    STREAM_MAGIC,
    open_decrypted_stream,
)


@contextmanager
def open_protected_archive(path):
    """Чтение ZIP, Fernet V1 и AES-GCM V2."""

    path = Path(path)

    header_size = max(
        len(ENCRYPTED_FILE_MAGIC),
        len(STREAM_MAGIC),
    )

    with path.open("rb") as source:
        header = source.read(header_size)

    if header.startswith(STREAM_MAGIC):

        with open_decrypted_stream(path) as stream:

            with zipfile.ZipFile(
                stream,
                mode="r",
            ) as archive:

                yield archive

        return

    if header.startswith(ENCRYPTED_FILE_MAGIC):

        payload = read_limited_file(
            path,
            MAX_ENCRYPTED_FILE_BYTES,
        )

        if not payload.startswith(
            ENCRYPTED_FILE_MAGIC
        ):
            raise EncryptionError(
                "Некорректный заголовок архива."
            )

        original = decrypt_bytes(
            payload[len(ENCRYPTED_FILE_MAGIC):]
        )

        if len(original) > MAX_ENCRYPTION_FILE_BYTES:
            raise EncryptionError(
                "Превышен допустимый размер архива."
            )

        with io.BytesIO(original) as stream:

            with zipfile.ZipFile(
                stream,
                mode="r",
            ) as archive:

                yield archive

        return

    if path.suffix.lower() == ".enc":
        raise EncryptionError(
            "Неизвестный или повреждённый "
            "формат защищённого архива."
        )

    with zipfile.ZipFile(
        path,
        mode="r",
    ) as archive:

        yield archive

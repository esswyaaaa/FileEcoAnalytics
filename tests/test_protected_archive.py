"""Тестирование защищённых ZIP-архивов."""

import zipfile

import pytest

from flask import Flask
from cryptography.fernet import Fernet

from app.utils.encryption import EncryptionError

from app.utils.file_encryption import (
    encrypt_file,
    is_encrypted_file,
)

from app.utils.protected_archive import (
    open_protected_archive,
)


@pytest.fixture
def crypto_app():

    application = Flask(__name__)

    application.config.update(
        TESTING=True,
        ENCRYPTION_KEY=Fernet.generate_key()
    )

    return application


@pytest.fixture
def original_archive(tmp_path):

    path = tmp_path / "original.zip"

    with zipfile.ZipFile(
        path,
        "w",
        compression=zipfile.ZIP_DEFLATED
    ) as archive:

        archive.writestr(
            "document.txt",
            b"FileEco Analytics"
        )

    return path


def test_open_legacy_zip(original_archive):

    with open_protected_archive(
        original_archive
    ) as archive:

        assert archive.read(
            "document.txt"
        ) == b"FileEco Analytics"


def test_open_encrypted_zip(
    crypto_app,
    original_archive,
    tmp_path
):

    encrypted = tmp_path / "protected.enc"

    with crypto_app.app_context():

        encrypt_file(
            original_archive,
            encrypted
        )

        assert is_encrypted_file(encrypted)

        assert not zipfile.is_zipfile(encrypted)

        with open_protected_archive(
            encrypted
        ) as archive:

            assert archive.read(
                "document.txt"
            ) == b"FileEco Analytics"


def test_encrypted_zip_wrong_key(
    crypto_app,
    original_archive,
    tmp_path
):

    encrypted = tmp_path / "protected.enc"

    with crypto_app.app_context():

        encrypt_file(
            original_archive,
            encrypted
        )

        crypto_app.config["ENCRYPTION_KEY"] = (
            Fernet.generate_key()
        )

        with pytest.raises(EncryptionError):

            with open_protected_archive(encrypted):
                pass


def test_encrypted_zip_corruption(
    crypto_app,
    original_archive,
    tmp_path
):

    encrypted = tmp_path / "protected.enc"

    with crypto_app.app_context():

        encrypt_file(
            original_archive,
            encrypted
        )

        payload = encrypted.read_bytes()

        encrypted.write_bytes(payload[:-20])

        with pytest.raises(EncryptionError):

            with open_protected_archive(encrypted):
                pass


def test_encrypted_zip_no_plaintext_file(
    crypto_app,
    original_archive,
    tmp_path
):

    encrypted = tmp_path / "protected.enc"

    with crypto_app.app_context():

        encrypt_file(
            original_archive,
            encrypted
        )

        original_archive.unlink()

        before = set(tmp_path.iterdir())

        with open_protected_archive(
            encrypted
        ) as archive:

            assert archive.read(
                "document.txt"
            ) == b"FileEco Analytics"

            assert set(tmp_path.iterdir()) == before

        assert set(tmp_path.iterdir()) == before


def test_invalid_plain_zip(tmp_path):

    path = tmp_path / "invalid.zip"

    path.write_bytes(b"Invalid archive")

    with pytest.raises(zipfile.BadZipFile):

        with open_protected_archive(path):
            pass

def test_encrypted_archive_damaged_header(
    crypto_app,
    original_archive,
    tmp_path
):
    encrypted = tmp_path / "damaged.zip.enc"

    with crypto_app.app_context():
        encrypt_file(original_archive, encrypted)

        payload = encrypted.read_bytes()

        encrypted.write_bytes(
            b"X" + payload[1:]
        )

        with pytest.raises(EncryptionError):
            with open_protected_archive(encrypted):
                pass


def test_plain_zip_cannot_impersonate_encrypted_archive(
    original_archive,
    tmp_path
):
    disguised = tmp_path / "disguised.zip.enc"

    disguised.write_bytes(
        original_archive.read_bytes()
    )

    with pytest.raises(EncryptionError):
        with open_protected_archive(disguised):
            pass

def test_open_stream_encrypted_zip(
    crypto_app,
    original_archive,
    tmp_path,
):
    from app.utils.stream_encryption import (
        STREAM_MAGIC,
        encrypt_stream_file,
    )

    target = tmp_path / "protected.zip.enc"

    with crypto_app.app_context():

        encrypt_stream_file(
            original_archive,
            target,
        )

        assert target.read_bytes().startswith(
            STREAM_MAGIC
        )

        assert not zipfile.is_zipfile(target)

        with open_protected_archive(target) as archive:

            assert archive.testzip() is None

            assert archive.read(
                "document.txt"
            ) == b"FileEco Analytics"


def test_stream_archive_wrong_key(
    crypto_app,
    original_archive,
    tmp_path,
):
    from app.utils.stream_encryption import (
        encrypt_stream_file,
    )

    target = tmp_path / "protected.zip.enc"

    with crypto_app.app_context():

        encrypt_stream_file(
            original_archive,
            target,
        )

        crypto_app.config["ENCRYPTION_KEY"] = (
            Fernet.generate_key()
        )

        with pytest.raises(EncryptionError):

            with open_protected_archive(target):
                pytest.fail("Unauthenticated archive exposed")


def test_stream_archive_corruption(
    crypto_app,
    original_archive,
    tmp_path,
):
    from app.utils.stream_encryption import (
        encrypt_stream_file,
    )

    target = tmp_path / "protected.zip.enc"

    with crypto_app.app_context():

        encrypt_stream_file(
            original_archive,
            target,
        )

        payload = bytearray(target.read_bytes())

        payload[-1] ^= 1

        target.write_bytes(payload)

        with pytest.raises(EncryptionError):

            with open_protected_archive(target):
                pytest.fail("Corrupted archive exposed")


def test_stream_archive_damaged_header(
    crypto_app,
    original_archive,
    tmp_path,
):
    from app.utils.stream_encryption import (
        encrypt_stream_file,
    )

    target = tmp_path / "protected.zip.enc"

    with crypto_app.app_context():

        encrypt_stream_file(
            original_archive,
            target,
        )

        payload = bytearray(target.read_bytes())

        payload[0] ^= 1

        target.write_bytes(payload)

        with pytest.raises(EncryptionError):

            with open_protected_archive(target):
                pass


def test_stream_archive_large_zip(
    crypto_app,
    tmp_path,
):
    from app.utils.stream_encryption import (
        CHUNK_SIZE,
        encrypt_stream_file,
    )

    original = tmp_path / "large.zip"
    target = tmp_path / "large.zip.enc"

    block = b"A" * CHUNK_SIZE

    with zipfile.ZipFile(
        original,
        mode="w",
        compression=zipfile.ZIP_STORED,
        allowZip64=True,
    ) as archive:

        with archive.open(
            "large.bin",
            mode="w",
            force_zip64=True,
        ) as member:

            for _ in range(65):
                member.write(block)

    assert original.stat().st_size > 64 * CHUNK_SIZE

    with crypto_app.app_context():

        encrypt_stream_file(original, target)

        with open_protected_archive(target) as archive:

            with archive.open("large.bin") as member:

                for _ in range(65):
                    assert member.read(CHUNK_SIZE) == block

                assert member.read(1) == b""

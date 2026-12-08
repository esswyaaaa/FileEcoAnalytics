"""Тестирование шифрования физических файлов."""

import pytest

from flask import Flask
from cryptography.fernet import Fernet

from app.utils.encryption import EncryptionError

from app.utils.file_encryption import (
    ENCRYPTED_FILE_MAGIC,
    encrypt_file,
    decrypt_file,
    is_encrypted_file,
)


@pytest.fixture
def crypto_app():
    application = Flask(__name__)

    application.config.update(
        TESTING=True,
        ENCRYPTION_KEY=Fernet.generate_key()
    )

    return application


@pytest.mark.parametrize(
    "original",
    [
        b"",
        b"FileEco Analytics",
        bytes(range(256)),
        b"A" * (1024 * 1024),
    ]
)
def test_file_encryption_roundtrip(
    crypto_app,
    tmp_path,
    original
):
    source = tmp_path / "source.bin"
    encrypted = tmp_path / "encrypted.enc"
    restored = tmp_path / "restored.bin"

    source.write_bytes(original)

    with crypto_app.app_context():
        encrypt_file(source, encrypted)

        assert is_encrypted_file(encrypted)

        assert encrypted.read_bytes() != original

        decrypt_file(encrypted, restored)

    assert restored.read_bytes() == original
    assert source.read_bytes() == original


def test_encryption_preserves_existing_target(
    crypto_app,
    tmp_path
):
    source = tmp_path / "source.bin"
    target = tmp_path / "existing.enc"

    source.write_bytes(b"Original")
    target.write_bytes(b"Existing")

    with crypto_app.app_context():
        with pytest.raises(FileExistsError):
            encrypt_file(source, target)

    assert target.read_bytes() == b"Existing"
    assert source.read_bytes() == b"Original"


def test_decryption_preserves_existing_target(
    crypto_app,
    tmp_path
):
    source = tmp_path / "source.bin"
    encrypted = tmp_path / "encrypted.enc"
    target = tmp_path / "existing.bin"

    source.write_bytes(b"Original")
    target.write_bytes(b"Existing")

    with crypto_app.app_context():
        encrypt_file(source, encrypted)

        with pytest.raises(FileExistsError):
            decrypt_file(encrypted, target)

    assert target.read_bytes() == b"Existing"


def test_wrong_key_preserves_files(
    crypto_app,
    tmp_path
):
    source = tmp_path / "source.bin"
    encrypted = tmp_path / "encrypted.enc"
    restored = tmp_path / "restored.bin"

    source.write_bytes(b"Original")

    with crypto_app.app_context():
        encrypt_file(source, encrypted)

        crypto_app.config["ENCRYPTION_KEY"] = (
            Fernet.generate_key()
        )

        with pytest.raises(EncryptionError):
            decrypt_file(encrypted, restored)

    assert source.exists()
    assert encrypted.exists()
    assert not restored.exists()


def test_corrupted_encrypted_file(
    crypto_app,
    tmp_path
):
    encrypted = tmp_path / "damaged.enc"
    restored = tmp_path / "restored.bin"

    encrypted.write_bytes(
        ENCRYPTED_FILE_MAGIC + b"invalid"
    )

    with crypto_app.app_context():
        with pytest.raises(EncryptionError):
            decrypt_file(encrypted, restored)

    assert not restored.exists()


def test_plain_file_is_not_encrypted(tmp_path):
    source = tmp_path / "plain.bin"

    source.write_bytes(b"Plain data")

    assert not is_encrypted_file(source)


def test_unknown_encrypted_format(
    crypto_app,
    tmp_path
):
    source = tmp_path / "unknown.bin"
    restored = tmp_path / "restored.bin"

    source.write_bytes(b"Unknown format")

    with crypto_app.app_context():
        with pytest.raises(EncryptionError):
            decrypt_file(source, restored)

    assert not restored.exists()


def test_encryption_file_size_limit(
    crypto_app,
    tmp_path,
    monkeypatch
):
    monkeypatch.setattr(
        "app.utils.file_encryption.MAX_ENCRYPTION_FILE_BYTES",
        8
    )

    source = tmp_path / "large.bin"
    target = tmp_path / "encrypted.enc"

    source.write_bytes(b"A" * 9)

    with crypto_app.app_context():
        with pytest.raises(EncryptionError):
            encrypt_file(source, target)

    assert source.exists()
    assert not target.exists()


def test_decryption_file_size_limit(
    crypto_app,
    tmp_path,
    monkeypatch
):
    monkeypatch.setattr(
        "app.utils.file_encryption.MAX_ENCRYPTED_FILE_BYTES",
        8
    )

    source = tmp_path / "large.enc"
    target = tmp_path / "restored.bin"

    source.write_bytes(b"A" * 9)

    with crypto_app.app_context():
        with pytest.raises(EncryptionError):
            decrypt_file(source, target)

    assert source.exists()
    assert not target.exists()

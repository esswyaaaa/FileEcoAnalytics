"""Тестирование криптографической защиты данных."""

import pytest

from flask import Flask
from cryptography.fernet import Fernet

from app.utils.encryption import (
    EncryptionError,
    validate_encryption_key,
    encrypt_bytes,
    decrypt_bytes,
)


@pytest.fixture
def crypto_app():

    application = Flask(__name__)

    application.config.update(
        TESTING=True,
        ENCRYPTION_KEY=Fernet.generate_key()
    )

    return application


def test_valid_encryption_key():

    key = Fernet.generate_key()

    validate_encryption_key(key)


@pytest.mark.parametrize(
    "key",
    [
        None,
        "",
        "invalid-key",
        b"invalid-key",
    ]
)
def test_invalid_encryption_key(key):

    with pytest.raises(EncryptionError):

        validate_encryption_key(key)


@pytest.mark.parametrize(
    "original",
    [
        b"",
        b"FileEco Analytics",
        bytes(range(256)),
        "Конфиденциальные данные".encode("utf-8"),
    ]
)
def test_encryption_roundtrip(
    crypto_app,
    original
):

    with crypto_app.app_context():

        encrypted = encrypt_bytes(original)

        assert encrypted != original

        restored = decrypt_bytes(encrypted)

        assert restored == original


def test_encryption_is_randomized(crypto_app):

    original = b"FileEco Analytics"

    with crypto_app.app_context():

        first = encrypt_bytes(original)
        second = encrypt_bytes(original)

        assert first != second

        assert decrypt_bytes(first) == original
        assert decrypt_bytes(second) == original


def test_decryption_with_wrong_key(crypto_app):

    with crypto_app.app_context():

        encrypted = encrypt_bytes(
            b"Confidential information"
        )

        crypto_app.config["ENCRYPTION_KEY"] = (
            Fernet.generate_key()
        )

        with pytest.raises(EncryptionError):

            decrypt_bytes(encrypted)


def test_corrupted_encrypted_data(crypto_app):

    with crypto_app.app_context():

        encrypted = encrypt_bytes(
            b"Confidential information"
        )

        corrupted = encrypted[:20]

        with pytest.raises(EncryptionError):

            decrypt_bytes(corrupted)


def test_modified_encrypted_data(crypto_app):

    with crypto_app.app_context():

        encrypted = bytearray(
            encrypt_bytes(b"FileEco Analytics")
        )

        encrypted[20] = (
            ord("A")
            if encrypted[20] != ord("A")
            else ord("B")
        )

        with pytest.raises(EncryptionError):

            decrypt_bytes(bytes(encrypted))


def test_encrypt_invalid_data_type(crypto_app):

    with crypto_app.app_context():

        with pytest.raises(EncryptionError):

            encrypt_bytes("Not binary data")


def test_decrypt_invalid_data_type(crypto_app):

    with crypto_app.app_context():

        with pytest.raises(EncryptionError):

            decrypt_bytes("Not binary data")

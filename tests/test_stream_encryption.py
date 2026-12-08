"""Тестирование потокового шифрования."""

import os

import pytest

from flask import Flask
from cryptography.fernet import Fernet

from app.utils.encryption import EncryptionError

from app.utils.stream_encryption import (
    STREAM_MAGIC,
    CHUNK_SIZE,
    encrypt_stream_file,
    open_decrypted_stream,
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
    "size",
    [
        0,
        100,
        CHUNK_SIZE,
        CHUNK_SIZE + 1,
        CHUNK_SIZE * 3 + 17,
    ]
)
def test_stream_roundtrip(
    crypto_app,
    tmp_path,
    size,
):

    original = os.urandom(size)

    source = tmp_path / "source.bin"
    target = tmp_path / "protected.enc"

    source.write_bytes(original)

    with crypto_app.app_context():

        encrypt_stream_file(source, target)

        assert target.read_bytes().startswith(
            STREAM_MAGIC
        )

        with open_decrypted_stream(target) as stream:

            assert stream.read() == original

    assert source.read_bytes() == original


def test_stream_wrong_key(
    crypto_app,
    tmp_path,
):

    source = tmp_path / "source.bin"
    target = tmp_path / "protected.enc"

    source.write_bytes(b"FileEco Analytics")

    with crypto_app.app_context():

        encrypt_stream_file(source, target)

        crypto_app.config["ENCRYPTION_KEY"] = (
            Fernet.generate_key()
        )

        with pytest.raises(EncryptionError):

            with open_decrypted_stream(target):
                pytest.fail("Unauthenticated data exposed")


@pytest.mark.parametrize(
    "position",
    [
        0,
        len(STREAM_MAGIC),
        len(STREAM_MAGIC) + 12,
        -1,
    ]
)
def test_stream_tampering(
    crypto_app,
    tmp_path,
    position,
):

    source = tmp_path / "source.bin"
    target = tmp_path / "protected.enc"

    source.write_bytes(b"Confidential information")

    with crypto_app.app_context():

        encrypt_stream_file(source, target)

        payload = bytearray(target.read_bytes())

        payload[position] ^= 1

        target.write_bytes(payload)

        with pytest.raises(EncryptionError):

            with open_decrypted_stream(target):
                pytest.fail("Modified data exposed")


def test_stream_truncated(
    crypto_app,
    tmp_path,
):

    source = tmp_path / "source.bin"
    target = tmp_path / "protected.enc"

    source.write_bytes(b"Original content")

    with crypto_app.app_context():

        encrypt_stream_file(source, target)

        target.write_bytes(
            target.read_bytes()[:-10]
        )

        with pytest.raises(EncryptionError):

            with open_decrypted_stream(target):
                pytest.fail("Truncated data exposed")


def test_stream_no_overwrite(
    crypto_app,
    tmp_path,
):

    source = tmp_path / "source.bin"
    target = tmp_path / "existing.enc"

    source.write_bytes(b"Original")
    target.write_bytes(b"Existing")

    with crypto_app.app_context():

        with pytest.raises(FileExistsError):

            encrypt_stream_file(source, target)

    assert target.read_bytes() == b"Existing"
    assert source.read_bytes() == b"Original"


def test_stream_randomized(
    crypto_app,
    tmp_path,
):

    source = tmp_path / "source.bin"
    first = tmp_path / "first.enc"
    second = tmp_path / "second.enc"

    source.write_bytes(b"Original")

    with crypto_app.app_context():

        encrypt_stream_file(source, first)
        encrypt_stream_file(source, second)

    assert first.read_bytes() != second.read_bytes()


def test_stream_large_file(
    crypto_app,
    tmp_path,
):

    source = tmp_path / "large.bin"
    target = tmp_path / "large.enc"

    block = b"A" * CHUNK_SIZE

    with source.open("wb") as stream:

        for _ in range(65):
            stream.write(block)

    with crypto_app.app_context():

        encrypt_stream_file(source, target)

        with open_decrypted_stream(target) as stream:

            for _ in range(65):
                assert stream.read(CHUNK_SIZE) == block

            assert stream.read(1) == b""

    assert source.stat().st_size == 65 * CHUNK_SIZE

import os
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from querymind.config import ConfigError, load_settings
from querymind.credentials import load_credentials


def test_self_hosting_creates_a_private_key_file_once(tmp_path: Path) -> None:
    settings = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path)})
    first = load_credentials(settings)
    key_file = tmp_path / "credentials.key"
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
    token = first.encrypt("s3cret")
    assert token != "s3cret" and "s3cret" not in token
    assert load_credentials(settings).decrypt(token) == "s3cret"  # the same key next time


def test_the_configured_key_is_used(tmp_path: Path) -> None:
    key = Fernet.generate_key().decode()
    environ = {"QUERYMIND_DATA_DIR": str(tmp_path), "QUERYMIND_CREDENTIALS_KEY": key}
    token = load_credentials(load_settings(None, environ=environ)).encrypt("pw")
    assert Fernet(key.encode()).decrypt(token.encode()) == b"pw"
    assert not (tmp_path / "credentials.key").exists()


def test_a_wrong_or_missing_key_is_a_clear_error(tmp_path: Path) -> None:
    environ = {"QUERYMIND_DATA_DIR": str(tmp_path), "QUERYMIND_CREDENTIALS_KEY": "too-short"}
    with pytest.raises(ConfigError, match="QUERYMIND_CREDENTIALS_KEY"):
        load_credentials(load_settings(None, environ=environ))
    hosted = {
        "QUERYMIND_DATA_DIR": str(tmp_path),
        "QUERYMIND_AUTH": "on",
        "QUERYMIND_SESSION_SECRET": "s" * 48,
        "GOOGLE_CLIENT_ID": "id",
        "GOOGLE_CLIENT_SECRET": "secret",
    }
    with pytest.raises(ConfigError, match="QUERYMIND_CREDENTIALS_KEY"):
        load_credentials(load_settings(None, environ=hosted))
    other = load_credentials(
        load_settings(None, environ={"QUERYMIND_CREDENTIALS_KEY": Fernet.generate_key().decode()})
    )
    token = load_credentials(
        load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path)})
    ).encrypt("pw")
    with pytest.raises(ConfigError, match="cannot be read"):
        other.decrypt(token)

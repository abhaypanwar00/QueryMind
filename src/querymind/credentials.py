"""Encrypt saved database passwords.

Passwords for live connections are stored in the app database encrypted with Fernet (AES with an
authentication tag). The key comes from QUERYMIND_CREDENTIALS_KEY; when self-hosting without it,
one is generated once into data/credentials.key, readable only by its owner. A hosted server must
set the variable, so a lost disk never takes the key with it.
"""

from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken

from querymind.config import ConfigError, Settings

KEY_FILE = "credentials.key"
HOW_TO_CREATE = (
    'Create one with: python -c "from cryptography.fernet import Fernet; '
    'print(Fernet.generate_key().decode())"'
)


class Credentials:
    def __init__(self, key: bytes) -> None:
        try:
            self._fernet = Fernet(key)
        except ValueError as exc:
            raise ConfigError(
                f"QUERYMIND_CREDENTIALS_KEY is not a valid key. {HOW_TO_CREATE}"
            ) from exc

    def encrypt(self, text: str) -> str:
        return self._fernet.encrypt(text.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise ConfigError(
                "A saved database password cannot be read with the current "
                "QUERYMIND_CREDENTIALS_KEY. Restore the key it was saved with, or enter the "
                "password again."
            ) from exc


def load_credentials(settings: Settings) -> Credentials:
    if settings.credentials_key:
        return Credentials(settings.credentials_key.encode())
    if settings.auth:
        raise ConfigError(
            f"Set QUERYMIND_CREDENTIALS_KEY to save database connections. {HOW_TO_CREATE}"
        )
    path = settings.data_dir / KEY_FILE
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass  # created by another request just now
        else:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(Fernet.generate_key())
    return Credentials(path.read_bytes().strip())

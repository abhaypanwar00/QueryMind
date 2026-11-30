"""Where uploaded databases are kept: a local folder, or S3-compatible storage when hosted.

Cloudflare R2, Backblaze B2 and Amazon S3 all speak the S3 API, so one implementation covers them;
which one is a matter of settings. Queries always run on a local copy of the file.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from querymind.config import S3Settings, Settings


class FileStore(Protocol):
    def put(self, key: str, source: Path) -> None: ...
    def fetch(self, key: str, target: Path) -> None: ...
    def delete(self, key: str) -> None: ...


def _safe_key(key: str) -> str:
    parts = PurePosixPath(key).parts
    if not parts or any(part in ("..", "") for part in parts) or key.startswith("/"):
        raise ValueError(f"Invalid storage key {key!r}.")
    return key


class LocalFileStore:
    """Files in a folder (self-hosting). Queries can use them in place."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, key: str) -> Path:
        return self.root / _safe_key(key)

    def put(self, key: str, source: Path) -> None:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

    def fetch(self, key: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.path(key).resolve() != target.resolve():
            shutil.copyfile(self.path(key), target)

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)


class S3FileStore:
    """Files in an S3-compatible bucket (hosting), downloaded to a local copy for queries."""

    def __init__(self, bucket: str, client: Any) -> None:
        self.bucket = bucket
        self.client = client

    @classmethod
    def from_settings(cls, s3: S3Settings) -> S3FileStore:
        import boto3

        client = boto3.client(
            "s3",
            endpoint_url=s3.endpoint,
            aws_access_key_id=s3.access_key_id,
            aws_secret_access_key=s3.secret_access_key,
            region_name=s3.region,
        )
        return cls(s3.bucket, client)

    def put(self, key: str, source: Path) -> None:
        self.client.upload_file(str(source), self.bucket, _safe_key(key))

    def fetch(self, key: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        self.client.download_file(self.bucket, _safe_key(key), str(partial))
        os.replace(partial, target)  # a half-downloaded file is never queried

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=_safe_key(key))


def build_file_store(settings: Settings) -> LocalFileStore | S3FileStore:
    if settings.storage == "s3" and settings.s3 is not None:
        return S3FileStore.from_settings(settings.s3)
    return LocalFileStore(settings.data_dir / "uploads")

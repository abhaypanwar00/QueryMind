from pathlib import Path

import pytest

from fakes import FakeS3
from querymind.filestore import LocalFileStore, S3FileStore


def test_local_store_keeps_files_under_its_root(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path / "uploads")
    source = tmp_path / "upload.sqlite"
    source.write_bytes(b"data")
    store.put("user-1/db-1.sqlite", source)
    assert store.path("user-1/db-1.sqlite").read_bytes() == b"data"
    target = tmp_path / "copy.sqlite"
    store.fetch("user-1/db-1.sqlite", target)
    assert target.read_bytes() == b"data"
    store.delete("user-1/db-1.sqlite")
    assert not store.path("user-1/db-1.sqlite").exists()
    store.delete("user-1/db-1.sqlite")  # deleting twice is fine
    with pytest.raises(ValueError):
        store.path("../escape.sqlite")


def test_s3_store_uploads_downloads_and_deletes(tmp_path: Path) -> None:
    client = FakeS3()
    store = S3FileStore("uploads", client=client)
    source = tmp_path / "upload.sqlite"
    source.write_bytes(b"data")
    store.put("user-1/db-1.sqlite", source)
    assert client.objects == {"uploads/user-1/db-1.sqlite": b"data"}
    target = tmp_path / "cache" / "db-1.sqlite"
    store.fetch("user-1/db-1.sqlite", target)
    assert target.read_bytes() == b"data"
    assert not list(target.parent.glob("*.part"))  # downloads land under a temporary name first
    store.delete("user-1/db-1.sqlite")
    assert client.objects == {}

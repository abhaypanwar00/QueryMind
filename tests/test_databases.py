import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fakes import FakeS3
from querymind.databases import DatabaseLimitError, UploadedDatabases
from querymind.filestore import LocalFileStore, S3FileStore
from querymind.ingest import UploadError
from querymind.store import AppStore

DOCS = '[database]\ndescription = "Monthly sales"\n'


@pytest.fixture
def store(tmp_path: Path) -> AppStore:
    return AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")


def csv_file(tmp_path: Path, name: str = "sales.csv", rows: int = 2) -> tuple[str, Path]:
    path = tmp_path / "incoming" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("region,amount\n" + "".join(f"r{i},{i}\n" for i in range(rows)))
    return name, path


def local(store: AppStore, tmp_path: Path, **limits: int) -> UploadedDatabases:
    work = tmp_path / "uploads"
    return UploadedDatabases(store, LocalFileStore(work), work, **limits)


def test_upload_query_rename_and_delete(store: AppStore, tmp_path: Path) -> None:
    uploads = local(store, tmp_path)
    record = uploads.create("local", "", [csv_file(tmp_path)])
    assert record["name"] == "Sales" and record["source"] == "csv"  # named after the file
    assert record["tables"] == [{"table": "sales", "rows": 2, "columns": 2}]
    path = uploads.path("local", record["id"])
    assert path is not None
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT sum(amount) FROM sales").fetchone() == (1,)

    assert uploads.rename("local", record["id"], "  Sales 2025 ")
    assert uploads.get("local", record["id"])["name"] == "Sales 2025"
    assert uploads.set_docs("local", record["id"], DOCS)
    path = uploads.path("local", record["id"])
    assert path is not None
    assert path.with_suffix(".docs.toml").read_text() == DOCS  # where the agent reads notes

    assert uploads.path("someone-else", record["id"]) is None
    removed = uploads.delete("local", record["id"])
    assert removed == path
    assert not path.exists() and not path.with_suffix(".docs.toml").exists()
    assert uploads.list("local") == [] and uploads.delete("local", record["id"]) is None


def test_limits_on_count_and_storage(store: AppStore, tmp_path: Path) -> None:
    uploads = local(store, tmp_path, max_databases=1)
    uploads.create("local", "first", [csv_file(tmp_path)])
    with pytest.raises(DatabaseLimitError, match="at most 1"):
        uploads.create("local", "second", [csv_file(tmp_path)])

    tight = local(store, tmp_path, max_storage_bytes=10_000)
    with pytest.raises(DatabaseLimitError, match="storage"):
        tight.create("local", "big", [csv_file(tmp_path, rows=5000)])


def test_refused_uploads_leave_nothing_behind(store: AppStore, tmp_path: Path) -> None:
    uploads = local(store, tmp_path)
    bad = tmp_path / "notes.txt"
    bad.write_text("hi")
    with pytest.raises(UploadError):
        uploads.create("local", "x", [("notes.txt", bad)])
    assert uploads.list("local") == []
    assert not any(p.is_file() for p in (tmp_path / "uploads").rglob("*"))


def test_s3_copies_are_downloaded_again_when_missing(store: AppStore, tmp_path: Path) -> None:
    client = FakeS3()
    work = tmp_path / "cache"
    uploads = UploadedDatabases(store, S3FileStore("bucket", client), work)
    record = uploads.create("local", "sales", [csv_file(tmp_path)])
    assert list(client.objects) == [f"bucket/{record['storage_key']}"]
    path = uploads.path("local", record["id"])
    assert path is not None and path.is_relative_to(work)
    path.unlink()  # e.g. a fresh server with an empty disk
    again = uploads.path("local", record["id"])
    assert again == path and again.is_file()
    uploads.delete("local", record["id"])
    assert client.objects == {} and not path.exists()


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["hospital_data (1).csv"], "Hospital data"),
        (["Sales-2025 copy.xlsx"], "Sales 2025"),
        (["hospital_patients.csv", "hospital_doctors.csv", "Hospital_billing.csv"], "Hospital"),
        (["orders.csv", "customers.csv"], "Orders and customers"),
        (["a.csv", "billing.csv", "doctors.csv", "patients.csv"], "A, billing and 2 more"),
        (["___.csv"], "Uploaded data"),
    ],
)
def test_a_name_from_the_file_names(files: list[str], expected: str) -> None:
    from querymind.databases import name_from_files

    assert name_from_files(files) == expected

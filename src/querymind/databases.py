"""Databases people upload: converted on arrival, kept in the file store, queried from a local copy.

Each upload is recorded in the app database (owner, name, size, notes). The file itself lives in
the file store under `<user id>/<database id>.sqlite`; queries run on a local copy in `work_dir`,
which is the stored file itself for a local file store and a download cache for S3. The notes are
written beside the copy as `<id>.docs.toml`, where the agent reads notes for every database.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from querymind.docs import docs_path_for
from querymind.filestore import FileStore, LocalFileStore
from querymind.ingest import UploadTooLarge, build_database
from querymind.store import AppStore

MAX_NAME = 100
ID_PREFIX = "db-"  # every uploaded database's id starts with this


def is_upload_id(database_id: str) -> bool:
    """Whether `database_id` names an uploaded database (not a connection or a shared one)."""
    return database_id.startswith(ID_PREFIX)


def _name_words(file_name: str) -> list[str]:
    """A file name's words without copy markers: "hospital_data (1).csv" -> hospital, data."""
    stem = re.sub(r"\(\d+\)", " ", Path(file_name).stem)
    return [w for w in re.split(r"[\s_.-]+", stem) if w and w.lower() != "copy"]


def name_from_files(file_names: Sequence[str]) -> str:
    """A readable name for an upload nobody named: the words all its files' names start with
    ("hospital_patients", "hospital_doctors" -> "Hospital"), else the names listed."""
    names = [words for words in map(_name_words, file_names) if words]
    if not names:
        return "Uploaded data"
    shared: list[str] = []
    if len(names) > 1:
        for group in zip(*names, strict=False):
            if len({w.lower() for w in group}) > 1:
                break
            shared.append(group[0])
    phrases = [" ".join(shared)] if shared else [" ".join(words) for words in names]
    if len(phrases) == 1:
        text = phrases[0]
    elif len(phrases) == 2:
        text = f"{phrases[0]} and {phrases[1]}"
    else:
        text = f"{phrases[0]}, {phrases[1]} and {len(phrases) - 2} more"
    return (text[:1].upper() + text[1:])[:MAX_NAME]


class DatabaseLimitError(ValueError):
    """An upload that would go over this user's number of databases or storage."""


class UploadedDatabases:
    def __init__(
        self,
        store: AppStore,
        files: FileStore,
        work_dir: Path,
        *,
        max_databases: int = 10,
        max_storage_bytes: int = 200 * 1024 * 1024,
    ) -> None:
        self.store = store
        self.files = files
        self.work_dir = work_dir
        self.max_databases = max_databases
        self.max_storage_bytes = max_storage_bytes
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    # --- reading ---------------------------------------------------------------------------

    def list(self, user_id: str) -> list[dict[str, Any]]:
        return self.store.list_databases(user_id)

    def get(self, user_id: str, database_id: str) -> dict[str, Any] | None:
        return self.store.get_database(user_id, database_id)

    def path_for(self, record: dict[str, Any]) -> Path:
        """Where the local copy of `record` lives (it may not be downloaded yet)."""
        if isinstance(self.files, LocalFileStore):
            return self.files.path(record["storage_key"])
        return self.work_dir / record["storage_key"]

    def path(self, user_id: str, database_id: str) -> Path | None:
        """A local copy ready to query, with its notes beside it; None when there is no such one."""
        record = self.get(user_id, database_id)
        if record is None:
            return None
        path = self.path_for(record)
        with self._lock(record["id"]):
            if not path.is_file():
                self.files.fetch(record["storage_key"], path)
            _write_docs(path, record["docs"])
        return path

    # --- changing --------------------------------------------------------------------------

    def create(self, user_id: str, name: str, files: Sequence[tuple[str, Path]]) -> dict[str, Any]:
        """Convert `files` into a new database owned by `user_id`.

        Raises UploadError for files that cannot be converted and DatabaseLimitError when the user
        is at their limit; nothing is stored in either case.
        """
        count, used = self.store.database_usage(user_id)
        count += self.store.count_connections(user_id)  # connected databases count too
        if count >= self.max_databases:
            raise DatabaseLimitError(
                f"You can keep at most {self.max_databases} databases. Delete one to add another."
            )
        kinds = {Path(n).suffix.lower() for n, _ in files}
        source = "sqlite" if kinds & {".sqlite", ".sqlite3", ".db"} else "csv"
        if kinds & {".xlsx", ".xlsm"}:
            source = "excel"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.work_dir, prefix=".new-") as scratch:
            built = Path(scratch) / "upload.sqlite"
            limit = self.max_storage_bytes / (1024 * 1024)
            try:  # stops as soon as the database outgrows the room left
                tables = build_database(files, built, max_bytes=self.max_storage_bytes - used)
            except UploadTooLarge as exc:
                raise DatabaseLimitError(
                    f"This database would take you over your {limit:g} MB of storage. Delete a "
                    "database to make room."
                ) from exc
            size = built.stat().st_size
            database_id = f"{ID_PREFIX}{uuid.uuid4().hex[:20]}"
            key = f"{user_id}/{database_id}.sqlite"
            self.files.put(key, built)
            record = {"storage_key": key}
            if not isinstance(self.files, LocalFileStore):  # keep a local copy to query
                target = self.path_for(record)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(built, target)
        title = " ".join(name.split())[:MAX_NAME] or name_from_files([n for n, _ in files])
        return self.store.add_database(
            user_id,
            id=database_id,
            name=title,
            storage_key=key,
            size_bytes=size,
            source=source,
            tables=tables,
        )

    def rename(self, user_id: str, database_id: str, name: str) -> bool:
        title = " ".join(name.split())[:MAX_NAME]
        if not title:
            raise ValueError("A database needs a name.")
        return self.store.update_database(user_id, database_id, name=title)

    def set_docs(self, user_id: str, database_id: str, docs: str | None) -> bool:
        """Replace the notes (TOML, already checked by the caller); the copy's notes follow."""
        if not self.store.update_database(user_id, database_id, docs=docs):
            return False
        record = self.get(user_id, database_id)
        if record is not None:
            path = self.path_for(record)
            with self._lock(database_id):
                if path.is_file():
                    _write_docs(path, docs)
        return True

    def delete(self, user_id: str, database_id: str) -> Path | None:
        """Delete the record, the stored file and the local copy; returns the copy's path."""
        record = self.store.delete_database(user_id, database_id)
        if record is None:
            return None
        path = self.path_for(record)
        with self._lock(database_id):
            self.files.delete(record["storage_key"])
            path.unlink(missing_ok=True)
            docs_path_for(path).unlink(missing_ok=True)
        with self._locks_guard:
            self._locks.pop(database_id, None)
        return path

    def delete_all(self, user_id: str) -> list[Path]:
        """Delete every database `user_id` uploaded (when their account is deleted)."""
        removed = [self.delete(user_id, record["id"]) for record in self.list(user_id)]
        folder = self.work_dir / user_id
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        return [path for path in removed if path is not None]

    def _lock(self, database_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(database_id, threading.Lock())


def _write_docs(db_path: Path, docs: str | None) -> None:
    """Keep the notes file beside the copy in step with the stored notes."""
    write_notes(docs_path_for(db_path), docs)


def write_notes(target: Path, docs: str | None) -> None:
    """Write `docs` to `target` (only when it differs, so the agent does not reload the database
    for nothing), or remove it when there are no notes."""
    if docs is None:
        target.unlink(missing_ok=True)
        return
    if target.is_file() and target.read_text() == docs:
        return
    partial = target.with_name(target.name + ".part")
    partial.write_text(docs)
    os.replace(partial, target)

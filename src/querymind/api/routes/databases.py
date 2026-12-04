"""Databases: listing them, uploading files, connecting live servers, notes, and the schema.

    GET    /api/databases                      shared databases, then the ones you added
    POST   /api/databases                      upload a SQLite, CSV or Excel file
    POST   /api/databases/connect/test         check a MySQL or PostgreSQL connection
    POST   /api/databases/connect              save a connection as a new database
    GET/PUT /api/databases/{id}/connection     its details (never the password); change them
    POST   /api/databases/{id}/connection/test check changed details before saving them
    POST   /api/databases/{id}/refresh         re-read a connected database's structure
    PATCH  /api/databases/{id}                 rename a database you added
    DELETE /api/databases/{id}                 delete it, with its chats and verified queries
    GET/PUT /api/databases/{id}/notes          its description, column notes, glossary, examples
    POST   /api/databases/{id}/notes/draft     a first draft from the model, to review and save
    POST   /api/databases/{id}/describe        write and save notes with the model
    GET    /api/schema/{database}              tables, columns, notes and glossary

Connections pass the network guard (querymind.netguard) before anything is reached.
"""

from __future__ import annotations

import tempfile
import tomllib
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from querymind.api.deps import OwnKeyHeaders, User, limited
from querymind.api.errors import model_failure
from querymind.api.schemas import ConnectionIn, DescribeIn, NewConnectionIn, NotesIn, RenameRequest
from querymind.api.service import Service
from querymind.config import ConfigError
from querymind.connections import is_connection_id
from querymind.databases import DatabaseLimitError, is_upload_id
from querymind.docs import dump_docs, parse_docs
from querymind.engines import Database, SQLiteDatabase
from querymind.ingest import MAX_FILES, UploadError
from querymind.nonevents import NonEventColumn, find_non_event_columns
from querymind.notes import (
    add_status_notes,
    basic_notes,
    default_today,
    docs_from_notes,
    draft_notes,
    merge_generated,
    notes_from_docs,
)
from querymind.sandbox import SQLExecutionError
from querymind.schema import ENGINE_NAMES

CONNECTION_LIMIT = limited("connect", "connection attempts")


def uploaded_info(record: dict[str, Any]) -> dict[str, Any]:
    """What the web app is told about an uploaded database (never where it is stored)."""
    docs = parse_docs(tomllib.loads(record["docs"])) if record["docs"] else None
    return {
        "id": record["id"],
        "name": record["name"],
        "kind": "uploaded",
        "description": docs.description if docs else "",
        "tables": len(record["tables"]),
        "examples": list(docs.examples) if docs else [],
        "source": record["source"],
        "size_bytes": record["size_bytes"],
        "created_at": record["created_at"],
    }


def connected_info(record: dict[str, Any]) -> dict[str, Any]:
    """What the web app is told about a connected database (never its password)."""
    docs = parse_docs(tomllib.loads(record["docs"])) if record["docs"] else None
    return {
        "id": record["id"],
        "name": record["name"],
        "kind": "connected",
        "engine": ENGINE_NAMES[record["dialect"]],
        "host": record["host"],
        "description": docs.description if docs else "",
        "tables": record["options"].get("tables", 0),
        "examples": list(docs.examples) if docs else [],
        "created_at": record["created_at"],
    }


def added_info(record: dict[str, Any]) -> dict[str, Any]:
    return connected_info(record) if is_connection_id(record["id"]) else uploaded_info(record)


def connection_details(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "engine": record["dialect"],
        "host": record["host"],
        "port": record["port"],
        "database": record["database"],
        "username": record["username"],
        "schema": record["options"].get("schema", ""),
        "ssl": record["options"].get("ssl", "require"),
        "has_password": bool(record["password"]),
    }


def upload_name(filename: str | None) -> str:
    """The file's own name, without any folders a browser or client may send."""
    return Path((filename or "").replace("\\", "/")).name or "upload"


def connect_error(exc: Exception) -> HTTPException:
    if isinstance(exc, DatabaseLimitError):
        return HTTPException(409, str(exc))
    return HTTPException(400, str(exc))


def router(service: Service) -> APIRouter:
    routes = APIRouter()
    settings = service.settings
    uploads, connections = service.uploads, service.connections
    assert uploads is not None and connections is not None, "call service.start() first"

    @routes.get("/api/databases")
    def databases(user: User) -> list[dict[str, Any]]:
        """Shared databases first, then the ones this user uploaded (newest first)."""
        listed = []
        for name, path in service.databases.items():
            context = service.agent.context_for(path)
            listed.append(
                {
                    "id": name,
                    "name": name,
                    "kind": "shared",
                    "description": context.docs.description,
                    "tables": len(context.schema.tables),
                    "examples": list(context.docs.examples),
                }
            )
        added = [uploaded_info(r) for r in uploads.list(user["id"])]
        added += [connected_info(r) for r in connections.list(user["id"])]
        added.sort(key=lambda d: d["created_at"], reverse=True)
        return listed + added

    # --- connected databases ------------------------------------------------------------------

    @routes.post("/api/databases/connect/test", dependencies=[CONNECTION_LIMIT])
    def test_connection(request: ConnectionIn, user: User) -> dict[str, Any]:
        """Connect once and report the server version, the tables found and any warnings."""
        try:
            return connections.check(request.info())
        except (SQLExecutionError, ValueError) as exc:
            raise connect_error(exc) from exc

    @routes.post("/api/databases/connect", status_code=201, dependencies=[CONNECTION_LIMIT])
    def connect_database(request: NewConnectionIn, user: User) -> dict[str, Any]:
        """Check a connection, then save it as a new database only this person can see."""
        try:
            record, report = connections.create(user["id"], request.name, request.info())
        except (SQLExecutionError, ValueError) as exc:
            raise connect_error(exc) from exc
        return {**connected_info(record), "warnings": report["warnings"]}

    def own_connection(user_id: str, database_id: str) -> dict[str, Any]:
        record = connections.get(user_id, database_id) if is_connection_id(database_id) else None
        if record is None:
            raise HTTPException(404, "No such connected database.")
        return record

    @routes.get("/api/databases/{database_id}/connection")
    def get_connection(database_id: str, user: User) -> dict[str, Any]:
        return connection_details(own_connection(user["id"], database_id))

    @routes.post("/api/databases/{database_id}/connection/test", dependencies=[CONNECTION_LIMIT])
    def test_saved_connection(
        database_id: str, request: ConnectionIn, user: User
    ) -> dict[str, Any]:
        """Check changed details before saving them; an empty password keeps the saved one."""
        own_connection(user["id"], database_id)
        try:
            report = connections.check_saved(user["id"], database_id, request.info())
        except (SQLExecutionError, ValueError) as exc:
            raise connect_error(exc) from exc
        assert report is not None
        return report

    @routes.put("/api/databases/{database_id}/connection")
    def update_connection(database_id: str, request: ConnectionIn, user: User) -> dict[str, Any]:
        """Change how to reach a connected database; an empty password keeps the saved one."""
        own_connection(user["id"], database_id)
        try:
            updated = connections.update(
                user["id"], database_id, request.info(), keep_password=not request.password
            )
        except (SQLExecutionError, ValueError) as exc:
            raise connect_error(exc) from exc
        assert updated is not None
        record, report = updated
        service.agent.forget(connections.removed(database_id))  # it may be another database now
        return {**connected_info(record), "warnings": report["warnings"]}

    @routes.post("/api/databases/{database_id}/refresh", status_code=204)
    def refresh_database(database_id: str, user: User) -> None:
        """Re-read a connected database's tables, columns and sample values."""
        own_connection(user["id"], database_id)
        connections.refresh(user["id"], database_id)
        service.agent.forget(connections.removed(database_id))

    # --- uploaded databases -------------------------------------------------------------------

    @routes.post("/api/databases", status_code=201, dependencies=[limited("upload", "uploads")])
    async def upload_database(request: Request, user: User) -> dict[str, Any]:
        """Upload one SQLite file, or CSV/TSV/Excel files (multipart: `files`, optional `name`)."""
        limit_mb = settings.max_upload_mb
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            raise HTTPException(411, "Send the upload with a Content-Length header.")
        if int(length) > limit_mb * 1024 * 1024 + 64 * 1024:  # a little room for form fields
            raise HTTPException(413, f"Uploads are limited to {limit_mb} MB.")
        try:
            form = await request.form(max_files=MAX_FILES, max_fields=5)
        except Exception as exc:  # malformed multipart bodies
            raise HTTPException(400, "The upload could not be read.") from exc
        try:
            files = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
            if not files:
                raise HTTPException(400, "Choose at least one file.")
            name = form.get("name")
            title = name if isinstance(name, str) else ""
            return await run_in_threadpool(create_upload, user["id"], title, files)
        finally:
            await form.close()

    def create_upload(user_id: str, name: str, files: list[UploadFile]) -> dict[str, Any]:
        """Copy the uploaded files to a scratch folder (counting their size, in case the declared
        length was wrong), then convert and store them as one database."""
        limit = settings.max_upload_mb * 1024 * 1024
        scratch_root = settings.data_dir / "uploads"
        scratch_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch_root, prefix=".incoming-") as scratch:
            saved, total = [], 0
            for i, upload in enumerate(files):
                original = upload_name(upload.filename)
                target = Path(scratch) / f"{i}{Path(original).suffix.lower()}"
                with target.open("wb") as out:
                    while chunk := upload.file.read(1 << 20):
                        total += len(chunk)
                        if total > limit:
                            raise HTTPException(413, f"Uploads are limited to {limit >> 20} MB.")
                        out.write(chunk)
                saved.append((original, target))
            try:
                record = uploads.create(user_id, name, saved)
            except UploadError as exc:
                raise HTTPException(400, str(exc)) from exc
            except DatabaseLimitError as exc:
                raise HTTPException(409, str(exc)) from exc
        return uploaded_info(record)

    # --- any database someone added -----------------------------------------------------------

    @routes.patch("/api/databases/{database_id}")
    def rename_database(database_id: str, request: RenameRequest, user: User) -> dict[str, Any]:
        owner = service.added(database_id)
        try:
            found = owner.rename(user["id"], database_id, request.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        record = owner.get(user["id"], database_id) if found else None
        if record is None:
            raise HTTPException(404, "No such database of yours.")
        return added_info(record)

    @routes.delete("/api/databases/{database_id}", status_code=204)
    def delete_database(database_id: str, user: User) -> None:
        """Delete a database you added, with its chats, verified queries and saved choices."""
        gone = service.added(database_id).delete(user["id"], database_id)
        if gone is None:
            raise HTTPException(404, "No such database of yours.")
        service.verified.remove_database(gone, user_id=user["id"])
        service.store.delete_chats_about(user["id"], database_id)
        service.store.forget_choices_about(user["id"], database_id)
        service.agent.forget(gone)

    def own_database(user_id: str, database_id: str) -> tuple[dict[str, Any], Database]:
        """A database this person added (uploaded or connected), with its record."""
        if is_connection_id(database_id):
            record = connections.get(user_id, database_id)
            live = connections.database(user_id, database_id) if record else None
            if record is not None and live is not None:
                return record, live
        else:
            record = uploads.get(user_id, database_id)
            path = uploads.path(user_id, database_id) if record else None
            if record is not None and path is not None:
                return record, SQLiteDatabase(path)
        raise HTTPException(404, "No such database of yours.")

    # --- notes --------------------------------------------------------------------------------

    @routes.get("/api/databases/{database_id}/notes")
    def get_notes(database_id: str, user: User) -> dict[str, Any]:
        record, _ = own_database(user["id"], database_id)
        return notes_from_docs(record["docs"])

    @routes.put("/api/databases/{database_id}/notes")
    def save_notes(database_id: str, notes: NotesIn, user: User) -> dict[str, Any]:
        """Check the notes against the database's tables and the docs rules, then save them."""
        _, database = own_database(user["id"], database_id)
        return store_notes(user["id"], database_id, database, notes)

    @routes.post(
        "/api/databases/{database_id}/describe", dependencies=[limited("upload", "descriptions")]
    )
    def describe_database(
        database_id: str, user: User, own: OwnKeyHeaders, options: DescribeIn | None = None
    ) -> dict[str, Any]:
        """Write and save the notes: a description, example questions, table notes and
        definitions from the model (your own key, else the site's), or plain ones from the table
        names when the model cannot. Notes someone already wrote are kept. With `rename`, an
        upload also takes the model's name for it."""
        record, database = own_database(user["id"], database_id)
        schema = service.agent.schema_for(database)
        statuses = status_columns(database)
        try:
            drafted = draft_notes(service.llm_for(own), schema, statuses)
        except Exception:  # describing never fails: plain notes instead
            drafted = None
        name = drafted.pop("name", "") if drafted else ""
        if name and options and options.rename and is_upload_id(database_id):
            uploads.rename(user["id"], database_id, name)
        current = notes_from_docs(record["docs"])
        plain = add_status_notes(basic_notes(schema), statuses)
        try:
            generated = add_status_notes(drafted, statuses) if drafted else plain
            notes = NotesIn.model_validate(merge_generated(current, generated))
        except ValidationError:  # a draft past the limits: plain notes instead
            drafted = None
            notes = NotesIn.model_validate(merge_generated(current, plain))
        if is_upload_id(database_id):  # a live server's data is current: its today is today
            coverage = service.agent.coverage_for(database)
            dated = default_today(
                notes.model_dump(), coverage.last if coverage else None, date.today()
            )
            notes = NotesIn.model_validate(dated)
        saved = store_notes(user["id"], database_id, database, notes)
        return {**saved, "generated": "model" if drafted else "basic"}

    def status_columns(database: Database) -> list[NonEventColumn]:
        """Status columns whose rows did not go through (none when they cannot be read)."""
        try:
            return find_non_event_columns(database, service.agent.schema_for(database))
        except Exception:  # a hint for the notes: never worth failing over
            return []

    def store_notes(
        user_id: str, database_id: str, database: Database, notes: NotesIn
    ) -> dict[str, Any]:
        """Save `notes` once every table and column they name exists and they make a valid docs
        file; returns them as saved."""
        schema = service.agent.schema_for(database)
        for table, info in notes.tables.items():
            found = schema.table(table)
            if found is None:
                raise HTTPException(400, f"There is no table {table!r}.")
            names = {c.name.lower() for c in found.columns}
            for column in info.columns:
                if column.lower() not in names:
                    raise HTTPException(400, f"Table {table!r} has no column {column!r}.")
        text = dump_docs(docs_from_notes(notes.model_dump()))
        try:
            parse_docs(tomllib.loads(text), "notes")
        except (ConfigError, ValueError) as exc:  # e.g. a glossary option that is not a term
            raise HTTPException(400, str(exc).removeprefix("notes: ")) from exc
        service.added(database_id).set_docs(user_id, database_id, text or None)
        return notes_from_docs(text)

    @routes.post(
        "/api/databases/{database_id}/notes/draft", dependencies=[limited("upload", "drafts")]
    )
    def draft_database_notes(database_id: str, user: User, own: OwnKeyHeaders) -> dict[str, Any]:
        """A first draft of the notes from the model; nothing is saved."""
        _, database = own_database(user["id"], database_id)
        service.require_key(True, own)
        llm = service.llm_for(own)
        statuses = status_columns(database)
        try:
            notes = draft_notes(llm, service.agent.schema_for(database), statuses)
        except ConfigError:
            raise
        except Exception as exc:
            raise model_failure(
                exc,
                service.settings,
                own,
                quota="The model's rate limit or quota is used up.",
                failed="The model could not draft notes ({message}).",
            ) from exc
        if notes is None:
            raise HTTPException(502, "The model's draft could not be used. Please try again.")
        return add_status_notes(notes, statuses)

    # --- schema -------------------------------------------------------------------------------

    @routes.get("/api/schema/{name}")
    def schema(name: str, user: User) -> dict[str, Any]:
        name, database, private = service.database(name, user["id"])
        context = service.agent.context_for(database)
        docs = context.docs
        counts = database.table_rows([t.name for t in context.schema.tables])
        tables = [
            {
                "name": t.name,
                "description": docs.tables.get(t.name.lower(), ""),
                "rows": counts[t.name],
                "columns": [
                    {
                        "name": c.name,
                        "type": c.type,
                        "primary_key": c.primary_key,
                        "not_null": c.not_null,
                        "unique": c.unique,
                        "note": docs.columns.get((t.name.lower(), c.name.lower()), ""),
                    }
                    for c in t.columns
                ],
                "foreign_keys": [
                    {"column": fk.column, "ref_table": fk.ref_table, "ref_column": fk.ref_column}
                    for fk in t.foreign_keys
                ],
            }
            for t in context.schema.tables
        ]
        glossary = [
            {
                "term": g.term,
                "definition": g.definition,
                "aliases": list(g.aliases),
                "sql": g.sql,
                "options": list(g.options),
            }
            for g in docs.glossary
        ]
        return {
            "name": name,
            "private": private,
            "rows_estimated": not isinstance(database, SQLiteDatabase),  # live servers' statistics
            "description": docs.description,
            "examples": list(docs.examples),
            "today": docs.today.isoformat() if docs.today else None,
            "currency": docs.currency or None,
            "tables": tables,
            "glossary": glossary,
        }

    return routes

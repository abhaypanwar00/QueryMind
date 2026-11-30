"""HTTP API: `querymind serve` runs it with uvicorn; interactive docs are served at /docs.

    GET    /api/health              status, models and databases
    GET    /api/databases           shared databases and the ones you uploaded
    POST   /api/databases           upload a SQLite, CSV or Excel file as a new database
    PATCH  /api/databases/{id}      rename an uploaded database
    DELETE /api/databases/{id}      delete it, with its verified queries
    GET    /api/databases/{id}/notes        its description, column notes, glossary, examples
    PUT    /api/databases/{id}/notes        save them
    POST   /api/databases/{id}/notes/draft  a first draft from the model, to review and save
    GET    /api/schema/{database}   tables, columns, notes and glossary
    POST   /api/ask                 answer a question (or ask a clarifying question, or decline)
    POST   /api/feedback            thumbs up saves a verified query; thumbs down is logged
    GET    /api/verified            list verified queries
    DELETE /api/verified/{id}       remove one

Shared databases are fixed when the server starts and are addressed by name; uploaded ones by
their id, and only for the person who uploaded them. A request can never make the server open an
arbitrary file.
"""

from __future__ import annotations

import csv
import io
import json
import queue
import tempfile
import threading
import tomllib
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile

from querymind.agent import AgentPipeline, OnStep
from querymind.auth import PROVIDER_LABELS, current_user, install_auth, optional_user
from querymind.charts import suggest_chart
from querymind.clarify import MAX_CLARIFICATIONS, with_clarifications
from querymind.config import ConfigError, ModelSpec, Settings
from querymind.conversation import HistoryTurn
from querymind.critic import check_query, static_issues
from querymind.databases import DatabaseLimitError, UploadedDatabases
from querymind.docs import dump_docs, parse_docs
from querymind.filestore import build_file_store
from querymind.ingest import MAX_FILES, UploadError
from querymind.llm import UserModels, is_rate_limit_error
from querymind.models import DEFAULT_MEMORY, MAX_MEMORY, recommend_for_provider, recommend_memory
from querymind.notes import docs_from_notes, draft_notes, notes_from_docs
from querymind.providers import PROVIDERS, KeyCheckError, list_models
from querymind.sandbox import SQLExecutionError, connect_readonly, execute_readonly
from querymind.schema import quote_identifier
from querymind.store import LOCAL_USER_ID, AppStore, DemoLimitReached
from querymind.verified import VerifiedStore, db_key

# A route parameter of this type receives the signed-in user (401 when nobody is signed in).
User = Annotated[dict[str, Any], Depends(current_user)]

MAX_RESULT_ROWS = 500
MAX_EXPORT_ROWS = 100_000


# --- request and response models --------------------------------------------------------------


class HistoryItem(BaseModel):
    """An earlier question in the conversation and what was answered."""

    question: str = Field(min_length=1, max_length=2000, description="as QueryMind understood it")
    sql: str | None = Field(default=None, max_length=20_000)
    columns: list[str] = Field(default_factory=list, max_length=100)
    rows: list[list[Any]] = Field(default_factory=list, max_length=5, description="first rows")
    row_count: int = Field(default=0, ge=0)
    summary: str = Field(default="", max_length=2000)

    def to_turn(self) -> HistoryTurn:
        return HistoryTurn(
            question=self.question,
            sql=self.sql,
            columns=tuple(self.columns),
            rows=tuple(tuple(row) for row in self.rows),
            row_count=self.row_count,
            summary=self.summary,
        )


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    database: str | None = Field(default=None, description="default: the first database")
    clarifications: list[str] = Field(
        default_factory=list,
        max_length=MAX_CLARIFICATIONS + 1,
        description="answers to earlier clarifying questions, in order",
    )
    history: list[HistoryItem] = Field(
        default_factory=list,
        max_length=MAX_MEMORY,
        description="earlier questions in this conversation, oldest first, for follow-ups",
    )


class OptionOut(BaseModel):
    label: str
    description: str = ""


class ClarificationOut(BaseModel):
    question: str
    options: list[OptionOut]


class ExplanationOut(BaseModel):
    summary: str
    steps: list[str]
    assumptions: list[str]


class ChartOut(BaseModel):
    type: Literal["metric", "line", "bar"]
    x: str | None
    y: list[str]


class AskResponse(BaseModel):
    status: Literal["answered", "clarify", "declined"]
    question: str
    interpreted_question: str | None = Field(
        default=None, description="a follow-up rewritten to stand on its own"
    )
    demo_remaining: int | None = Field(
        default=None, description="free demo questions left today (None: not using the demo)"
    )
    database: str
    clarifications: list[str]
    sql: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    chart: ChartOut | None = None
    explanation: ExplanationOut | None = None
    clarification: ClarificationOut | None = None
    message: str | None = Field(default=None, description="why the question was declined")
    checks_passed: bool = Field(
        default=False, description="false when no query passed every check and this is a best try"
    )
    check_notes: str | None = None
    warnings: list[str] = Field(default_factory=list)
    verified: bool = False
    attempts: int = 0
    latency_ms: int = 0


class ModelsRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=40)


@dataclass(frozen=True)
class OwnKey:
    """A person's own model and key for one request (never stored or logged)."""

    spec: ModelSpec
    key: str

    @property
    def label(self) -> str:
        info = PROVIDERS.get(self.spec.provider)
        return info.label if info else self.spec.provider


def own_key(
    key: Annotated[str | None, Header(alias="X-QueryMind-Key")] = None,
    model: Annotated[str | None, Header(alias="X-QueryMind-Model")] = None,
) -> OwnKey | None:
    """The model and key from the request headers, if the person sent their own."""
    if not key:
        return None
    if not model:
        raise HTTPException(400, "Choose a model for your key (the X-QueryMind-Model header).")
    try:
        spec = ModelSpec.parse(model, "X-QueryMind-Model")
    except ConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    return OwnKey(spec, key)


OwnKeyHeaders = Annotated[OwnKey | None, Depends(own_key)]


class ExportRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=20_000)
    database: str | None = None


class FeedbackRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    sql: str = Field(min_length=1, max_length=20_000)
    rating: Literal["up", "down"]
    database: str | None = None
    clarifications: list[str] = Field(default_factory=list, max_length=MAX_CLARIFICATIONS + 1)
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    saved: bool
    verified_id: int | None = None


class ChatIn(BaseModel):
    database: str = Field(min_length=1, max_length=200)
    title: str = Field(default="New chat", max_length=300)
    turns: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class RenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class TableNotesIn(BaseModel):
    description: str = Field(default="", max_length=1000)
    columns: dict[str, Annotated[str, Field(max_length=500)]] = Field(default_factory=dict)


class TermIn(BaseModel):
    term: str = Field(max_length=100)
    definition: str = Field(default="", max_length=1000)
    aliases: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list)
    sql: str = Field(default="", max_length=2000)
    options: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list)


class NotesIn(BaseModel):
    """Notes for an uploaded database (see querymind.notes for the shape)."""

    description: str = Field(default="", max_length=2000)
    today: str | None = Field(default=None, max_length=10, description="YYYY-MM-DD")
    examples: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=10
    )
    tables: dict[str, TableNotesIn] = Field(default_factory=dict)
    glossary: list[TermIn] = Field(default_factory=list, max_length=50)


class VerifiedOut(BaseModel):
    id: int
    database: str
    question: str
    sql: str
    created_at: str


# --- service ------------------------------------------------------------------------------------


class Target(NamedTuple):
    key: str  # what requests call it: a shared database's name or an uploaded one's id
    path: Path  # the SQLite file queries run on
    uploaded: bool


@dataclass
class Service:
    settings: Settings
    agent: AgentPipeline
    databases: dict[str, Path]  # shared databases: name -> SQLite file
    verified: VerifiedStore  # stored in the app database
    store: AppStore  # accounts, chats, uploaded databases, feedback, demo usage
    user_models: UserModels | None = None  # models on people's own keys; created when missing
    uploads: UploadedDatabases | None = None  # created from the settings when missing

    def database(self, name: str | None, user_id: str = LOCAL_USER_ID) -> Target:
        """A shared database by name, or one of `user_id`'s uploads by id (404 otherwise)."""
        if name is None:
            if not self.databases:
                raise HTTPException(503, "No databases are configured.")
            name = next(iter(self.databases))
        if name in self.databases:
            return Target(name, self.databases[name], uploaded=False)
        if self.uploads is not None:
            path = self.uploads.path(user_id, name)
            if path is not None:
                return Target(name, path, uploaded=True)
        raise HTTPException(404, f"Unknown database {name!r}.")


def database_names(paths: Sequence[Path]) -> dict[str, Path]:
    """Name each database after its file (retail.sqlite -> retail)."""
    names: dict[str, Path] = {}
    for path in paths:
        if not path.is_file():
            raise ConfigError(f"Database not found: {path}")
        if path.stem in names:
            raise ConfigError(f"Two databases are named {path.stem!r}; rename one file.")
        names[path.stem] = path
    return names


def build_service(settings: Settings, db_paths: Sequence[Path]) -> Service:
    """The full agent (clarify, explain, verified queries, drift detection) with fallback."""
    from querymind.agent import build_system
    from querymind.drift import SchemaRegistry
    from querymind.llm import get_llm

    index_dir = settings.cache_dir / "index" if settings.cache_dir else None
    state = settings.cache_dir / "schema_state.json" if settings.cache_dir else None
    store = AppStore(settings.app_db_url)
    store.import_legacy(settings.data_dir)
    verified = VerifiedStore(store)
    agent = build_system(
        "agent",
        get_llm(settings),
        index_dir,
        clarify=True,
        explain=True,
        verified=verified,
        registry=SchemaRegistry(state) if state else None,
    )
    return Service(settings, agent, database_names(db_paths), verified, store)


def _brief(exc: Exception, limit: int = 160) -> str:
    """The error type and the start of its first line: provider errors can embed whole replies."""
    first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    if len(first) > limit:
        first = first[: limit - 1] + "…"
    return f"{type(exc).__name__}: {first}" if first else type(exc).__name__


def _json_value(value: Any) -> Any:
    return f"<{len(value)} bytes>" if isinstance(value, bytes) else value


def _uploaded_info(record: dict[str, Any]) -> dict[str, Any]:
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


def _upload_name(filename: str | None) -> str:
    """The file's own name, without any folders a browser or client may send."""
    return Path((filename or "").replace("\\", "/")).name or "upload"


def create_app(service: Service, ui_dir: Path | None = None) -> FastAPI:
    """The API; with `ui_dir` (the built frontend), the web app is served at / as well."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        service.store.close()

    app = FastAPI(
        title="QueryMind",
        version=version("querymind"),
        description="Ask questions about your SQLite databases in plain English.",
        lifespan=lifespan,
    )
    settings = service.settings
    if service.user_models is None:
        service.user_models = UserModels(settings)
    if service.uploads is None:
        service.uploads = UploadedDatabases(
            service.store,
            build_file_store(settings),
            settings.data_dir / "uploads",
            max_databases=settings.max_databases,
            max_storage_bytes=settings.max_storage_mb * 1024 * 1024,
        )
    uploads = service.uploads
    app.state.service = service
    install_auth(app, service.settings)
    signed_in = Depends(current_user)

    @app.exception_handler(ConfigError)
    def config_error(request: Any, exc: ConfigError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        settings = service.settings
        fallback = settings.fallback_model
        memory = recommend_memory(settings.primary_model, settings.plan)
        return {
            "status": "ok",
            "version": version("querymind"),
            "primary_model": str(settings.primary_model),
            "fallback_model": str(fallback) if fallback else None,
            "databases": list(service.databases),
            "uploads": {
                "max_upload_mb": settings.max_upload_mb,
                "max_databases": settings.max_databases,
                "max_storage_mb": settings.max_storage_mb,
            },
            "memory": {
                "recommended": memory.turns,
                "reason": memory.reason,
                "default": DEFAULT_MEMORY,
                "max": MAX_MEMORY,
                "plan": settings.plan,
            },
        }

    @app.get("/api/me")
    def me(request: Request) -> dict[str, Any]:
        """Whether sign-in is on, who is signed in, and how to sign in."""
        user = optional_user(request)
        settings = service.settings
        providers = [
            {"id": p, "label": PROVIDER_LABELS[p], "login_url": f"/auth/{p}/login"}
            for p in settings.oauth
        ]
        demo = None
        if settings.auth and user is not None:
            remaining = service.store.demo_remaining(
                user["id"], datetime.now(UTC).date(), settings.demo_daily_limit
            )
            demo = {"limit": settings.demo_daily_limit, "remaining": remaining}
        return {
            "auth_enabled": settings.auth,
            "user": user,
            "providers": providers if settings.auth else [],
            "demo": demo,
        }

    @app.get("/api/providers", dependencies=[signed_in])
    def providers() -> list[dict[str, Any]]:
        """Providers people can bring a key for, with memory advice for free and paid plans."""

        def advice(provider: str, plan: str) -> dict[str, Any]:
            recommendation = recommend_for_provider(provider, plan)
            return {"turns": recommendation.turns, "reason": recommendation.reason}

        return [
            {
                "id": info.id,
                "label": info.label,
                "key_url": info.key_url,
                "free_tier": info.free_tier,
                "memory": {"free": advice(info.id, "free"), "paid": advice(info.id, "paid")},
            }
            for info in PROVIDERS.values()
        ]

    @app.post("/api/models", dependencies=[signed_in])
    def models(
        request: ModelsRequest,
        key: Annotated[str | None, Header(alias="X-QueryMind-Key")] = None,
    ) -> dict[str, Any]:
        """Check a key by listing the models it can use (the key is not stored)."""
        if not key:
            raise HTTPException(400, "Send the key in the X-QueryMind-Key header.")
        try:
            found = list_models(request.provider, key)
        except KeyCheckError as exc:
            raise HTTPException(400, str(exc).replace(key, "[your key]")) from exc
        return {"models": found.models, "suggested": found.suggested}

    @app.get("/api/databases")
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
        return listed + [_uploaded_info(r) for r in uploads.list(user["id"])]

    @app.post("/api/databases", status_code=201)
    async def upload_database(request: Request, user: User) -> dict[str, Any]:
        """Upload one SQLite file, or CSV/TSV/Excel files (multipart: `files`, optional `name`)."""
        limit_mb = settings.max_upload_mb
        too_big = HTTPException(413, f"Uploads are limited to {limit_mb} MB.")
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            raise HTTPException(411, "Send the upload with a Content-Length header.")
        if int(length) > limit_mb * 1024 * 1024 + 64 * 1024:  # a little room for form fields
            raise too_big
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
            return await run_in_threadpool(_create_upload, user["id"], title, files)
        finally:
            await form.close()

    def _create_upload(user_id: str, name: str, files: list[UploadFile]) -> dict[str, Any]:
        limit = settings.max_upload_mb * 1024 * 1024
        scratch_root = settings.data_dir / "uploads"
        scratch_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch_root, prefix=".incoming-") as scratch:
            saved, total = [], 0
            for i, upload in enumerate(files):
                original = _upload_name(upload.filename)
                target = Path(scratch) / f"{i}{Path(original).suffix.lower()}"
                with target.open("wb") as out:
                    while chunk := upload.file.read(1 << 20):
                        total += len(chunk)
                        if total > limit:  # counted, in case the declared length was wrong
                            raise HTTPException(413, f"Uploads are limited to {limit >> 20} MB.")
                        out.write(chunk)
                saved.append((original, target))
            try:
                record = uploads.create(user_id, name, saved)
            except UploadError as exc:
                raise HTTPException(400, str(exc)) from exc
            except DatabaseLimitError as exc:
                raise HTTPException(409, str(exc)) from exc
        return _uploaded_info(record)

    @app.patch("/api/databases/{database_id}")
    def rename_database(database_id: str, request: RenameRequest, user: User) -> dict[str, Any]:
        try:
            found = uploads.rename(user["id"], database_id, request.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        record = uploads.get(user["id"], database_id) if found else None
        if record is None:
            raise HTTPException(404, "No such uploaded database.")
        return _uploaded_info(record)

    @app.delete("/api/databases/{database_id}", status_code=204)
    def delete_database(database_id: str, user: User) -> None:
        """Delete an uploaded database with its chats and verified queries."""
        path = uploads.delete(user["id"], database_id)
        if path is None:
            raise HTTPException(404, "No such uploaded database.")
        service.verified.remove_database(path, user_id=user["id"])
        service.store.delete_chats_about(user["id"], database_id)
        service.agent.forget(path)

    def _own_upload(user_id: str, database_id: str) -> tuple[dict[str, Any], Path]:
        record = uploads.get(user_id, database_id)
        path = uploads.path(user_id, database_id) if record else None
        if record is None or path is None:
            raise HTTPException(404, "No such uploaded database.")
        return record, path

    @app.get("/api/databases/{database_id}/notes")
    def get_notes(database_id: str, user: User) -> dict[str, Any]:
        record, _ = _own_upload(user["id"], database_id)
        return notes_from_docs(record["docs"])

    @app.put("/api/databases/{database_id}/notes")
    def save_notes(database_id: str, notes: NotesIn, user: User) -> dict[str, Any]:
        """Check the notes against the database's tables and the docs rules, then save them."""
        _, path = _own_upload(user["id"], database_id)
        schema = service.agent.schema_for(path)
        for table, info in notes.tables.items():
            found = schema.table(table)
            if found is None:
                raise HTTPException(400, f"There is no table {table!r}.")
            names = {c.name.lower() for c in found.columns}
            for column in info.columns:
                if column.lower() not in names:
                    raise HTTPException(400, f"Table {table!r} has no column {column!r}.")
        data = docs_from_notes(notes.model_dump())
        text = dump_docs(data)
        try:
            parse_docs(tomllib.loads(text), "notes")
        except (ConfigError, ValueError) as exc:  # e.g. a glossary option that is not a term
            raise HTTPException(400, str(exc).removeprefix("notes: ")) from exc
        uploads.set_docs(user["id"], database_id, text or None)
        return notes_from_docs(text)

    @app.post("/api/databases/{database_id}/notes/draft")
    def draft_database_notes(database_id: str, user: User, own: OwnKeyHeaders) -> dict[str, Any]:
        """A first draft of the notes from the model; nothing is saved."""
        _, path = _own_upload(user["id"], database_id)
        _check_key(True, own)
        llm = service.user_models.get(own.spec, own.key) if own else service.agent.llm
        try:
            notes = draft_notes(llm, service.agent.schema_for(path))
        except ConfigError:
            raise
        except Exception as exc:
            if is_rate_limit_error(exc):
                raise HTTPException(429, "The model's rate limit or quota is used up.") from exc
            message = _brief(exc)
            if own:
                message = message.replace(own.key, "[your key]")
            raise HTTPException(502, f"The model could not draft notes ({message}).") from exc
        if notes is None:
            raise HTTPException(502, "The model's draft could not be used. Please try again.")
        return notes

    @app.get("/api/schema/{name}")
    def schema(name: str, user: User) -> dict[str, Any]:
        name, path, uploaded = service.database(name, user["id"])
        context = service.agent.context_for(path)
        docs = context.docs
        with closing(connect_readonly(path)) as conn:
            counts = {
                t.name: conn.execute(f"SELECT COUNT(*) FROM {quote_identifier(t.name)}").fetchone()[
                    0
                ]
                for t in context.schema.tables
            }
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
            "uploaded": uploaded,
            "description": docs.description,
            "examples": list(docs.examples),
            "today": docs.today.isoformat() if docs.today else None,
            "tables": tables,
            "glossary": glossary,
        }

    def _check_key(uploaded: bool, own: OwnKey | None) -> None:
        """The free demo covers the shared databases; your own uploads need your own key."""
        if uploaded and own is None and settings.auth:
            raise HTTPException(
                403, "Add your own API key in Settings to ask about databases you upload."
            )

    def answer(
        request: AskRequest,
        user: dict[str, Any],
        own: OwnKey | None = None,
        on_step: OnStep | None = None,
    ) -> AskResponse:
        name, path, uploaded = service.database(request.database, user["id"])
        _check_key(uploaded, own)
        llm = service.user_models.get(own.spec, own.key) if own else None
        demo_remaining = None
        if own is None and service.settings.auth:  # the server's key: the free demo allowance
            try:
                demo_remaining = service.store.use_demo(
                    user["id"],
                    datetime.now(UTC).date(),
                    user_limit=service.settings.demo_daily_limit,
                    global_limit=service.settings.demo_global_limit,
                )
            except DemoLimitReached as exc:
                raise HTTPException(429, str(exc)) from exc
        try:
            prediction = service.agent.predict(
                request.question,
                path,
                clarifications=request.clarifications,
                on_step=on_step,
                history=[item.to_turn() for item in request.history],
                user_id=user["id"],
                llm=llm,
            )
        except ConfigError:
            raise
        except Exception as exc:
            if is_rate_limit_error(exc):
                detail = (
                    f"Your {own.label} key has reached its rate limit or quota. Wait a minute, "
                    "or check your plan with the provider."
                    if own
                    else "The language model's request quota is used up. Try again later, or "
                    "add your own API key in Settings."
                )
                raise HTTPException(429, detail) from exc
            message = _brief(exc)
            if own:
                message = message.replace(own.key, "[your key]")
            raise HTTPException(
                502, f"The language model request failed ({message}). Please try again."
            ) from exc

        base = {
            "question": request.question,
            "database": name,
            "clarifications": request.clarifications,
            "warnings": list(prediction.warnings),
            "attempts": prediction.attempts,
            "latency_ms": round(prediction.latency_s * 1000),
            "interpreted_question": prediction.interpreted_question,
            "demo_remaining": demo_remaining,
        }
        if prediction.clarification is not None:
            clarification = ClarificationOut(
                question=prediction.clarification.question,
                options=[
                    OptionOut(label=o.label, description=o.description)
                    for o in prediction.clarification.options
                ],
            )
            return AskResponse(status="clarify", clarification=clarification, **base)
        if prediction.abstained or prediction.sql is None:
            message = prediction.error or "This question could not be answered."
            return AskResponse(status="declined", message=message, **base)

        try:
            result = execute_readonly(path, prediction.sql, max_rows=MAX_RESULT_ROWS)
        except SQLExecutionError as exc:
            return AskResponse(
                status="declined", sql=prediction.sql, message=f"The query failed: {exc}", **base
            )
        chart = suggest_chart(result.columns, result.rows)
        explanation = prediction.explanation
        return AskResponse(
            status="answered",
            sql=prediction.sql,
            columns=list(result.columns),
            rows=[[_json_value(v) for v in row] for row in result.rows],
            row_count=len(result.rows),
            truncated=result.truncated,
            chart=ChartOut(type=chart.type, x=chart.x, y=list(chart.y)) if chart else None,
            explanation=ExplanationOut(
                summary=explanation.summary,
                steps=list(explanation.steps),
                assumptions=list(explanation.assumptions),
            )
            if explanation
            else None,
            checks_passed=prediction.error is None,
            check_notes=prediction.error,
            verified=prediction.verified,
            **base,
        )

    @app.post("/api/ask")
    def ask(request: AskRequest, user: User, own: OwnKeyHeaders) -> AskResponse:
        return answer(request, user, own)

    @app.post("/api/ask/stream")
    def ask_stream(request: AskRequest, user: User, own: OwnKeyHeaders) -> StreamingResponse:
        """Like /api/ask, but sends each step as a server-sent event, then the answer.

        Events: `step` ({step, label, attempt?}) while working, then one `result` (the AskResponse)
        or one `error` ({status, detail}).
        """
        # An unknown database or a missing key: a plain error response, before streaming.
        _check_key(service.database(request.database, user["id"]).uploaded, own)
        events: queue.Queue[tuple[str, Any] | None] = queue.Queue()

        def work() -> None:
            try:
                response = answer(
                    request, user, own, on_step=lambda step: events.put(("step", step))
                )
                events.put(("result", response.model_dump()))
            except HTTPException as exc:
                events.put(("error", {"status": exc.status_code, "detail": exc.detail}))
            except ConfigError as exc:
                events.put(("error", {"status": 503, "detail": str(exc)}))
            except Exception as exc:  # reported to the client instead of dropping the stream
                detail = f"Unexpected error ({_brief(exc)})."
                events.put(("error", {"status": 500, "detail": detail}))
            finally:
                events.put(None)

        threading.Thread(target=work, daemon=True).start()

        def stream() -> Iterator[str]:
            while (item := events.get()) is not None:
                kind, data = item
                yield f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)

    @app.post("/api/export")
    def export(request: ExportRequest, user: User) -> Response:
        """The full result of a query as CSV (up to MAX_EXPORT_ROWS rows), for downloading."""
        name, path, _ = service.database(request.database, user["id"])
        problems = static_issues(request.sql, service.agent.context_for(path).schema)
        if problems:
            raise HTTPException(400, "; ".join(problems))
        try:
            result = execute_readonly(path, request.sql, max_rows=MAX_EXPORT_ROWS)
        except SQLExecutionError as exc:
            raise HTTPException(400, str(exc)) from exc
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(result.columns)
        writer.writerows([_json_value(v) for v in row] for row in result.rows)
        headers = {"Content-Disposition": f'attachment; filename="{name}-result.csv"'}
        if result.truncated:
            headers["X-QueryMind-Truncated"] = str(MAX_EXPORT_ROWS)
        return Response(buffer.getvalue(), media_type="text/csv", headers=headers)

    @app.post("/api/feedback")
    def feedback(request: FeedbackRequest, user: User) -> FeedbackResponse:
        name, path, _ = service.database(request.database, user["id"])
        if request.rating == "down":
            service.store.add_feedback(
                user["id"],
                database=name,
                question=request.question,
                clarifications=request.clarifications,
                sql=request.sql,
                rating=request.rating,
                comment=request.comment,
            )
            return FeedbackResponse(saved=True)
        context = service.agent.context_for(path)
        problems = check_query(path, request.sql, context.schema)
        if problems:
            raise HTTPException(400, "Not saved: " + "; ".join(problems))
        question = with_clarifications(request.question, request.clarifications)
        query_id = service.verified.add(
            path, question, request.sql, context.fingerprint, user_id=user["id"]
        )
        return FeedbackResponse(saved=True, verified_id=query_id)

    @app.get("/api/verified")
    def list_verified(user: User, database: str | None = Query(default=None)) -> list[VerifiedOut]:
        by_key = {db_key(p): n for n, p in service.databases.items()}
        by_key |= {db_key(uploads.path_for(r)): r["id"] for r in uploads.list(user["id"])}
        path = service.database(database, user["id"]).path if database else None
        return [
            VerifiedOut(
                id=q.id,
                database=by_key.get(q.db, q.db),
                question=q.question,
                sql=q.sql,
                created_at=q.created_at,
            )
            for q in service.verified.list(path, user_id=user["id"])
            if q.db in by_key
        ]

    @app.delete("/api/verified/{query_id}", status_code=204)
    def delete_verified(query_id: int, user: User) -> None:
        if not service.verified.remove(query_id, user_id=user["id"]):
            raise HTTPException(404, f"No verified query #{query_id}.")

    # --- chats and account ----------------------------------------------------------------

    @app.get("/api/chats")
    def list_chats(user: User) -> list[dict[str, Any]]:
        return service.store.list_chats(user["id"])

    @app.get("/api/chats/{chat_id}")
    def get_chat(chat_id: str, user: User) -> dict[str, Any]:
        chat = service.store.get_chat(user["id"], chat_id)
        if chat is None:
            raise HTTPException(404, "No such chat.")
        return chat

    @app.put("/api/chats/{chat_id}", status_code=204)
    def save_chat(chat_id: str, chat: ChatIn, user: User) -> None:
        try:
            service.store.save_chat(user["id"], {"id": chat_id, **chat.model_dump()})
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(413, str(exc)) from exc

    @app.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: str, user: User) -> None:
        if not service.store.delete_chat(user["id"], chat_id):
            raise HTTPException(404, "No such chat.")

    @app.delete("/api/account", status_code=204)
    def delete_account(request: Request, user: User) -> None:
        """Delete the signed-in account and everything it owns, then sign out."""
        if user["id"] == LOCAL_USER_ID:
            raise HTTPException(400, "Without sign-in there is no account to delete.")
        for path in uploads.delete_all(user["id"]):
            service.agent.forget(path)
        service.store.delete_user(user["id"])
        request.session.clear()

    if ui_dir is not None:  # mounted last, so /api routes take precedence
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")
    return app

"""HTTP API: `querymind serve` runs it with uvicorn; interactive docs are served at /docs.

    GET    /api/health              status, models and databases
    GET    /api/databases           shared databases, then the ones you added
    POST   /api/databases           upload a SQLite, CSV or Excel file as a new database
    POST   /api/databases/connect/test  check a MySQL or PostgreSQL connection
    POST   /api/databases/connect   save a connection as a new database
    GET/PUT /api/databases/{id}/connection  its details (never the password); change them
    POST   /api/databases/{id}/connection/test  check changed details before saving them
    POST   /api/databases/{id}/refresh      re-read a connected database's structure
    PATCH  /api/databases/{id}      rename a database you added
    DELETE /api/databases/{id}      delete it, with its chats and verified queries
    GET    /api/databases/{id}/notes        its description, column notes, glossary, examples
    PUT    /api/databases/{id}/notes        save them
    POST   /api/databases/{id}/notes/draft  a first draft from the model, to review and save
    GET    /api/schema/{database}   tables, columns, notes and glossary
    POST   /api/ask                 answer a question (or ask a clarifying question, or decline)
    POST   /api/feedback            thumbs up saves a verified query; thumbs down is logged
    GET    /api/verified            list verified queries
    DELETE /api/verified/{id}       remove one

Shared databases are fixed when the server starts and are addressed by name; uploaded and
connected ones by their id, and only for the person who added them. A request can never make the
server open an arbitrary file, and connections pass the network guard (querymind.netguard).
"""

from __future__ import annotations

import json
import logging
import queue
import tempfile
import threading
import tomllib
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.datastructures import UploadFile
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import Scope

from querymind.agent import STEP_LABELS, AgentPipeline, OnStep
from querymind.auth import PROVIDER_LABELS, current_user, install_auth, optional_user
from querymind.charts import suggest_chart
from querymind.clarify import MAX_CLARIFICATIONS, with_clarifications
from querymind.config import ConfigError, ModelSpec, Settings
from querymind.connections import ConnectedDatabases, connection_key, info_from
from querymind.conversation import HistoryTurn
from querymind.critic import check_query, static_issues
from querymind.databases import DatabaseLimitError, UploadedDatabases
from querymind.docs import dump_docs, mentioned_terms, parse_docs, render_glossary
from querymind.engines import Database, DatabaseUnavailableError, SQLiteDatabase, count_rows
from querymind.exports import export_file, file_name, plain_value
from querymind.filestore import build_file_store
from querymind.ingest import MAX_FILES, UploadError
from querymind.live import ConnectionInfo
from querymind.llm import UserModels, is_model_missing_error, is_rate_limit_error
from querymind.models import DEFAULT_MEMORY, MAX_MEMORY, recommend_for_provider, recommend_memory
from querymind.notes import (
    basic_notes,
    docs_from_notes,
    draft_notes,
    merge_generated,
    notes_from_docs,
)
from querymind.privacy import render_privacy_page
from querymind.providers import PROVIDERS, KeyCheckError, list_models
from querymind.ratelimit import Limits, check, visitor
from querymind.refine import Answered, suggest_change, suggest_follow_ups
from querymind.sandbox import QueryResult, SQLExecutionError
from querymind.schema import ENGINE_NAMES
from querymind.security import install_security_headers
from querymind.store import LOCAL_USER_ID, AppStore, DemoLimitReached
from querymind.titles import generate_title
from querymind.verified import VerifiedStore, db_key

# A route parameter of this type receives the signed-in user (401 when nobody is signed in).
User = Annotated[dict[str, Any], Depends(current_user)]

logger = logging.getLogger(__name__)


class ClientGone(Exception):
    """The browser stopped listening (Stop, or the page closed): the work ends at its next step."""


def step_sender(events: queue.Queue[Any], gone: threading.Event) -> Callable[[Any], None]:
    """A progress callback that passes each step to the stream, or ends the work once the client
    has gone, so no further model calls are made for an answer nobody will see."""

    def send(step: Any) -> None:
        if gone.is_set():
            raise ClientGone
        events.put(("step", step))

    return send


async def sse_events(events: queue.Queue[Any], gone: threading.Event) -> AsyncIterator[str]:
    """The stream's events as server-sent-event text, until `None`. When the client disconnects the
    server closes this generator, and `gone` tells the work to stop."""
    try:
        while (item := await run_in_threadpool(events.get)) is not None:
            kind, data = item
            yield f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"
    finally:
        gone.set()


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
    assumptions: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=10, description="what the answer assumed"
    )
    clarifications: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=5, description="options the user chose when asked"
    )
    asked: str = Field(
        default="", max_length=1000, description="a clarifying question no option answered yet"
    )

    def to_turn(self) -> HistoryTurn:
        return HistoryTurn(
            question=self.question,
            sql=self.sql,
            columns=tuple(self.columns),
            rows=tuple(tuple(row) for row in self.rows),
            row_count=self.row_count,
            summary=self.summary,
            assumptions=tuple(self.assumptions),
            clarifications=tuple(self.clarifications),
            asked=self.asked,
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
    title: bool = Field(
        default=False,
        description="streaming only: also suggest a short title (for a chat's first question)",
    )


class OptionOut(BaseModel):
    label: str
    description: str = ""


class ClarificationOut(BaseModel):
    question: str
    options: list[OptionOut]


class ExplanationOut(BaseModel):
    summary: str
    title: str = Field(default="", description="a short name for the result")
    steps: list[str]
    assumptions: list[str]


class ChartOut(BaseModel):
    type: Literal["metric", "line", "bar", "pie"]
    x: str | None
    y: list[str]
    options: list[str] = Field(default_factory=list, description="every chart type that fits")


class AskResponse(BaseModel):
    status: Literal["answered", "clarify", "declined", "explained"]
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
    total_rows: int | None = Field(
        default=None, description="rows in the full result (None when it could not be counted)"
    )
    chart: ChartOut | None = None
    explanation: ExplanationOut | None = None
    explanation_pending: bool = Field(
        default=False, description="the explanation follows as its own event (streaming only)"
    )
    clarification: ClarificationOut | None = None
    message: str | None = Field(
        default=None,
        description="why the question was declined, or how an earlier answer was worked out",
    )
    suggested_question: str | None = Field(
        default=None, description="with explained: a question that asks for another calculation"
    )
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
    format: Literal["csv", "xlsx", "json", "sqlite"] = "csv"
    title: str | None = Field(default=None, max_length=300, description="names the file")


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


class AnsweredIn(BaseModel):
    """An answer as the person saw it, for "Retry" and follow-up suggestions."""

    question: str = Field(min_length=1, max_length=2000)
    database: str | None = None
    understood: str | None = Field(default=None, max_length=2000)
    sql: str | None = Field(default=None, max_length=20_000)
    summary: str = Field(default="", max_length=2000)
    assumptions: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=10
    )


class ChangeOut(BaseModel):
    question: str
    options: list[OptionOut]


class FollowUpsOut(BaseModel):
    questions: list[str]


class ChatPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    pinned: bool | None = None


class RenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ConnectionIn(BaseModel):
    """How to reach a MySQL or PostgreSQL database."""

    model_config = ConfigDict(populate_by_name=True)

    engine: Literal["mysql", "postgres"]
    host: str = Field(min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535, description="default: 3306 or 5432")
    database: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(default="", max_length=1000)
    db_schema: str = Field(
        default="", max_length=200, alias="schema", description="PostgreSQL only (default public)"
    )
    ssl: Literal["require", "verify", "disable"] = "require"

    def info(self) -> ConnectionInfo:
        return info_from(
            self.engine,
            self.host,
            self.port,
            self.database,
            self.username,
            self.password,
            self.db_schema,
            self.ssl,
        )


class NewConnectionIn(ConnectionIn):
    name: str = Field(default="", max_length=200, description="default: the database name")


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


class DescribeIn(BaseModel):
    """`rename`: also replace the database's name with the model's (for an upload nobody named)."""

    rename: bool = False


class VerifiedOut(BaseModel):
    id: int
    database: str
    question: str
    sql: str
    created_at: str


# --- service ------------------------------------------------------------------------------------


class Target(NamedTuple):
    key: str  # what requests call it: a shared database's name, or an added one's id
    database: Database  # where queries run
    private: bool  # added by this person (uploaded or connected), not shared


@dataclass
class Service:
    settings: Settings
    agent: AgentPipeline
    databases: dict[str, Path]  # shared databases: name -> SQLite file
    verified: VerifiedStore  # stored in the app database
    store: AppStore  # accounts, chats, uploaded and connected databases, feedback, demo usage
    user_models: UserModels | None = None  # models on people's own keys; created when missing
    uploads: UploadedDatabases | None = None  # created from the settings when missing
    connections: ConnectedDatabases | None = None  # likewise

    def database(self, name: str | None, user_id: str = LOCAL_USER_ID) -> Target:
        """A shared database by name, or one of `user_id`'s uploads by id (404 otherwise)."""
        if name is None:
            if not self.databases:
                raise HTTPException(503, "No databases are configured.")
            name = next(iter(self.databases))
        if name in self.databases:
            return Target(name, SQLiteDatabase(self.databases[name]), private=False)
        if name.startswith("cn-") and self.connections is not None:
            live = self.connections.database(user_id, name)
            if live is not None:
                return Target(name, live, private=True)
        elif self.uploads is not None:
            path = self.uploads.path(user_id, name)
            if path is not None:
                return Target(name, SQLiteDatabase(path), private=True)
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


def _retired_model(exc: Exception, own: OwnKey | None) -> HTTPException | None:
    """For a model the person chose for their own key that the provider does not know or no
    longer offers to that key: what to do about it. Providers keep listing retired models, so one
    can be chosen and then refused."""
    if own is None or not is_model_missing_error(exc):
        return None
    return HTTPException(
        400,
        f"{own.label} no longer offers the model {own.spec.name} to your key. Choose another "
        "model in Settings → Model & API key.",
    )


def _brief(exc: Exception, limit: int = 160) -> str:
    """The error type and the start of its first line: provider errors can embed whole replies."""
    first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    if len(first) > limit:
        first = first[: limit - 1] + "…"
    return f"{type(exc).__name__}: {first}" if first else type(exc).__name__


def _readable(errors: Sequence[Any]) -> str:
    """One sentence for a rejected request body, instead of a list of validation records."""
    for error in errors:
        where = [str(part) for part in error.get("loc", ()) if part != "body"]
        if error.get("type") == "string_too_long" and where == ["question"]:
            limit = error.get("ctx", {}).get("max_length")
            return f"The question is too long: at most {limit:,} characters."
    first = errors[0] if errors else {}
    where = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
    return f"Invalid request ({where}): {first.get('msg', 'unexpected value')}."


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


def _connected_info(record: dict[str, Any]) -> dict[str, Any]:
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


def _connection_details(record: dict[str, Any]) -> dict[str, Any]:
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


def _upload_name(filename: str | None) -> str:
    """The file's own name, without any folders a browser or client may send."""
    return Path((filename or "").replace("\\", "/")).name or "upload"


NO_CACHE = "no-cache"  # keep a copy, but ask the server whether it changed before using it
FOREVER = "public, max-age=31536000, immutable"


class WebAppFiles(StaticFiles):
    """The built web app, with cache headers: files under /assets have a hash of their content in
    their names, so browsers may keep them for a year; the page itself (index.html) is checked on
    every visit, so a new release shows up at once."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        immutable = path.startswith("assets/") and response.status_code == 200
        response.headers["Cache-Control"] = FOREVER if immutable else NO_CACHE
        return response


def create_app(service: Service, ui_dir: Path | None = None) -> FastAPI:
    """The API; with `ui_dir` (the built frontend), the web app is served at / as well."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if service.connections is not None:
            service.connections.close()
        service.store.close()

    app = FastAPI(
        title="QueryMind",
        version=version("querymind"),
        description="Ask questions about your databases in plain English.",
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
    if service.connections is None:
        service.connections = ConnectedDatabases(
            service.store, settings, settings.data_dir / "connections"
        )
    connections = service.connections
    app.state.service = service
    # Per-visitor limits on actions a stranger could repeat; none when running for yourself.
    app.state.limits = Limits.hosted() if service.settings.auth else None
    install_auth(app, service.settings)
    public = service.settings.public_url or ""
    install_security_headers(app, ui_dir, https=public.startswith("https://"))

    def limited(kind: str, what: str) -> Any:
        """A route dependency counting the request against the visitor's `kind` limit."""

        def count(http: Request, user: User) -> None:
            limits = app.state.limits
            check(getattr(limits, kind) if limits else None, visitor(http, user["id"]), what)

        return Depends(count)

    signed_in = Depends(current_user)

    @app.exception_handler(ConfigError)
    def config_error(request: Any, exc: ConfigError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Any, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": _readable(exc.errors())}, status_code=422)

    @app.exception_handler(DatabaseUnavailableError)
    def database_unavailable(request: Any, exc: DatabaseUnavailableError) -> JSONResponse:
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
            "connections": {"private_networks": settings.allow_private_databases},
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
        return {
            "auth_enabled": settings.auth,
            "user": user,
            "providers": providers if settings.auth else [],
            "demo": _demo_allowance(user) if settings.auth and user is not None else None,
        }

    def _demo_allowance(user: dict[str, Any]) -> dict[str, int]:
        """Free questions on the site's key: today's limit and how many are left."""
        limit = service.settings.demo_daily_limit
        remaining = service.store.demo_remaining(user["id"], datetime.now(UTC).date(), limit)
        return {"limit": limit, "remaining": remaining}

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
        added = [_uploaded_info(r) for r in uploads.list(user["id"])]
        added += [_connected_info(r) for r in connections.list(user["id"])]
        added.sort(key=lambda d: d["created_at"], reverse=True)
        return listed + added

    def _connect_error(exc: Exception) -> HTTPException:
        if isinstance(exc, DatabaseLimitError):
            return HTTPException(409, str(exc))
        return HTTPException(400, str(exc))

    @app.post(
        "/api/databases/connect/test", dependencies=[limited("connect", "connection attempts")]
    )
    def test_connection(request: ConnectionIn, user: User) -> dict[str, Any]:
        """Connect once and report the server version, the tables found and any warnings."""
        try:
            return connections.check(request.info())
        except (SQLExecutionError, ValueError) as exc:
            raise _connect_error(exc) from exc

    @app.post(
        "/api/databases/connect",
        status_code=201,
        dependencies=[limited("connect", "connection attempts")],
    )
    def connect_database(request: NewConnectionIn, user: User) -> dict[str, Any]:
        """Check a connection, then save it as a new database only this person can see."""
        try:
            record, report = connections.create(user["id"], request.name, request.info())
        except (SQLExecutionError, ValueError) as exc:
            raise _connect_error(exc) from exc
        return {**_connected_info(record), "warnings": report["warnings"]}

    def _own_connection(user_id: str, database_id: str) -> dict[str, Any]:
        record = connections.get(user_id, database_id) if database_id.startswith("cn-") else None
        if record is None:
            raise HTTPException(404, "No such connected database.")
        return record

    @app.get("/api/databases/{database_id}/connection")
    def get_connection(database_id: str, user: User) -> dict[str, Any]:
        return _connection_details(_own_connection(user["id"], database_id))

    @app.post(
        "/api/databases/{database_id}/connection/test",
        dependencies=[limited("connect", "connection attempts")],
    )
    def test_saved_connection(
        database_id: str, request: ConnectionIn, user: User
    ) -> dict[str, Any]:
        """Check changed details before saving them; an empty password keeps the saved one."""
        _own_connection(user["id"], database_id)
        try:
            report = connections.check_saved(user["id"], database_id, request.info())
        except (SQLExecutionError, ValueError) as exc:
            raise _connect_error(exc) from exc
        assert report is not None
        return report

    @app.put("/api/databases/{database_id}/connection")
    def update_connection(database_id: str, request: ConnectionIn, user: User) -> dict[str, Any]:
        """Change how to reach a connected database; an empty password keeps the saved one."""
        _own_connection(user["id"], database_id)
        try:
            updated = connections.update(
                user["id"], database_id, request.info(), keep_password=not request.password
            )
        except (SQLExecutionError, ValueError) as exc:
            raise _connect_error(exc) from exc
        assert updated is not None
        record, report = updated
        service.agent.forget(connections.removed(database_id))  # it may be another database now
        return {**_connected_info(record), "warnings": report["warnings"]}

    @app.post("/api/databases/{database_id}/refresh", status_code=204)
    def refresh_database(database_id: str, user: User) -> None:
        """Re-read a connected database's tables, columns and sample values."""
        _own_connection(user["id"], database_id)
        connections.refresh(user["id"], database_id)
        service.agent.forget(connections.removed(database_id))

    @app.post("/api/databases", status_code=201, dependencies=[limited("upload", "uploads")])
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
        connected = database_id.startswith("cn-")
        owner: Any = connections if connected else uploads
        try:
            found = owner.rename(user["id"], database_id, request.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        record = owner.get(user["id"], database_id) if found else None
        if record is None:
            raise HTTPException(404, "No such database of yours.")
        return _connected_info(record) if connected else _uploaded_info(record)

    @app.delete("/api/databases/{database_id}", status_code=204)
    def delete_database(database_id: str, user: User) -> None:
        """Delete a database you added, with its chats and verified queries."""
        if database_id.startswith("cn-"):
            gone: Any = connections.delete(user["id"], database_id)
        else:
            gone = uploads.delete(user["id"], database_id)
        if gone is None:
            raise HTTPException(404, "No such database of yours.")
        service.verified.remove_database(gone, user_id=user["id"])
        service.store.delete_chats_about(user["id"], database_id)
        service.agent.forget(gone)

    def _own_database(user_id: str, database_id: str) -> tuple[dict[str, Any], Database]:
        """A database this person added (uploaded or connected), with its record."""
        if database_id.startswith("cn-"):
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

    @app.get("/api/databases/{database_id}/notes")
    def get_notes(database_id: str, user: User) -> dict[str, Any]:
        record, _ = _own_database(user["id"], database_id)
        return notes_from_docs(record["docs"])

    @app.put("/api/databases/{database_id}/notes")
    def save_notes(database_id: str, notes: NotesIn, user: User) -> dict[str, Any]:
        """Check the notes against the database's tables and the docs rules, then save them."""
        _, database = _own_database(user["id"], database_id)
        return _save_notes(user["id"], database_id, database, notes)

    @app.post(
        "/api/databases/{database_id}/describe", dependencies=[limited("upload", "descriptions")]
    )
    def describe_database(
        database_id: str, user: User, own: OwnKeyHeaders, options: DescribeIn | None = None
    ) -> dict[str, Any]:
        """Write and save the notes: a description, example questions, table notes and
        definitions from the model (your own key, else the site's), or plain ones from the table
        names when the model cannot. Notes someone already wrote are kept. With `rename`, an
        upload also takes the model's name for it."""
        record, database = _own_database(user["id"], database_id)
        schema = service.agent.schema_for(database)
        try:
            llm = service.user_models.get(own.spec, own.key) if own else service.agent.llm
            drafted = draft_notes(llm, schema)
        except Exception:  # describing never fails: plain notes instead
            drafted = None
        name = drafted.pop("name", "") if drafted else ""
        if name and options and options.rename and database_id.startswith("db-"):
            uploads.rename(user["id"], database_id, name)
        generated = drafted or basic_notes(schema)
        merged = merge_generated(notes_from_docs(record["docs"]), generated)
        try:
            notes = NotesIn.model_validate(merged)
        except ValidationError:  # a draft past the limits: plain notes instead
            drafted = None
            notes = NotesIn.model_validate(
                merge_generated(notes_from_docs(record["docs"]), basic_notes(schema))
            )
        saved = _save_notes(user["id"], database_id, database, notes)
        return {**saved, "generated": "model" if drafted else "basic"}

    def _save_notes(
        user_id: str, database_id: str, database: Database, notes: NotesIn
    ) -> dict[str, Any]:
        schema = service.agent.schema_for(database)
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
        owner: Any = connections if database_id.startswith("cn-") else uploads
        owner.set_docs(user_id, database_id, text or None)
        return notes_from_docs(text)

    @app.post(
        "/api/databases/{database_id}/notes/draft", dependencies=[limited("upload", "drafts")]
    )
    def draft_database_notes(database_id: str, user: User, own: OwnKeyHeaders) -> dict[str, Any]:
        """A first draft of the notes from the model; nothing is saved."""
        _, database = _own_database(user["id"], database_id)
        _check_key(True, own)
        llm = service.user_models.get(own.spec, own.key) if own else service.agent.llm
        try:
            notes = draft_notes(llm, service.agent.schema_for(database))
        except ConfigError:
            raise
        except Exception as exc:
            if retired := _retired_model(exc, own):
                raise retired from exc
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
            "tables": tables,
            "glossary": glossary,
        }

    def _check_key(private: bool, own: OwnKey | None) -> None:
        """The free demo covers the shared databases; databases you add need your own key."""
        if private and own is None and settings.auth:
            raise HTTPException(
                403, "Add your own API key in Settings to ask about databases you added."
            )

    def answer(
        request: AskRequest,
        user: dict[str, Any],
        own: OwnKey | None = None,
        on_step: OnStep | None = None,
        defer_explanation: bool = False,
    ) -> AskResponse:
        name, database, private = service.database(request.database, user["id"])
        _check_key(private, own)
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
                database,
                clarifications=request.clarifications,
                on_step=on_step,
                history=[item.to_turn() for item in request.history],
                user_id=user["id"],
                llm=llm,
                defer_explanation=defer_explanation,
            )
        except ConfigError:
            raise
        except DatabaseUnavailableError as exc:
            raise HTTPException(503, str(exc)) from exc
        except Exception as exc:
            if retired := _retired_model(exc, own):
                raise retired from exc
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
            # Every choice the answer used, including ones carried over from the answer a
            # follow-up builds on, so the web app can pass them on to the next follow-up.
            "clarifications": list(prediction.clarifications) or request.clarifications,
            "warnings": list(prediction.warnings),
            "attempts": prediction.attempts,
            "latency_ms": round(prediction.latency_s * 1000),
            "interpreted_question": prediction.interpreted_question,
            "demo_remaining": demo_remaining,
        }
        if prediction.discussion is not None:
            return AskResponse(
                status="explained",
                message=prediction.discussion.answer,
                suggested_question=prediction.discussion.suggested_question or None,
                **base,
            )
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
            result = database.execute(prediction.sql, max_rows=MAX_RESULT_ROWS)
        except SQLExecutionError as exc:
            return AskResponse(
                status="declined", sql=prediction.sql, message=f"The query failed: {exc}", **base
            )
        chart = suggest_chart(
            result.columns, result.rows, prediction.interpreted_question or request.question
        )
        total_rows = len(result.rows)
        if result.truncated:
            total_rows = count_rows(database, prediction.sql)
        explanation = prediction.explanation
        return AskResponse(
            status="answered",
            sql=prediction.sql,
            columns=list(result.columns),
            rows=[[plain_value(v) for v in row] for row in result.rows],
            row_count=len(result.rows),
            truncated=result.truncated,
            total_rows=total_rows,
            chart=ChartOut(type=chart.type, x=chart.x, y=list(chart.y), options=list(chart.options))
            if chart
            else None,
            explanation=ExplanationOut(
                summary=explanation.summary,
                title=explanation.title,
                steps=list(explanation.steps),
                assumptions=list(explanation.assumptions),
            )
            if explanation
            else None,
            explanation_pending=defer_explanation and service.agent.config.explain,
            checks_passed=prediction.error is None,
            check_notes=prediction.error,
            verified=prediction.verified,
            **base,
        )

    @app.post("/api/ask")
    def ask(request: AskRequest, user: User, own: OwnKeyHeaders) -> AskResponse:
        return answer(request, user, own)

    def _explain_later(
        request: AskRequest, user: dict[str, Any], own: OwnKey | None, response: AskResponse
    ) -> dict[str, Any] | None:
        """The explanation of an answer that was already sent (None when it could not be made)."""
        _, database, _ = service.database(request.database, user["id"])
        llm = service.user_models.get(own.spec, own.key) if own else None
        question = with_clarifications(
            response.interpreted_question or request.question, response.clarifications
        )
        result = QueryResult(
            tuple(response.columns), [tuple(r) for r in response.rows], response.truncated, 0.0
        )
        try:
            explanation = service.agent.explain(
                question, database, response.sql or "", result, llm, response.total_rows
            )
        except Exception:  # the answer is already shown; a missing explanation is not an error
            return None
        if explanation is None:
            return None
        return ExplanationOut(
            summary=explanation.summary,
            title=explanation.title,
            steps=list(explanation.steps),
            assumptions=list(explanation.assumptions),
        ).model_dump()

    @app.post("/api/ask/stream")
    def ask_stream(request: AskRequest, user: User, own: OwnKeyHeaders) -> StreamingResponse:
        """Like /api/ask, but sends each step as a server-sent event, then the answer.

        Events: `step` ({step, label, attempt?}) while working, then one `result` (the AskResponse)
        or one `error` ({status, detail}); then `explanation` when it was left for later, and
        `title` ({title}) when the request asked for one.
        """
        # An unknown database or a missing key: a plain error response, before streaming.
        _check_key(service.database(request.database, user["id"]).private, own)
        events: queue.Queue[tuple[str, Any] | None] = queue.Queue()
        gone = threading.Event()  # set when the browser stops listening

        def work() -> None:
            try:
                response = answer(
                    request,
                    user,
                    own,
                    on_step=step_sender(events, gone),
                    defer_explanation=True,
                )
                if gone.is_set():
                    return
                events.put(("result", response.model_dump()))
                if response.explanation_pending:  # the answer is shown; now explain it
                    events.put(("step", {"step": "explain", "label": STEP_LABELS["explain"]}))
                    events.put(("explanation", _explain_later(request, user, own, response)))
                # A new chat: name it after its first question.
                if request.title and not gone.is_set():
                    llm = service.user_models.get(own.spec, own.key) if own else service.agent.llm
                    events.put(("title", {"title": generate_title(llm, request.question)}))
            except ClientGone:
                pass  # nobody is listening: stop here
            except HTTPException as exc:
                events.put(("error", {"status": exc.status_code, "detail": exc.detail}))
            except (ConfigError, DatabaseUnavailableError) as exc:
                events.put(("error", {"status": 503, "detail": str(exc)}))
            except Exception as exc:  # reported to the client instead of dropping the stream
                detail = f"Unexpected error ({_brief(exc)})."
                events.put(("error", {"status": 500, "detail": detail}))
            finally:
                events.put(None)

        threading.Thread(target=work, daemon=True).start()
        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(
            sse_events(events, gone), media_type="text/event-stream", headers=headers
        )

    def _answered(
        request: AnsweredIn, user: dict[str, Any], own: OwnKey | None
    ) -> tuple[Any, Answered]:
        """The model to use and the answer to reason about (a private database needs an own key)."""
        target = service.database(request.database, user["id"])
        _check_key(target.private, own)
        docs = service.agent.context_for(target.database).docs
        llm = service.user_models.get(own.spec, own.key) if own else service.agent.llm
        answered = Answered(
            question=request.question,
            sql=request.sql or "",
            understood=request.understood or "",
            summary=request.summary,
            assumptions=tuple(request.assumptions),
            glossary=render_glossary(mentioned_terms(docs, request.question)),
        )
        return llm, answered

    @app.post("/api/refine", dependencies=[limited("suggest", "requests")])
    def refine(request: AnsweredIn, user: User, own: OwnKeyHeaders) -> ChangeOut:
        """After "Retry": one clarifying question whose choices are changes to the answer."""
        llm, answered = _answered(request, user, own)
        asked = suggest_change(llm, answered)
        return ChangeOut(
            question=asked.question,
            options=[OptionOut(label=o.label, description=o.description) for o in asked.options],
        )

    @app.post("/api/follow-ups", dependencies=[limited("suggest", "requests")])
    def follow_ups(request: AnsweredIn, user: User, own: OwnKeyHeaders) -> FollowUpsOut:
        """Up to three questions to ask next about an answer; a model failure says why."""
        llm, answered = _answered(request, user, own)
        try:
            return FollowUpsOut(questions=suggest_follow_ups(llm, answered))
        except Exception as exc:
            message = _brief(exc)
            if own:
                message = message.replace(own.key, "[your key]")
            logger.warning("Follow-ups: the model failed (%s)", message)
            if retired := _retired_model(exc, own):
                raise retired from exc
            if is_rate_limit_error(exc):
                raise HTTPException(
                    429, f"The model's rate limit or quota is used up ({message})."
                ) from exc
            raise HTTPException(
                502, f"The model could not suggest follow-ups ({message})."
            ) from exc

    @app.post("/api/export")
    def export(request: ExportRequest, user: User) -> Response:
        """The full result of a query as a CSV, Excel, JSON or SQLite file (up to MAX_EXPORT_ROWS
        rows), for downloading."""
        name, database, _ = service.database(request.database, user["id"])
        schema = service.agent.context_for(database).schema
        problems = static_issues(request.sql, schema, database.dialect)
        if problems:
            raise HTTPException(400, "; ".join(problems))
        try:
            result = database.execute(request.sql, max_rows=MAX_EXPORT_ROWS)
        except SQLExecutionError as exc:
            raise HTTPException(400, str(exc)) from exc
        data, media_type = export_file(result.columns, result.rows, request.format)
        filename = file_name(request.title, name, request.format)
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        if result.truncated:
            headers["X-QueryMind-Truncated"] = str(MAX_EXPORT_ROWS)
        return Response(data, media_type=media_type, headers=headers)

    @app.post("/api/feedback")
    def feedback(request: FeedbackRequest, user: User) -> FeedbackResponse:
        name, database, _ = service.database(request.database, user["id"])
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
        context = service.agent.context_for(database)
        problems = check_query(database, request.sql, context.schema)
        if problems:
            raise HTTPException(400, "Not saved: " + "; ".join(problems))
        question = with_clarifications(request.question, request.clarifications)
        query_id = service.verified.add(
            database, question, request.sql, context.fingerprint, user_id=user["id"]
        )
        return FeedbackResponse(saved=True, verified_id=query_id)

    @app.get("/api/verified")
    def list_verified(user: User, database: str | None = Query(default=None)) -> list[VerifiedOut]:
        by_key = {db_key(p): n for n, p in service.databases.items()}
        by_key |= {db_key(uploads.path_for(r)): r["id"] for r in uploads.list(user["id"])}
        by_key |= {connection_key(r["id"]): r["id"] for r in connections.list(user["id"])}
        target = service.database(database, user["id"]).database if database else None
        return [
            VerifiedOut(
                id=q.id,
                database=by_key.get(q.db, q.db),
                question=q.question,
                sql=q.sql,
                created_at=q.created_at,
            )
            for q in service.verified.list(target, user_id=user["id"])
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

    @app.get("/api/chats/export")
    def export_chats(user: User) -> list[dict[str, Any]]:
        """Every chat with its turns, for downloading all of them at once."""
        return service.store.export_chats(user["id"])

    @app.delete("/api/chats")
    def delete_all_chats(user: User) -> dict[str, int]:
        """Delete every chat (their share links stop working); databases and account stay."""
        return {"deleted": service.store.delete_all_chats(user["id"])}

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

    @app.patch("/api/chats/{chat_id}", status_code=204)
    def update_chat(chat_id: str, change: ChatPatch, user: User) -> None:
        """Rename or pin a chat; it keeps its place in the list."""
        if not service.store.update_chat(
            user["id"], chat_id, title=change.title, pinned=change.pinned
        ):
            raise HTTPException(404, "No such chat.")

    @app.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: str, user: User) -> None:
        if not service.store.delete_chat(user["id"], chat_id):
            raise HTTPException(404, "No such chat.")

    @app.post("/api/chats/{chat_id}/share")
    def share_chat(chat_id: str, user: User) -> dict[str, str]:
        """A read-only link to the chat for anyone signed in (the same link while it is shared)."""
        token = service.store.share_chat(user["id"], chat_id)
        if token is None:
            raise HTTPException(404, "No such chat.")
        return {"token": token, "url": f"/shared/{token}"}

    @app.delete("/api/chats/{chat_id}/share", status_code=204)
    def unshare_chat(chat_id: str, user: User) -> None:
        """Stop sharing: the link stops working."""
        if not service.store.unshare_chat(user["id"], chat_id):
            raise HTTPException(404, "No such chat.")

    @app.get("/api/shared/{token}")
    def shared_chat(token: str, user: User) -> dict[str, Any]:
        """A chat someone shared: its title, database name, date and turns, read-only. Nothing
        about its owner is included."""
        chat = service.store.shared_chat(token)
        if chat is None:
            raise HTTPException(
                404, "This link does not work any more: it was never shared, or sharing stopped."
            )
        owner, database = chat["owner_id"], chat["database"]
        record = None
        if database.startswith("cn-"):
            record = connections.get(owner, database)
        elif database.startswith("db-"):
            record = uploads.get(owner, database)
        return {
            "title": chat["title"],
            "database": record["name"] if record else database,
            "turns": chat["turns"],
            "updated_at": chat["updated_at"],
        }

    @app.get("/api/account")
    def account(user: User) -> dict[str, Any]:
        """The signed-in account: how it signs in, since when, and its use of the limits."""
        if user["id"] == LOCAL_USER_ID:
            raise HTTPException(400, "Without sign-in there is no account.")
        settings = service.settings
        details = service.store.account_details(user["id"])
        uploaded, used_bytes = service.store.database_usage(user["id"])
        created = details["created_at"]
        return {
            "created_at": created.isoformat() if created else None,
            "sign_in_with": [PROVIDER_LABELS.get(p, p) for p in details["sign_in_with"]],
            "databases": {
                "used": uploaded + service.store.count_connections(user["id"]),
                "max": settings.max_databases,
            },
            "storage": {
                "used_mb": round(used_bytes / (1024 * 1024), 1),
                "max_mb": settings.max_storage_mb,
            },
            "demo": _demo_allowance(user),
        }

    @app.delete("/api/account", status_code=204)
    def delete_account(request: Request, user: User) -> None:
        """Delete the signed-in account and everything it owns, then sign out."""
        if user["id"] == LOCAL_USER_ID:
            raise HTTPException(400, "Without sign-in there is no account to delete.")
        for gone in [*uploads.delete_all(user["id"]), *connections.delete_all(user["id"])]:
            service.agent.forget(gone)
        service.store.delete_user(user["id"])
        request.session.clear()

    @app.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
    def privacy() -> str:
        """What this site stores, sends and deletes (linked from the sign-in screen)."""
        return render_privacy_page(service.settings)

    if ui_dir is not None:  # mounted last, so /api routes take precedence

        @app.get("/shared/{token}", include_in_schema=False)
        def shared_page(token: str) -> FileResponse:
            """The web app, which shows the shared chat (the page reads /api/shared/{token})."""
            return FileResponse(ui_dir / "index.html", headers={"Cache-Control": NO_CACHE})

        # Only the web app's files are compressed: compressing the API would also wrap the answer
        # stream, and a compressor may hold back its small events instead of sending them at once.
        files = WebAppFiles(directory=ui_dir, html=True)
        app.mount("/", GZipMiddleware(files, minimum_size=1024), name="ui")
    return app

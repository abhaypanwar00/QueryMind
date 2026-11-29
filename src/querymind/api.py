"""HTTP API: `querymind serve` runs it with uvicorn; interactive docs are served at /docs.

    GET    /api/health              status, models and databases
    GET    /api/databases           the databases this server answers questions about
    GET    /api/schema/{database}   tables, columns, notes and glossary
    POST   /api/ask                 answer a question (or ask a clarifying question, or decline)
    POST   /api/feedback            thumbs up saves a verified query; thumbs down is logged
    GET    /api/verified            list verified queries
    DELETE /api/verified/{id}       remove one

Databases are fixed when the server starts and are addressed by name, so a request can never
make the server open an arbitrary file.
"""

from __future__ import annotations

import csv
import io
import json
import queue
import sqlite3
import threading
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from querymind.agent import AgentPipeline, OnStep
from querymind.auth import PROVIDER_LABELS, current_user, install_auth, optional_user
from querymind.charts import suggest_chart
from querymind.clarify import MAX_CLARIFICATIONS, with_clarifications
from querymind.config import ConfigError, Settings
from querymind.conversation import HistoryTurn
from querymind.critic import check_query, static_issues
from querymind.llm import is_rate_limit_error
from querymind.models import DEFAULT_MEMORY, MAX_MEMORY, recommend_memory
from querymind.sandbox import SQLExecutionError, connect_readonly, execute_readonly
from querymind.schema import quote_identifier
from querymind.store import AppStore
from querymind.verified import VerifiedStore, db_key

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


class VerifiedOut(BaseModel):
    id: int
    database: str
    question: str
    sql: str
    created_at: str


# --- feedback log -------------------------------------------------------------------------------


class FeedbackLog:
    """Thumbs-down answers, kept for review."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY, created_at TEXT, "
                "database TEXT, question TEXT, clarifications TEXT, sql TEXT, rating TEXT, "
                "comment TEXT)"
            )

    def add(self, database: str, request: FeedbackRequest) -> int:
        row = (
            datetime.now(UTC).isoformat(timespec="seconds"),
            database,
            request.question,
            json.dumps(request.clarifications),
            request.sql,
            request.rating,
            request.comment,
        )
        with closing(sqlite3.connect(self.path)) as conn, conn:
            cursor = conn.execute(
                "INSERT INTO feedback (created_at, database, question, clarifications, sql, "
                "rating, comment) VALUES (?, ?, ?, ?, ?, ?, ?)",
                row,
            )
            return int(cursor.lastrowid or 0)


# --- service ------------------------------------------------------------------------------------


@dataclass
class Service:
    settings: Settings
    agent: AgentPipeline
    databases: dict[str, Path]  # name -> SQLite file
    verified: VerifiedStore
    feedback: FeedbackLog
    store: AppStore | None = None  # created from settings.app_db_url when not given

    def database(self, name: str | None) -> tuple[str, Path]:
        if not self.databases:
            raise HTTPException(503, "No databases are configured.")
        if name is None:
            name = next(iter(self.databases))
        if name not in self.databases:
            raise HTTPException(404, f"Unknown database {name!r}.")
        return name, self.databases[name]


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
    verified = VerifiedStore(settings.data_dir / "verified_queries.sqlite")
    agent = build_system(
        "agent",
        get_llm(settings),
        index_dir,
        clarify=True,
        explain=True,
        verified=verified,
        registry=SchemaRegistry(state) if state else None,
    )
    feedback = FeedbackLog(settings.data_dir / "feedback.sqlite")
    return Service(settings, agent, database_names(db_paths), verified, feedback)


def _brief(exc: Exception, limit: int = 160) -> str:
    """The error type and the start of its first line: provider errors can embed whole replies."""
    first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    if len(first) > limit:
        first = first[: limit - 1] + "…"
    return f"{type(exc).__name__}: {first}" if first else type(exc).__name__


def _json_value(value: Any) -> Any:
    return f"<{len(value)} bytes>" if isinstance(value, bytes) else value


def create_app(service: Service, ui_dir: Path | None = None) -> FastAPI:
    """The API; with `ui_dir` (the built frontend), the web app is served at / as well."""
    if service.store is None:
        service.store = AppStore(service.settings.app_db_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if service.store is not None:
            service.store.close()

    app = FastAPI(
        title="QueryMind",
        version=version("querymind"),
        description="Ask questions about your SQLite databases in plain English.",
        lifespan=lifespan,
    )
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
        }

    @app.get("/api/databases", dependencies=[signed_in])
    def databases() -> list[dict[str, Any]]:
        listed = []
        for name, path in service.databases.items():
            context = service.agent.context_for(path)
            listed.append(
                {
                    "name": name,
                    "description": context.docs.description,
                    "tables": len(context.schema.tables),
                    "examples": list(context.docs.examples),
                }
            )
        return listed

    @app.get("/api/schema/{name}", dependencies=[signed_in])
    def schema(name: str) -> dict[str, Any]:
        name, path = service.database(name)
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
                "options": list(g.options),
            }
            for g in docs.glossary
        ]
        return {
            "name": name,
            "description": docs.description,
            "today": docs.today.isoformat() if docs.today else None,
            "tables": tables,
            "glossary": glossary,
        }

    def answer(request: AskRequest, on_step: OnStep | None = None) -> AskResponse:
        name, path = service.database(request.database)
        try:
            prediction = service.agent.predict(
                request.question,
                path,
                clarifications=request.clarifications,
                on_step=on_step,
                history=[item.to_turn() for item in request.history],
            )
        except ConfigError:
            raise
        except Exception as exc:
            if is_rate_limit_error(exc):
                raise HTTPException(
                    429,
                    "The language model's request quota is used up. Try again later, or set "
                    "QUERYMIND_FALLBACK_MODEL to a second provider.",
                ) from exc
            raise HTTPException(
                502, f"The language model request failed ({_brief(exc)}). Please try again."
            ) from exc

        base = {
            "question": request.question,
            "database": name,
            "clarifications": request.clarifications,
            "warnings": list(prediction.warnings),
            "attempts": prediction.attempts,
            "latency_ms": round(prediction.latency_s * 1000),
            "interpreted_question": prediction.interpreted_question,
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

    @app.post("/api/ask", dependencies=[signed_in])
    def ask(request: AskRequest) -> AskResponse:
        return answer(request)

    @app.post("/api/ask/stream", dependencies=[signed_in])
    def ask_stream(request: AskRequest) -> StreamingResponse:
        """Like /api/ask, but sends each step as a server-sent event, then the answer.

        Events: `step` ({step, label, attempt?}) while working, then one `result` (the AskResponse)
        or one `error` ({status, detail}).
        """
        service.database(request.database)  # unknown database: a plain 404, before streaming
        events: queue.Queue[tuple[str, Any] | None] = queue.Queue()

        def work() -> None:
            try:
                response = answer(request, on_step=lambda step: events.put(("step", step)))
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

    @app.post("/api/export", dependencies=[signed_in])
    def export(request: ExportRequest) -> Response:
        """The full result of a query as CSV (up to MAX_EXPORT_ROWS rows), for downloading."""
        name, path = service.database(request.database)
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

    @app.post("/api/feedback", dependencies=[signed_in])
    def feedback(request: FeedbackRequest) -> FeedbackResponse:
        name, path = service.database(request.database)
        if request.rating == "down":
            service.feedback.add(name, request)
            return FeedbackResponse(saved=True)
        context = service.agent.context_for(path)
        problems = check_query(path, request.sql, context.schema)
        if problems:
            raise HTTPException(400, "Not saved: " + "; ".join(problems))
        question = with_clarifications(request.question, request.clarifications)
        query_id = service.verified.add(path, question, request.sql, context.fingerprint)
        return FeedbackResponse(saved=True, verified_id=query_id)

    @app.get("/api/verified", dependencies=[signed_in])
    def list_verified(database: str | None = Query(default=None)) -> list[VerifiedOut]:
        by_key = {db_key(p): n for n, p in service.databases.items()}
        path = service.database(database)[1] if database else None
        return [
            VerifiedOut(
                id=q.id,
                database=by_key.get(q.db, q.db),
                question=q.question,
                sql=q.sql,
                created_at=q.created_at,
            )
            for q in service.verified.list(path)
            if q.db in by_key
        ]

    @app.delete("/api/verified/{query_id}", status_code=204, dependencies=[signed_in])
    def delete_verified(query_id: int) -> None:
        if not service.verified.remove(query_id):
            raise HTTPException(404, f"No verified query #{query_id}.")

    if ui_dir is not None:  # mounted last, so /api routes take precedence
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")
    return app

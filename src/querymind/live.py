"""Live MySQL and PostgreSQL databases, used strictly read-only.

Every query passes three layers before and while it runs:

1. A check that it is exactly one plain SELECT, with no INTO, row locks, or functions that sleep,
   take locks, read server files or affect other sessions (`critic.read_only_problem`).
2. A read-only transaction with a server-side time limit (`START TRANSACTION READ ONLY` and
   `MAX_EXECUTION_TIME` on MySQL; `BEGIN READ ONLY` and `statement_timeout` on PostgreSQL).
3. A rollback at the end, whatever happened.

A database user that can only read is still the best protection, and `LiveDatabase.check` warns
when the user can write. Schemas are read through SQLAlchemy's inspector; values are sampled from
a bounded number of rows with a short time limit, so a huge table cannot stall indexing.
"""

from __future__ import annotations

import datetime as dt
import re
import ssl
import time
import uuid
from collections.abc import Callable, Generator, Hashable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import URL, create_engine, event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.engine.reflection import ObjectKind

from querymind.critic import read_only_problem
from querymind.drift import structure_fingerprint
from querymind.engines import DatabaseUnavailableError
from querymind.sandbox import DEFAULT_MAX_ROWS, DEFAULT_TIMEOUT_S, QueryResult, SQLExecutionError
from querymind.schema import ENGINE_NAMES, Column, ForeignKey, Schema, Table, quote_identifier

DIALECTS = ("mysql", "postgres")
DEFAULT_PORTS = {"mysql": 3306, "postgres": 5432}
SSL_MODES = ("require", "verify", "disable")  # encrypt; encrypt and verify the server; plain
CONNECT_TIMEOUT_S = 10
SAMPLE_TIMEOUT_S = 5.0
SAMPLE_SCAN_ROWS = 50_000  # values are sampled from at most this many rows of a table
SCHEMA_CHECK_S = 600  # how often the structure is re-read to notice changes

_TEXT_TYPE = re.compile(
    r"\b(char|varchar|character|text|tinytext|mediumtext|longtext|enum|set|citext)\b"
)
_DRIVERS = {"mysql": "mysql+pymysql", "postgres": "postgresql+psycopg"}


class _NamedServerContext(ssl.SSLContext):
    """A TLS context that checks the server's certificate against `server_name`, whatever address
    the socket was connected to. PyMySQL passes the address it connected to as the server name, and
    the connection is made to an address the network guard checked (see `connections`)."""

    server_name: str

    def wrap_socket(self, sock: Any, *args: Any, **kwargs: Any) -> ssl.SSLSocket:
        kwargs["server_hostname"] = self.server_name
        return super().wrap_socket(sock, *args, **kwargs)


def _verifying_context(server_name: str) -> ssl.SSLContext:
    """Like `ssl.create_default_context()`: certificates and host names are checked."""
    context = _NamedServerContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    context.server_name = server_name
    return context


@dataclass(frozen=True)
class ConnectionInfo:
    dialect: str  # mysql or postgres
    host: str
    port: int
    database: str
    username: str
    password: str = field(default="", repr=False)
    schema: str = ""  # PostgreSQL only: which schema to use (default public)
    ssl: str = "require"

    def __post_init__(self) -> None:
        if self.dialect not in DIALECTS:
            raise ValueError(f"Unsupported database engine {self.dialect!r}.")
        if self.ssl not in SSL_MODES:
            raise ValueError(f"SSL must be one of {', '.join(SSL_MODES)}.")
        if not 1 <= self.port <= 65535:
            raise ValueError("The port must be between 1 and 65535.")

    @property
    def engine(self) -> str:
        return ENGINE_NAMES[self.dialect]

    def url(self) -> URL:
        query = {"charset": "utf8mb4"} if self.dialect == "mysql" else {}
        return URL.create(
            _DRIVERS[self.dialect],
            username=self.username,
            password=self.password or None,
            host=self.host,
            port=self.port,
            database=self.database,
            query=query,
        )

    def connect_args(self, timeout_s: float) -> dict[str, Any]:
        if self.dialect == "mysql":
            args: dict[str, Any] = {
                "connect_timeout": CONNECT_TIMEOUT_S,
                "read_timeout": int(timeout_s) + 15,  # the server's own limit fires first
                "write_timeout": 30,
            }
            if self.ssl == "verify":
                args["ssl"] = _verifying_context(self.host)
            elif self.ssl == "require":
                context = ssl.create_default_context()
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                args["ssl"] = context
            return args
        modes = {"require": "require", "verify": "verify-full", "disable": "disable"}
        return {
            "connect_timeout": CONNECT_TIMEOUT_S,
            "sslmode": modes[self.ssl],
            "application_name": "QueryMind",
            # Belt and braces: every transaction on this connection starts read-only.
            "options": "-c default_transaction_read_only=on",
        }


def _plain(value: Any) -> Any:
    """Values as SQLite would return them: numbers, text or bytes."""
    if isinstance(value, Decimal):
        return (
            int(value)
            if value == value.to_integral_value() and abs(value) < 2**53
            else float(value)
        )
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta | uuid.UUID):
        return str(value)
    if isinstance(value, bytearray | memoryview):
        return bytes(value)
    return value


def _type_name(type_: Any, engine: Engine) -> str:
    try:
        return str(type_.compile(dialect=engine.dialect))
    except Exception:
        return str(type_)


# Common reasons a server cannot be reached, as drivers word them, and how to say them plainly.
_CONNECTION_REASONS = [
    (("connection refused",), "connection refused"),
    (("timed out", "timeout expired"), "the connection timed out"),
    (
        ("name or service not known", "nodename nor servname", "could not translate host name"),
        "the host name was not found",
    ),
    (
        ("access denied", "password authentication failed"),
        "the user name or password was rejected",
    ),
]


class LiveDatabase:
    """A MySQL or PostgreSQL database reached over the network."""

    def __init__(
        self,
        info: ConnectionInfo,
        *,
        key: str,
        label: str,
        docs_path: Path,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        before_connect: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.info = info
        self.key = key
        self.label = label
        self.docs_path = docs_path
        self.dialect = info.dialect
        self.engine = info.engine
        self.timeout_s = timeout_s
        self._engine = create_engine(
            info.url(),
            connect_args=info.connect_args(timeout_s),
            pool_size=2,
            max_overflow=2,
            pool_pre_ping=True,
            pool_recycle=300,
        )
        self._mariadb: bool | None = None
        self._structure: str | None = None
        self._structure_at = 0.0
        self._types: dict[str, dict[str, str]] = {}

        @event.listens_for(self._engine, "do_connect")
        def connect(dialect: Any, record: Any, cargs: Any, cparams: dict[str, Any]) -> None:
            if before_connect is not None:  # e.g. the network guard
                cparams.update(before_connect())

        @event.listens_for(self._engine, "connect")
        def on_connect(dbapi_connection: Any, record: Any) -> None:
            if self.dialect == "postgres":
                dbapi_connection.read_only = (
                    True  # psycopg starts transactions with BEGIN READ ONLY
                )

    def __repr__(self) -> str:
        return f"LiveDatabase({self.engine} {self.info.host}:{self.info.port}/{self.info.database})"

    def dispose(self) -> None:
        """Close pooled connections (when the connection is changed or deleted)."""
        self._engine.dispose()

    # --- running queries --------------------------------------------------------------------

    def execute(
        self,
        sql: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_rows: int | None = DEFAULT_MAX_ROWS,
    ) -> QueryResult:
        if problem := read_only_problem(sql, self.dialect):
            raise SQLExecutionError(problem)
        return self._run(sql, timeout_s, max_rows)

    def _session(self, timeout_s: float) -> list[str]:
        """Statements that make the next query read-only and time-limited."""
        ms = max(1, int(timeout_s * 1000))
        if self.dialect == "postgres":
            statements = [f"SET LOCAL statement_timeout = {ms}"]
            if self.info.schema:
                statements.append(
                    f"SET LOCAL search_path TO {quote_identifier(self.info.schema, 'postgres')}"
                )
            return statements
        limit = (
            f"SET SESSION max_statement_time = {ms / 1000:g}"
            if self._mariadb
            else f"SET SESSION MAX_EXECUTION_TIME = {ms}"
        )
        return [limit, "SET SESSION TRANSACTION READ ONLY", "START TRANSACTION READ ONLY"]

    def _run(self, sql: str, timeout_s: float, max_rows: int | None) -> QueryResult:
        """Run `sql` in a read-only, time-limited transaction (callers check `sql` first)."""
        dbapi_error = self._engine.dialect.loaded_dbapi.Error
        try:
            raw = self._engine.raw_connection()
        except Exception as exc:
            raise self.unavailable(exc) from exc
        try:
            cursor = raw.cursor()
            if self.dialect == "mysql" and self._mariadb is None:
                cursor.execute("SELECT VERSION()")
                self._mariadb = "mariadb" in str(cursor.fetchone()[0]).lower()
                raw.rollback()
            for statement in self._session(timeout_s):
                cursor.execute(statement)
            started = time.perf_counter()
            cursor.execute(sql)
            if max_rows is None:
                rows, truncated = cursor.fetchall(), False
            else:
                rows = cursor.fetchmany(max_rows + 1)
                truncated = len(rows) > max_rows
                rows = rows[:max_rows]
            columns = tuple(d[0] for d in cursor.description or ())
            elapsed = time.perf_counter() - started
        except dbapi_error as exc:
            raise SQLExecutionError(self.describe(exc, timeout_s)) from exc
        finally:
            try:
                raw.rollback()
            except Exception:
                raw.invalidate()  # a broken connection is not returned to the pool
            raw.close()
        plain = [tuple(_plain(v) for v in row) for row in rows]
        return QueryResult(columns, plain, truncated, elapsed)

    def describe(self, exc: BaseException, timeout_s: float = DEFAULT_TIMEOUT_S) -> str:
        """A short, readable message for a driver error (never including the password)."""
        args = getattr(exc, "args", ())
        message = str(args[1]) if len(args) > 1 and isinstance(args[0], int) else str(exc)
        message = message.strip().splitlines()[0] if message.strip() else type(exc).__name__
        lowered = message.lower()
        if (
            "statement timeout" in lowered
            or "max_statement_time" in lowered
            or ("maximum statement execution time" in lowered)
        ):
            return f"query timed out after {timeout_s:g}s"
        if "read-only transaction" in lowered or "read only transaction" in lowered:
            return "only read-only SELECT queries are allowed"
        if self.info.password:
            message = message.replace(self.info.password, "[password]")
        return message

    # --- reading the structure ----------------------------------------------------------------

    def unavailable(self, exc: BaseException) -> DatabaseUnavailableError:
        """The error to show when this database cannot be reached."""
        return DatabaseUnavailableError(
            f"Can't reach the {self.engine} database {self.label!r} at {self.info.host}:"
            f"{self.info.port} ({self._reason(exc)}). Check that the server is running, or "
            "change the connection in the database's notes."
        )

    def _reason(self, exc: BaseException) -> str:
        """Why a connection failed, in a few plain words when the cause is a common one."""
        message = self.describe(getattr(exc, "orig", None) or exc)  # the driver's own error
        lowered = message.lower()
        for words, reason in _CONNECTION_REASONS:
            if any(w in lowered for w in words):
                return reason
        return message

    def _tables(
        self,
    ) -> list[tuple[str, list[dict[str, Any]], set[str], list[dict[str, Any]], bool]]:
        """(name, columns, primary key, foreign keys, is_view) for every table and view."""
        schema = self.info.schema or None
        try:
            inspector = inspect(self._engine)
            kind = ObjectKind.TABLE | ObjectKind.VIEW
            columns = inspector.get_multi_columns(schema=schema, kind=kind)
            keys = inspector.get_multi_pk_constraint(schema=schema, kind=ObjectKind.TABLE)
            foreign = inspector.get_multi_foreign_keys(schema=schema, kind=ObjectKind.TABLE)
            views = set(inspector.get_view_names(schema=schema))
        except Exception as exc:
            raise self.unavailable(exc) from exc
        found = []
        for (_, name), cols in sorted(columns.items(), key=lambda item: item[0][1]):
            pk = set((keys.get((schema, name)) or {}).get("constrained_columns") or [])
            found.append((name, cols, pk, foreign.get((schema, name)) or [], name in views))
        return found

    def load_schema(self, sample_rows: int = 3) -> Schema:
        tables = []
        types: dict[str, dict[str, str]] = {}
        for name, cols, pk, fks, view in self._tables():
            columns = tuple(
                Column(
                    c["name"],
                    _type_name(c["type"], self._engine),
                    c["name"] in pk,
                    not c.get("nullable", True),
                )
                for c in cols
            )
            foreign_keys = tuple(
                ForeignKey(column, fk["referred_table"], referred)
                for fk in fks
                for column, referred in zip(
                    fk["constrained_columns"], fk["referred_columns"], strict=False
                )
            )
            samples: tuple[tuple[Any, ...], ...] = ()
            if sample_rows > 0:
                quoted = quote_identifier(name, self.dialect)
                try:
                    found = self._run(
                        f"SELECT * FROM {quoted} LIMIT {int(sample_rows)}",
                        SAMPLE_TIMEOUT_S,
                        sample_rows,
                    )
                    samples = tuple(found.rows)
                except SQLExecutionError:
                    samples = ()
            ddl = self._ddl(name, columns, foreign_keys, view)
            tables.append(Table(name, columns, foreign_keys, ddl, samples))
            types[name] = {c.name: c.type.lower() for c in columns}
        schema = Schema(tuple(tables))
        self._types = types
        self._structure = structure_fingerprint(schema)
        self._structure_at = time.monotonic()
        return schema

    def _ddl(
        self,
        name: str,
        columns: Sequence[Column],
        foreign_keys: Sequence[ForeignKey],
        view: bool,
    ) -> str:
        """A CREATE TABLE statement for the prompt (live servers do not store one)."""
        q = lambda n: quote_identifier(n, self.dialect)  # noqa: E731
        lines = [f"  {q(c.name)} {c.type}{' NOT NULL' if c.not_null else ''}" for c in columns]
        primary = [c.name for c in columns if c.primary_key]
        if primary:
            lines.append(f"  PRIMARY KEY ({', '.join(q(c) for c in primary)})")
        for fk in foreign_keys:
            target = f"{q(fk.ref_table)}({q(fk.ref_column)})" if fk.ref_column else q(fk.ref_table)
            lines.append(f"  FOREIGN KEY ({q(fk.column)}) REFERENCES {target}")
        kind = "VIEW" if view else "TABLE"
        return f"CREATE {kind} {q(name)} (\n" + ",\n".join(lines) + "\n)"

    def signature(self) -> Hashable:
        """Changes when the notes change, or when a periodic re-read finds a new structure."""
        now = time.monotonic()
        if self._structure is None or now - self._structure_at > SCHEMA_CHECK_S:
            snapshot = Schema(
                tuple(
                    Table(
                        name,
                        tuple(
                            Column(c["name"], _type_name(c["type"], self._engine), False, False)
                            for c in cols
                        ),
                        (),
                        "",
                        (),
                    )
                    for name, cols, _, _, _ in self._tables()
                )
            )
            self._structure = structure_fingerprint(snapshot)
            self._structure_at = now
        notes = self.docs_path.stat().st_mtime_ns if self.docs_path.is_file() else 0
        return (self._structure, notes)

    def refresh(self) -> None:
        """Re-read the structure on next use (the "Refresh schema" button)."""
        self._structure = None

    def table_rows(self, tables: Sequence[str]) -> dict[str, int]:
        """Estimated row counts from the server's statistics (exact counts can be slow)."""
        if self.dialect == "mysql":
            sql = (
                "SELECT TABLE_NAME, TABLE_ROWS FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE()"
            )
        else:
            sql = (
                "SELECT c.relname, c.reltuples::bigint FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p', 'v', 'm')"
            )
        try:
            found = {
                name: int(rows or 0) for name, rows in self._run(sql, SAMPLE_TIMEOUT_S, None).rows
            }
        except SQLExecutionError:
            found = {}
        return {t: max(0, found.get(t, 0)) for t in tables}

    @contextmanager
    def reader(self) -> Generator[_LiveReader]:
        if not self._types:
            self.load_schema(sample_rows=0)
        yield _LiveReader(self)

    # --- checking a connection ----------------------------------------------------------------

    def check(self) -> dict[str, Any]:
        """Connect, count tables, and warn when the user can change data (or SQLExecutionError)."""
        try:
            version = str(self._run("SELECT VERSION()", SAMPLE_TIMEOUT_S, 1).rows[0][0])
            tables = len(self._tables())
        except DatabaseUnavailableError as exc:
            cause = exc.__cause__ if exc.__cause__ is not None else exc
            raise SQLExecutionError(self.describe(cause)) from exc
        warnings = []
        if self._can_write():
            warnings.append(
                "This database user can change data. QueryMind only reads, but a user with "
                "read-only access is safer."
            )
        if tables == 0:
            warnings.append(
                "No tables were found"
                + (f" in schema {self.info.schema}." if self.info.schema else ".")
            )
        number = re.search(r"\d+(?:\.\d+)+", version)  # "PostgreSQL 17.2 on ..." -> 17.2
        return {
            "version": number.group(0) if number else version.split()[0],
            "tables": tables,
            "warnings": warnings,
        }

    def _can_write(self) -> bool:
        try:
            if self.dialect == "mysql":
                grants = " ".join(
                    str(r[0]) for r in self._run("SHOW GRANTS", SAMPLE_TIMEOUT_S, None).rows
                )
                return bool(
                    re.search(
                        r"\b(ALL PRIVILEGES|INSERT|UPDATE|DELETE|DROP|ALTER|CREATE)\b", grants
                    )
                )
            sql = (
                "SELECT COALESCE((SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
                "false) OR COALESCE(bool_or(has_table_privilege(c.oid, 'INSERT') OR "
                "has_table_privilege(c.oid, 'UPDATE') OR has_table_privilege(c.oid, 'DELETE')), "
                "false) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p')"
            )
            return bool(self._run(sql, SAMPLE_TIMEOUT_S, 1).rows[0][0])
        except SQLExecutionError:
            return False


class _LiveReader:
    def __init__(self, database: LiveDatabase) -> None:
        self.database = database

    def distinct_values(
        self,
        table: str,
        column: str,
        limit: int,
        *,
        text_only: bool = False,
        max_length: int | None = None,
    ) -> list[Any]:
        db = self.database
        column_type = db._types.get(table, {}).get(column, "")
        if text_only and not _TEXT_TYPE.search(column_type):
            return []
        q = lambda n: quote_identifier(n, db.dialect)  # noqa: E731
        where = "v IS NOT NULL"
        if max_length is not None:
            where += f" AND CHAR_LENGTH(v) <= {int(max_length)}"
        sql = (
            f"SELECT DISTINCT v FROM (SELECT {q(column)} AS v FROM {q(table)} "
            f"LIMIT {SAMPLE_SCAN_ROWS}) AS s WHERE {where} LIMIT {int(limit)}"
        )
        try:
            rows = db._run(sql, SAMPLE_TIMEOUT_S, limit).rows
        except SQLExecutionError:
            return []  # a slow or unusual column is skipped, not fatal
        return [value for (value,) in rows if not text_only or isinstance(value, str)]

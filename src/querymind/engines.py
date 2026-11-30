"""The databases QueryMind can ask questions of, behind one interface.

Everything that touches a database (reading its schema, sampling values, running a query) goes
through a `Database`, so the agent does not care whether it is a SQLite file or a live server.
Functions that accept a database also accept a plain `Path` to a SQLite file (see `as_database`).
"""

from __future__ import annotations

from collections.abc import Generator, Hashable, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from querymind.docs import docs_path_for
from querymind.sandbox import (
    DEFAULT_MAX_ROWS,
    DEFAULT_TIMEOUT_S,
    QueryResult,
    connect_readonly,
    execute_readonly,
)
from querymind.schema import Schema, load_schema, quote_identifier


class DatabaseUnavailableError(RuntimeError):
    """The database cannot be reached (server down, network, credentials changed).

    Deliberately not a SQLExecutionError: the query is not at fault, so it is never "fixed" by
    writing another one, and the message is shown as is.
    """


class Reader(Protocol):
    """A short-lived read-only session for sampling many columns in a row."""

    def distinct_values(
        self,
        table: str,
        column: str,
        limit: int,
        *,
        text_only: bool = False,
        max_length: int | None = None,
    ) -> list[Any]:
        """Up to `limit` distinct non-NULL values (only short text values with `text_only`)."""
        ...


@runtime_checkable
class Database(Protocol):
    key: str  # stable identity for caches, indexes and verified queries
    dialect: str  # sqlglot dialect: sqlite, mysql or postgres
    engine: str  # how people name it: SQLite, MySQL, PostgreSQL
    label: str
    docs_path: Path  # its notes and glossary (see querymind.docs)

    def execute(
        self, sql: str, *, timeout_s: float = DEFAULT_TIMEOUT_S, max_rows: int | None = ...
    ) -> QueryResult: ...

    def load_schema(self, sample_rows: int = 3) -> Schema: ...

    def reader(self) -> Any: ...  # a context manager yielding a Reader

    def table_rows(self, tables: Sequence[str]) -> dict[str, int]: ...

    def signature(self) -> Hashable: ...  # changes when the database or its notes change


class SQLiteDatabase:
    """A SQLite file, opened read-only for every use (see querymind.sandbox)."""

    dialect = "sqlite"
    engine = "SQLite"

    def __init__(self, path: Path) -> None:
        self.path = path
        self.key = str(path.resolve())
        self.label = path.stem
        self.docs_path = docs_path_for(path)

    def __repr__(self) -> str:
        return f"SQLiteDatabase({str(self.path)!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SQLiteDatabase) and other.key == self.key

    def __hash__(self) -> int:
        return hash(self.key)

    def execute(
        self,
        sql: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_rows: int | None = DEFAULT_MAX_ROWS,
    ) -> QueryResult:
        return execute_readonly(self.path, sql, timeout_s=timeout_s, max_rows=max_rows)

    def load_schema(self, sample_rows: int = 3) -> Schema:
        return load_schema(self.path, sample_rows)

    @contextmanager
    def reader(self) -> Generator[_SQLiteReader]:
        with closing(connect_readonly(self.path)) as conn:
            yield _SQLiteReader(conn)

    def table_rows(self, tables: Sequence[str]) -> dict[str, int]:
        with closing(connect_readonly(self.path)) as conn:
            return {
                t: conn.execute(f"SELECT COUNT(*) FROM {quote_identifier(t)}").fetchone()[0]
                for t in tables
            }

    def signature(self) -> Hashable:
        stat = self.path.stat()
        docs = self.docs_path.stat().st_mtime_ns if self.docs_path.is_file() else 0
        return (stat.st_mtime_ns, stat.st_size, docs)


class _SQLiteReader:
    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def distinct_values(
        self,
        table: str,
        column: str,
        limit: int,
        *,
        text_only: bool = False,
        max_length: int | None = None,
    ) -> list[Any]:
        col = quote_identifier(column)
        where = f"{col} IS NOT NULL"
        if text_only:
            where = f"typeof({col}) = 'text'"
            if max_length is not None:
                where += f" AND length({col}) <= {int(max_length)}"
        sql = (
            f"SELECT DISTINCT {col} FROM {quote_identifier(table)} WHERE {where} LIMIT {int(limit)}"
        )
        return [value for (value,) in self.conn.execute(sql)]


def as_database(database: Database | Path) -> Database:
    """A `Database` for `database`; a `Path` means a SQLite file."""
    if isinstance(database, Path):
        return SQLiteDatabase(database)
    return database


def count_rows(database: Database, sql: str, timeout_s: float = 5.0) -> int | None:
    """How many rows `sql` returns in full, or None when counting fails or is too slow."""
    try:
        counted = database.execute(
            f"SELECT COUNT(*) FROM ({sql}) AS full_result", timeout_s=timeout_s
        )
    except Exception:
        return None
    return int(counted.rows[0][0]) if counted.rows else None

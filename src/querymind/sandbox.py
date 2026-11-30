"""Read-only SQL execution sandbox for SQLite databases.

Three layers keep generated SQL from changing anything or running away:

1. The database is opened with a `mode=ro` URI, so SQLite itself refuses writes.
2. An authorizer callback allows only reading (SELECT, column reads, functions, recursive CTEs);
   ATTACH, PRAGMA, DDL and DML are rejected before the statement runs.
3. A progress handler interrupts queries that exceed the time limit, and results are capped.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_S = 30.0
DEFAULT_MAX_ROWS = 1000

_ALLOWED_ACTIONS = frozenset(
    {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
)


class SQLExecutionError(RuntimeError):
    """Raised when a query is rejected, fails, or times out."""


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: list[tuple[Any, ...]]
    truncated: bool  # True when more rows existed than the row cap allowed
    elapsed_s: float


def _authorize(action: int, *_: Any) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def connect_readonly(path: Path) -> sqlite3.Connection:
    """Open `path` read-only. Raises SQLExecutionError if the file does not exist.

    Uploaded files come from strangers, so views and triggers inside a file may not call functions
    that SQLite does not consider safe (`trusted_schema=OFF`, SQLite's advice for untrusted files).
    """
    if not path.is_file():
        raise SQLExecutionError(f"database not found: {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.execute("PRAGMA trusted_schema=OFF")
    return conn


def execute_readonly(
    path: Path,
    sql: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_rows: int | None = DEFAULT_MAX_ROWS,
) -> QueryResult:
    """Run one read-only statement against the SQLite database at `path`.

    `max_rows=None` returns every row (used by evaluation, where results are compared in full).
    """
    conn = connect_readonly(path)
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    conn.set_authorizer(_authorize)
    started = time.perf_counter()
    try:
        cursor = conn.execute(sql)
        if max_rows is None:
            rows, truncated = cursor.fetchall(), False
        else:
            rows = cursor.fetchmany(max_rows + 1)
            truncated = len(rows) > max_rows
            rows = rows[:max_rows]
        columns = tuple(d[0] for d in cursor.description or ())
    except sqlite3.DatabaseError as exc:
        raise SQLExecutionError(_describe(exc, timeout_s)) from exc
    except sqlite3.Warning as exc:  # e.g. "You can only execute one statement at a time."
        raise SQLExecutionError(str(exc)) from exc
    finally:
        conn.close()
    return QueryResult(columns, rows, truncated, time.perf_counter() - started)


def _describe(exc: sqlite3.DatabaseError, timeout_s: float) -> str:
    message = str(exc)
    if message == "interrupted":
        return f"query timed out after {timeout_s:g}s"
    if message == "not authorized":
        return "only read-only SELECT queries are allowed"
    return message


def format_table(columns: Sequence[str], rows: Sequence[Sequence[Any]], max_width: int = 40) -> str:
    """Render rows as a plain-text table for the terminal."""

    def cell(value: Any) -> str:
        if isinstance(value, float):
            text = f"{value:.12g}"  # hides binary noise such as 128116.84000000001
        else:
            text = "NULL" if value is None else str(value)
        return text if len(text) <= max_width else text[: max_width - 1] + "…"

    table = [[cell(c) for c in columns], *([cell(v) for v in row] for row in rows)]
    widths = [max(len(r[i]) for r in table) for i in range(len(columns))]
    lines = ["  ".join(v.ljust(w) for v, w in zip(r, widths, strict=True)) for r in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(line.rstrip() for line in lines)

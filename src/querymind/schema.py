"""Read a SQLite database's schema and render it as context for the SQL generator."""

from __future__ import annotations

import re
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from querymind.sandbox import connect_readonly

if TYPE_CHECKING:
    from querymind.docs import SchemaDocs

SAMPLE_VALUE_WIDTH = 60
# Wording that asks to roll rows up a hierarchy: "top-level category", "including sub-categories",
# "parent department". "Each product category" or "top 5 categories" does not.
_TOP_LEVEL = re.compile(
    r"top[- ]?levels?|\bparent\b|\broll(?:s|ed|ing)?[- ]?up\b"
    r"|\bsub[- ]?(?:categor|level|department|division|group|team)"
    r"|\bmain (?:categor|level|department|division|group)",
    re.I,
)


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    primary_key: bool
    not_null: bool
    unique: bool = False  # no two rows share a value: a lone primary key or a unique index on it


@dataclass(frozen=True)
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str | None  # None when the reference targets the primary key implicitly


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    foreign_keys: tuple[ForeignKey, ...]
    ddl: str
    sample_rows: tuple[tuple[Any, ...], ...]


@dataclass(frozen=True)
class Schema:
    tables: tuple[Table, ...]

    def table(self, name: str) -> Table | None:
        lowered = name.lower()
        return next((t for t in self.tables if t.name.lower() == lowered), None)


# How each sqlglot dialect is named for people (and in prompts).
ENGINE_NAMES = {"sqlite": "SQLite", "mysql": "MySQL", "postgres": "PostgreSQL"}


def quote_identifier(name: str, dialect: str = "sqlite") -> str:
    if dialect == "mysql":
        return "`" + name.replace("`", "``") + "`"
    return '"' + name.replace('"', '""') + '"'


def load_schema(path: Path, sample_rows: int = 3) -> Schema:
    """Introspect every user table in the database at `path` (opened read-only)."""
    with closing(connect_readonly(path)) as conn:
        names_and_ddl = conn.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        tables = []
        for name, ddl in names_and_ddl:
            quoted = quote_identifier(name)
            info = conn.execute(f"PRAGMA table_info({quoted})").fetchall()
            unique = _unique_columns(conn, quoted)
            keys = [row[1] for row in info if row[5]]
            if len(keys) == 1:
                unique.add(keys[0])
            columns = tuple(
                Column(col_name, col_type or "", bool(pk), bool(not_null), col_name in unique)
                for _, col_name, col_type, not_null, _, pk in info
            )
            foreign_keys = tuple(
                ForeignKey(row[3], row[2], row[4])
                for row in conn.execute(f"PRAGMA foreign_key_list({quoted})")
            )
            samples = tuple(
                conn.execute(f"SELECT * FROM {quoted} LIMIT {int(sample_rows)}").fetchall()
                if sample_rows > 0
                else ()
            )
            tables.append(Table(name, columns, foreign_keys, ddl or "", samples))
    return Schema(tuple(tables))


def _sample_value(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    text = " ".join(str(value).split())
    if len(text) > SAMPLE_VALUE_WIDTH:
        text = text[: SAMPLE_VALUE_WIDTH - 3] + "..."
    return repr(text) if isinstance(value, str) else text


def _unique_columns(conn: Any, quoted_table: str) -> set[str]:
    """Columns with a unique index of their own (UNIQUE on the column, or CREATE UNIQUE INDEX on it
    alone). An index over several columns, or over only some rows, does not make one unique."""
    found = set()
    for _, index, is_unique, _, partial in conn.execute(f"PRAGMA index_list({quoted_table})"):
        if not is_unique or partial:
            continue
        indexed = conn.execute(f"PRAGMA index_info({quote_identifier(index)})").fetchall()
        if len(indexed) == 1 and indexed[0][2] is not None:  # None: an index on an expression
            found.add(indexed[0][2])
    return found


def render_schema(
    schema: Schema,
    tables: list[str] | None = None,
    docs: SchemaDocs | None = None,
    question: str | None = None,
) -> str:
    """Render tables as their CREATE statements followed by notes and a few example rows.

    This is the format most Text-to-SQL work uses: the model sees exact names and types, and the
    example rows show how values are written (date formats, codes, capitalisation). Table and
    column notes from the database's docs file, when there is one, are added as comments. A table
    that points to its own rows gets a note on rolling them up, only when `question` asks for that:
    shown for "each category", it leads the model to roll up a question that wants every row.
    """
    roll_up = question is not None and asks_for_top_level(question)
    wanted = {t.lower() for t in tables} if tables is not None else None
    blocks = []
    for table in schema.tables:
        if wanted is not None and table.name.lower() not in wanted:
            continue
        block = table.ddl.strip()
        for hint in _hierarchy_hints(table) if roll_up else ():
            block += f"\n/* {hint} */"
        if docs is not None:
            notes = _table_notes(table, docs)
            if notes:
                block += f"\n/* Notes on {table.name}:\n{notes}\n*/"
        if table.sample_rows:
            header = ", ".join(c.name for c in table.columns)
            rows = "\n".join(
                "  (" + ", ".join(_sample_value(v) for v in row) + ")" for row in table.sample_rows
            )
            block += f"\n/* Example rows from {table.name} ({header}):\n{rows}\n*/"
        blocks.append(block)
    return "\n\n".join(blocks)


def render_links(schema: Schema) -> str:
    """One line per foreign key ("orders.store_id → stores.store_id"): how the tables connect, so a
    step that decides whether the data can answer a question sees join paths at a glance."""

    def name(text: str) -> str:
        return text if text.replace("_", "").isalnum() else quote_identifier(text)

    lines = []
    for table in schema.tables:
        for fk in table.foreign_keys:
            target = schema.table(fk.ref_table)
            ref_column = fk.ref_column or next(
                (c.name for c in (target.columns if target else ()) if c.primary_key), None
            )
            far = f"{name(fk.ref_table)}.{name(ref_column)}" if ref_column else name(fk.ref_table)
            lines.append(f"- {name(table.name)}.{name(fk.column)} → {far}")
    return "\n".join(lines)


def asks_for_top_level(question: str) -> bool:
    """Does the question ask to roll rows up to their top level (or their parent)?"""
    return bool(_TOP_LEVEL.search(question))


def _hierarchy_hints(table: Table) -> list[str]:
    """How to roll up a table whose rows point to other rows of the same table (categories under
    a parent category, employees under a manager). The usual mistake is reaching the top-level
    rows through an inner join to their children, which silently drops a top-level row that has
    no children."""
    hints = []
    for fk in table.foreign_keys:
        if fk.ref_table.lower() != table.name.lower():
            continue
        t, c = table.name, fk.column
        hints.append(
            f"Hierarchy: {t}.{c} points to another {t} row (its parent). Rows with an empty "
            f"{c} are at the top, and a top-level row may have no rows under it. To roll up to "
            f"the top level, LEFT JOIN the parent row and use COALESCE(parent.<column>, "
            f"{t}.<column>), or a recursive CTE for deeper levels; never reach top-level rows "
            "through an inner join to their children, which drops those that have none."
        )
    return hints


def _table_notes(table: Table, docs: SchemaDocs) -> str:
    lines = []
    if description := docs.tables.get(table.name.lower()):
        lines.append(f"  {description}")
    for column in table.columns:
        if note := docs.columns.get((table.name.lower(), column.name.lower())):
            lines.append(f"  {column.name}: {note}")
    return "\n".join(lines)

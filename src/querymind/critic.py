"""The Critic: checks a generated query before it runs (static) and after it runs (LLM review).

Static checks use sqlglot to parse the query and resolve every table and column against the real
schema, so mistakes like a misspelled column or an ambiguous join key are caught with a precise
message before the database is touched. They are tuned to have no false positives: every reference
query in BIRD Mini-Dev passes them. Anything sqlglot cannot parse is left to SQLite to judge.

The LLM review reads the question, the SQL and a preview of its result, and reports concrete
problems (wrong columns, missing filters, misused hints) for the generator to fix.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import sqlglot
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlglot import exp
from sqlglot.errors import OptimizeError, SqlglotError
from sqlglot.optimizer.qualify import qualify

from querymind.engines import Database, as_database
from querymind.pipeline import context_parts
from querymind.sandbox import QueryResult, SQLExecutionError, format_table
from querymind.schema import Schema

_UNRESOLVED = re.compile(r"Column '(.+?)' could not be resolved")
_UNKNOWN = re.compile(r"Unknown column: (.+)")
_MAX_LISTED_COLUMNS = 40
_WRITE_STATEMENTS = tuple(
    getattr(exp, name)
    for name in (
        "Insert",
        "Update",
        "Delete",
        "Merge",
        "Create",
        "Drop",
        "Alter",
        "TruncateTable",
        "Pragma",
        "Attach",
        "Detach",
        "Command",
        "Transaction",
        "Commit",
        "Rollback",
    )
    if hasattr(exp, name)
)


def _parse(sql: str) -> list[exp.Expression | None] | None:
    try:
        return sqlglot.parse(sql, read="sqlite")
    except SqlglotError:
        return None


def _cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}


def referenced_tables(sql: str) -> set[str]:
    """Lower-cased names of the database tables a query reads (CTEs excluded)."""
    statements = _parse(sql)
    if not statements or statements[0] is None:
        return set()
    tree = statements[0]
    ctes = _cte_names(tree)
    return {t.name.lower() for t in tree.find_all(exp.Table) if t.name.lower() not in ctes}


def _columns_text(schema: Schema, table_names: Sequence[str]) -> str:
    parts = []
    for name in table_names:
        table = schema.table(name)
        if table is None:
            continue
        cols = [c.name for c in table.columns]
        more = (
            f", ... ({len(cols) - _MAX_LISTED_COLUMNS} more)"
            if len(cols) > _MAX_LISTED_COLUMNS
            else ""
        )
        parts.append(f"{table.name}({', '.join(cols[:_MAX_LISTED_COLUMNS])}{more})")
    return "; ".join(parts)


def _column_issue(column: str, sql: str, schema: Schema, tables: list[str]) -> str:
    # sqlglot lower-cases names in its messages, so spellings are recovered from the schema or SQL.
    wanted = column.strip('"`[]').lower()
    owners = [
        (t.name, c.name)
        for name in tables
        if (t := schema.table(name))
        for c in t.columns
        if c.name.lower() == wanted
    ]
    if len(owners) > 1:
        options = " or ".join(f"{table}.{col}" for table, col in owners)
        return f"Column {owners[0][1]} is ambiguous; qualify it with its table ({options})."
    quoted = re.search(rf'"({re.escape(wanted)})"', sql, re.IGNORECASE)
    if quoted and not owners:
        value = quoted.group(1)
        return (
            f'"{value}" is in double quotes, which SQL reads as a column name. '
            f"Write text values in single quotes: '{value}'."
        )
    written = re.search(rf"\b{re.escape(wanted)}\b", sql, re.IGNORECASE)
    name = written.group(0) if written else column
    return (
        f"Column {name} does not exist in the tables this query uses. "
        f"Available columns: {_columns_text(schema, tables)}."
    )


def static_issues(sql: str, schema: Schema) -> list[str]:
    """Problems found without running the query. An empty list means no problems were found."""
    statements = _parse(sql)
    if statements is None:
        return []  # sqlglot could not parse it; SQLite will give the definitive error
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return ["Write exactly one SQL statement."]
    tree = statements[0]
    if isinstance(tree, _WRITE_STATEMENTS):
        return ["Only read-only SELECT queries are allowed."]
    if not isinstance(tree, exp.Query):
        return []  # not recognisably a query (often a typo); SQLite reports the syntax error

    ctes = _cte_names(tree)
    used = sorted({t.name for t in tree.find_all(exp.Table) if t.name.lower() not in ctes})
    missing = [name for name in used if schema.table(name) is None]
    if missing:
        available = ", ".join(t.name for t in schema.tables)
        return [f"Table {name} does not exist. Tables: {available}." for name in missing]

    mapping = {t.name: {c.name: c.type or "TEXT" for c in t.columns} for t in schema.tables}
    try:
        qualify(
            tree.copy(),
            schema=mapping,
            dialect="sqlite",
            validate_qualify_columns=True,
            quote_identifiers=False,
        )
    except OptimizeError as exc:
        message = str(exc)
        if match := _UNRESOLVED.search(message) or _UNKNOWN.search(message):
            return [_column_issue(match.group(1).strip(), sql, schema, used)]
        return [f"The query does not match the schema: {message}"]
    except SqlglotError:
        return []
    return []


def check_query(database: Database | Path, sql: str, schema: Schema) -> list[str]:
    """Static checks, then a trial run: what must pass before a query is saved as verified."""
    problems = static_issues(sql, schema)
    if problems:
        return problems
    try:
        as_database(database).execute(sql, max_rows=1)
    except SQLExecutionError as exc:
        return [str(exc)]
    return []


# --- result checks ----------------------------------------------------------------------------


def result_issues(result: QueryResult) -> list[str]:
    """Problems with a result that make another attempt worthwhile.

    Neither fires on any BIRD Mini-Dev reference query, so a retry on these is rarely wasted.
    """
    if not result.rows:
        return [
            "The query returned no rows. Check that filter values match the stored values exactly "
            "(spelling, capitalisation, date format) and that joins use the right keys."
        ]
    empty = [
        name for i, name in enumerate(result.columns) if all(row[i] is None for row in result.rows)
    ]
    if empty:
        listed = ", ".join(empty)
        return [
            f"Every value in {listed} is NULL. Check the column choice, the join, and whether the "
            "rows being aggregated exist."
        ]
    return []


def result_warnings(sql: str, result: QueryResult) -> list[str]:
    """Things worth telling the user that do not justify a retry.

    Exact duplicate rows after a join without DISTINCT or GROUP BY often mean the join multiplied
    rows, but they can also be legitimate (two events with the same name), so they are reported
    rather than retried.
    """
    duplicates = len(result.rows) - len(set(result.rows))
    if duplicates <= 0:
        return []
    statements = _parse(sql)
    tree = statements[0] if statements else None
    if tree is None or not any(True for _ in tree.find_all(exp.Join)):
        return []
    if any(True for _ in tree.find_all(exp.Distinct)) or any(
        True for _ in tree.find_all(exp.Group)
    ):
        return []
    return [
        f"{duplicates} row(s) are exact duplicates of others. If each row should be unique, a join "
        "may be multiplying rows."
    ]


# --- LLM review -------------------------------------------------------------------------------

REVIEW_SYSTEM_PROMPT = """\
You review SQLite queries written to answer a question about a database. Decide whether the \
query answers the question correctly, using the schema, the hints and the result preview.

Check that:
- it returns exactly what was asked: the right columns, in the asked order, and nothing extra;
- filters match the question and hints exactly (values, spelling, capitalisation, date formats);
- joins use the right keys and do not duplicate rows;
- aggregation, grouping, DISTINCT, ordering and LIMIT match the question;
- calculations (ratios, percentages, differences) follow the hints and business definitions;
- the result looks plausible for the question.

Values in the database can be written differently from the question (codes with leading zeros, \
other capitalisation or abbreviations); trust the example rows and the result over the question's \
wording, and do not report a value as wrong just because it is formatted differently.

Only report concrete problems you are confident about, and say how to fix each one. Do not \
report style preferences, and do not ask for display formatting (decimal places shown, string \
formatting) when the values are numerically correct.

If the query is correct, set ok to true and leave issues empty."""

PREVIEW_ROWS = 5


class Review(BaseModel):
    ok: bool = Field(description="true if the query correctly answers the question")
    issues: list[str] = Field(
        default_factory=list, description="concrete problems and how to fix them"
    )


@dataclass(frozen=True)
class ReviewResult:
    ok: bool
    issues: tuple[str, ...]


def result_preview(result: QueryResult) -> str:
    if not result.rows:
        return "The query returned no rows."
    shown = format_table(result.columns, result.rows[:PREVIEW_ROWS])
    total = f"{len(result.rows)}{'+' if result.truncated else ''}"
    return f"{shown}\n({total} rows in total)"


def build_review_messages(
    question: str,
    evidence: str,
    schema_text: str,
    sql: str,
    result: QueryResult,
    values: str = "",
    glossary: str = "",
    today: date | None = None,
) -> list[SystemMessage | HumanMessage]:
    parts = context_parts(schema_text, evidence, values, glossary, today)
    parts += [
        f"Question: {question.strip()}",
        f"Query:\n```sql\n{sql}\n```",
        f"Result preview:\n{result_preview(result)}",
    ]
    return [SystemMessage(REVIEW_SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]


def parse_review(raw: Any) -> ReviewResult:
    """Normalise the structured-output reply.

    A query is rejected only when the reviewer says it is wrong *and* names a problem: a verdict
    with no reason gives the generator nothing to fix, and so does an unparseable reply.
    """
    if isinstance(raw, Review):
        review = raw
    elif isinstance(raw, dict):
        review = Review.model_validate(raw)
    else:
        return ReviewResult(True, ())
    issues = tuple(i.strip() for i in review.issues if i.strip())
    if review.ok or not issues:
        return ReviewResult(True, ())
    return ReviewResult(False, issues)

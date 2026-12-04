"""The Critic: checks a generated query before it runs (static) and after it runs (LLM review).

Static checks use sqlglot to parse the query and resolve every table and column against the real
schema, so mistakes like a misspelled column or an ambiguous join key are caught with a precise
message before the database is touched. They are tuned to have no false positives: every reference
query in BIRD Mini-Dev passes them. Anything sqlglot cannot parse is left to SQLite to judge.

Live MySQL and PostgreSQL databases have no SQLite authorizer behind them, so their checks are
stricter: a query must parse as exactly one SELECT, without INTO, row locks, or functions that
sleep, lock, read server files or manage other sessions. (The database also runs every query in a
read-only transaction; see querymind.live.)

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
from querymind.pipeline import PEOPLE_RULES, context_parts
from querymind.sandbox import QueryResult, SQLExecutionError, format_table
from querymind.schema import ENGINE_NAMES, Schema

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


# Functions a question never needs that could hold locks, wait, read server files or affect other
# sessions. Names ending in "_" are prefixes.
_BLOCKED_FUNCTIONS = {
    "mysql": (
        "sleep",
        "benchmark",
        "get_lock",
        "release_lock",
        "release_all_locks",
        "is_free_lock",
        "is_used_lock",
        "load_file",
        "master_pos_wait",
        "source_pos_wait",
        "wait_for_executed_gtid_set",
        "sys_exec",  # lib_mysqludf_sys: run a shell command on the server
        "sys_eval",
    ),
    "postgres": (
        "pg_sleep",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_signal_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_switch_wal",
        "pg_promote",
        "pg_create_",  # restore points and replication slots
        "pg_drop_replication_slot",
        "pg_replication_",
        "pg_log_backend_memory_contexts",
        "pg_logical_emit_message",
        "pg_notify",
        "set_config",
        "pg_read_",  # server files
        "pg_ls_",  # server directories
        "pg_logdir_ls",
        "pg_file_",  # adminpack: writes and removes server files
        "pg_stat_file",
        "pg_advisory_",
        "pg_try_advisory_",
        "lo_",
        # dblink opens a second, ordinary connection, which could write despite READ ONLY.
        "dblink",
        "dblink_",
        # These run SQL written inside a string, which no other check here would see.
        "query_to_xml",
        "query_to_xmlschema",
        "query_to_xml_and_xmlschema",
        "cursor_to_xml",
        "cursor_to_xmlschema",
    ),
}


def _parse(sql: str, dialect: str = "sqlite") -> list[exp.Expression | None] | None:
    try:
        return sqlglot.parse(sql, read=dialect)
    except SqlglotError:
        return None


def _function_names(tree: exp.Expression) -> set[str]:
    return {
        (f.name if isinstance(f, exp.Anonymous) else f.sql_name()).lower()
        for f in tree.find_all(exp.Func)
    }


def _live_issues(tree: exp.Expression, dialect: str) -> list[str]:
    """Extra refusals for live servers, where no authorizer stands behind the checks."""
    for select in tree.find_all(exp.Select):
        if select.args.get("into"):
            return ["SELECT ... INTO is not allowed: only read the data."]
        if select.args.get("locks"):
            return ["Row locks (FOR UPDATE / FOR SHARE) are not allowed."]
    blocked = _BLOCKED_FUNCTIONS.get(dialect, ())
    for name in sorted(_function_names(tree)):
        if any(name.startswith(b) if b.endswith("_") else name == b for b in blocked):
            return [f"The function {name}() is not allowed in questions."]
    return []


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


def read_only_problem(sql: str, dialect: str) -> str | None:
    """Why `sql` must not run on a live server, or None when it is exactly one plain SELECT.

    Live databases check every query with this right before running it, whatever path it came
    from (generated, exported, or a verified query being reused).
    """
    statements = _parse(sql, dialect)
    if statements is None:
        return (
            f"This query could not be read as {ENGINE_NAMES[dialect]} SQL. Write one plain "
            "SELECT statement."
        )
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return "Write exactly one SQL statement."
    if not isinstance(statements[0], exp.Query):
        return "Only read-only SELECT queries are allowed."
    problems = _live_issues(statements[0], dialect)
    return problems[0] if problems else None


def static_issues(sql: str, schema: Schema, dialect: str = "sqlite") -> list[str]:
    """Problems found without running the query. An empty list means no problems were found."""
    if dialect != "sqlite" and (problem := read_only_problem(sql, dialect)):
        return [problem]
    statements = _parse(sql, dialect)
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
            dialect=dialect,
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
    database = as_database(database)
    problems = static_issues(sql, schema, database.dialect)
    if problems:
        return problems
    try:
        database.execute(sql, max_rows=1)
    except SQLExecutionError as exc:
        return [str(exc)]
    return []


# --- result checks ----------------------------------------------------------------------------


EMPTY_RESULT = "The query returned no rows."


def result_issues(result: QueryResult) -> list[str]:
    """Problems with a result that make another attempt worthwhile.

    Neither fires on any BIRD Mini-Dev reference query, so a retry on these is rarely wasted.
    """
    if not result.rows:
        return [
            f"{EMPTY_RESULT} Check that filter values match the stored values exactly "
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


def result_warnings(sql: str, result: QueryResult, dialect: str = "sqlite") -> list[str]:
    """Things worth telling the user that do not justify a retry.

    Exact duplicate rows after a join without DISTINCT or GROUP BY often mean the join multiplied
    rows, but they can also be legitimate (two events with the same name), so they are reported
    rather than retried.
    """
    duplicates = len(result.rows) - len(set(result.rows))
    if duplicates <= 0:
        return []
    statements = _parse(sql, dialect)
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

_REVIEW_TEMPLATE = """\
You review {engine} queries written to answer a question about a database. Decide whether the \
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


def review_prompt(dialect: str = "sqlite", show_values: bool = False) -> str:
    prompt = _REVIEW_TEMPLATE.format(engine=ENGINE_NAMES[dialect])
    if show_values:  # people asking which item ranks highest also want the deciding value
        prompt += (
            "\n\nA column with the value used to rank or pick the answer (for example the profit "
            "next to the most profitable product) is welcome, not an extra column to report."
            f"\n\nAlso check these rules for people's questions:\n{PEOPLE_RULES}"
        )
    return prompt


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
    dialect: str = "sqlite",
    show_values: bool = False,
) -> list[SystemMessage | HumanMessage]:
    parts = context_parts(schema_text, evidence, values, glossary, today)
    parts += [
        f"Question: {question.strip()}",
        f"Query:\n```sql\n{sql}\n```",
        f"Result preview:\n{result_preview(result)}",
    ]
    return [SystemMessage(review_prompt(dialect, show_values)), HumanMessage("\n\n".join(parts))]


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

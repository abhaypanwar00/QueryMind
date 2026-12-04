"""Text-to-SQL pipelines.

The baseline writes SQL in a single model call, with no checks or retries.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from querymind.dates import dates_section
from querymind.engines import Database, as_database
from querymind.schema import ENGINE_NAMES, Schema, render_schema

if TYPE_CHECKING:
    from querymind.choices import SavedChoice
    from querymind.clarify import Clarification
    from querymind.conversation import Discussion
    from querymind.explain import Explanation
    from querymind.receipt import Receipt

SYSTEMS = ("baseline", "rag", "critic", "agent")  # the configurations `querymind eval` compares


@dataclass(frozen=True)
class Prediction:
    sql: str | None
    abstained: bool = False
    attempts: int = 1
    error: str | None = None  # why no SQL was produced, or why the last attempt failed
    latency_s: float = 0.0
    tables: tuple[str, ...] | None = None  # tables shown to the model, when known
    steps: tuple[dict[str, Any], ...] = ()  # one record per generation attempt
    clarification: Clarification | None = None  # set instead of SQL when the question is unclear
    explanation: Explanation | None = None
    discussion: Discussion | None = None  # instead of SQL: how an earlier answer was worked out
    warnings: tuple[str, ...] = ()  # things the user should know about the answer
    verified: bool = False  # the SQL is an approved verified query
    interpreted_question: str | None = None  # a follow-up rewritten to stand on its own
    clarifications: tuple[str, ...] = ()  # choices used, including ones carried over
    receipt: Receipt | None = None  # what the query read, kept, left out and added up
    saved_choices: tuple[SavedChoice, ...] = ()  # saved meanings of ambiguous terms it used


class TextToSQL(Protocol):
    name: str

    def predict(
        self, question: str, database: Database | Path, evidence: str = ""
    ) -> Prediction: ...


class ChatModel(Protocol):
    def invoke(self, messages: LanguageModelInput) -> AIMessage: ...


_FENCE = re.compile(r"```[ \t]*([A-Za-z]*)[^\n]*\n(.*?)```", re.DOTALL)
_LEADING_TAG = re.compile(r"\Asql[ \t]*\n", re.IGNORECASE)  # models sometimes repeat the tag
_SQL_START = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)


def extract_sql(text: str) -> str | None:
    """Pull the SQL query out of a model reply (a fenced block, or a bare SELECT/WITH)."""
    blocks = _FENCE.findall(text)
    sql_blocks = [body for lang, body in blocks if lang.lower() == "sql"]
    candidates = sql_blocks or [body for _, body in blocks]
    if candidates:
        sql = candidates[-1]
    elif _SQL_START.match(text):
        sql = text
    else:
        return None
    sql = _LEADING_TAG.sub("", sql.strip()).rstrip(";").strip()
    return sql or None


_SYSTEM_TEMPLATE = """\
You are an expert data analyst who writes {engine} queries.

Rules:
- Write exactly one {engine} SELECT statement that answers the question.
- Use only the tables and columns shown in the schema. Put names that contain spaces or special \
characters {quoting}.
{extra}{columns}
- Reply with the query in a ```sql code block and nothing else."""

# Benchmarks score exact columns; people asking which item ranks highest also want to see the value
# that decided it.
_ONLY_ASKED_COLUMNS = (
    "- Return only the columns the question asks for, in the order it asks for them."
)
_WITH_VALUES = (
    "- Return the columns the question asks for, in the order it asks for them. When it asks "
    "which item is highest, lowest, best or worst by some measure, also return that measure's "
    "value after them."
)

# Mistakes people's questions invite that benchmarks, scored on exact output, do not reward fixing.
PEOPLE_RULES = (
    "- When rows are compared with a comparison group they belong to (the average of their store, "
    "the total of their category, the others in their team), every condition that says who is in "
    "the question (a role, type or status) applies inside the subquery, CTE or window that "
    "computes the group's value too. A role named in the question is filtered on the column "
    "holding that exact value (a job title such as 'nurse'), not on a broader one (a ward or "
    "department).\n"
    "- A share, percentage, rate or '%' is a value from 0 to 100 (multiply by 100.0), in a "
    "column whose name ends in _pct.\n"
    "- When the question compares one thing with a kind of thing (the flagship brand with "
    "partner brands), return one row for each side, grouped by the column that tells them apart, "
    "not one row per item.\n"
    "- A business definition's formula applies in both the numerator and the denominator of a "
    "ratio.\n"
    "- An average over no rows has no value, not zero: when comparing averages, leave out the "
    "items that have no rows (do not use COALESCE(AVG(...), 0)) unless the question asks for them."
)

# What differs between engines: how names are quoted, and which date functions exist.
_DIALECT_RULES = {
    "sqlite": ("in double quotes", ""),
    "mysql": (
        "in backticks",
        "- Use MySQL functions for dates and text, such as YEAR(), DATE_FORMAT() and CONCAT().\n",
    ),
    "postgres": (
        "in double quotes, and quote names with capital letters exactly as written",
        "- Use PostgreSQL functions for dates and text, such as EXTRACT(), date_trunc() and ||; "
        "cast with ::numeric before dividing integers.\n",
    ),
}


def system_prompt(dialect: str = "sqlite", show_values: bool = False) -> str:
    """The generator's instructions for a database engine (`show_values`: for people asking)."""
    quoting, extra = _DIALECT_RULES[dialect]
    columns = f"{_WITH_VALUES}\n{PEOPLE_RULES}" if show_values else _ONLY_ASKED_COLUMNS
    return _SYSTEM_TEMPLATE.format(
        engine=ENGINE_NAMES[dialect], quoting=quoting, extra=extra, columns=columns
    )


SYSTEM_PROMPT = system_prompt("sqlite")


VALUES_HEADING = "Database values that match words in the question"
# Definitions are what terms mean by default; a question that asks for a different calculation
# (say, profit after refunds) is answered as asked.
DEFINITIONS_HEADING = (
    "Business definitions (defaults only: when the question asks for a different calculation, "
    "follow the question)"
)


def context_parts(
    schema_text: str,
    evidence: str = "",
    values: str = "",
    glossary: str = "",
    today: date | None = None,
    examples: str = "",
    previous: str = "",
) -> list[str]:
    """The context sections shared by the generator, the Critic and the other LLM steps."""
    parts = [f"Database schema:\n{schema_text}"]
    if glossary.strip():
        parts.append(f"{DEFINITIONS_HEADING}:\n{glossary.strip()}")
    if examples.strip():
        parts.append(f"Verified queries for similar questions:\n{examples.strip()}")
    if values.strip():
        parts.append(f"{VALUES_HEADING}:\n{values.strip()}")
    if evidence.strip():
        parts.append(f"Hints:\n{evidence.strip()}")
    if today is not None:
        parts.append(dates_section(today))
    if previous.strip():
        parts.append(
            "Earlier in this conversation (build on this query when the question refines it):\n"
            + previous.strip()
        )
    return parts


def build_messages(
    question: str,
    schema_text: str,
    evidence: str = "",
    values: str = "",
    glossary: str = "",
    today: date | None = None,
    examples: str = "",
    previous: str = "",
    dialect: str = "sqlite",
    show_values: bool = False,
) -> list[SystemMessage | HumanMessage]:
    parts = [
        *context_parts(schema_text, evidence, values, glossary, today, examples, previous),
        f"Question: {question.strip()}",
    ]
    system = system_prompt(dialect, show_values)
    return [SystemMessage(system), HumanMessage("\n\n".join(parts))]


class BaselinePipeline:
    """Full schema in the prompt, one model call, no validation or retries."""

    name = "baseline"

    def __init__(self, llm: ChatModel) -> None:
        self.llm = llm
        self._schemas: dict[str, Schema] = {}

    def schema_for(self, database: Database | Path) -> Schema:
        database = as_database(database)
        if database.key not in self._schemas:
            self._schemas[database.key] = database.load_schema()
        return self._schemas[database.key]

    def predict(self, question: str, database: Database | Path, evidence: str = "") -> Prediction:
        started = time.perf_counter()
        database = as_database(database)
        schema = self.schema_for(database)
        schema_text = render_schema(schema)
        messages = build_messages(question, schema_text, evidence, dialect=database.dialect)
        reply = self.llm.invoke(messages)
        sql = extract_sql(reply.text)
        return Prediction(
            sql=sql,
            error=None if sql else "the model reply contained no SQL query",
            latency_s=time.perf_counter() - started,
            tables=tuple(t.name for t in schema.tables),
        )

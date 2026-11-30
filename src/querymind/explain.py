"""Explain an answer to a business user: a short summary, the steps, and the assumptions made."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.dates import dates_section
from querymind.pipeline import DEFINITIONS_HEADING
from querymind.sandbox import QueryResult, format_table

EXPLAIN_ROWS = 10

EXPLAIN_SYSTEM_PROMPT = """\
You explain the answer to a question about a database to a business user who does not read SQL.

- summary: answer the question in one or two sentences, using the numbers in the result. Never \
invent numbers that are not in the result.
- steps: two to five short plain-English steps describing what the query does (which records it \
uses, how it filters, joins and calculates). Avoid SQL terms.
- assumptions: each interpretation the query makes that the question did not state, such as \
the exact date range of "last quarter", which orders count, or how ties and missing values are \
handled. Leave it empty if there are none."""


class ExplanationModel(BaseModel):
    summary: str = Field(description="one or two sentences answering the question")
    steps: list[str] = Field(default_factory=list, description="plain-English steps")
    assumptions: list[str] = Field(default_factory=list, description="unstated interpretations")


@dataclass(frozen=True)
class Explanation:
    summary: str
    steps: tuple[str, ...]
    assumptions: tuple[str, ...]


def _preview(result: QueryResult) -> str:
    if not result.rows:
        return "The query returned no rows."
    more = " (more rows not shown)" if result.truncated or len(result.rows) > EXPLAIN_ROWS else ""
    return format_table(result.columns, result.rows[:EXPLAIN_ROWS]) + more


def build_explain_messages(
    question: str,
    sql: str,
    result: QueryResult,
    glossary: str = "",
    today: date | None = None,
) -> list[SystemMessage | HumanMessage]:
    parts = []
    if glossary.strip():
        parts.append(f"{DEFINITIONS_HEADING}:\n{glossary.strip()}")
    if today is not None:
        parts.append(dates_section(today))
    parts += [
        f"Question: {question}",
        f"Query:\n```sql\n{sql}\n```",
        f"Result:\n{_preview(result)}",
    ]
    return [SystemMessage(EXPLAIN_SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]


def parse_explanation(raw: Any) -> Explanation | None:
    if isinstance(raw, dict):
        raw = ExplanationModel.model_validate(raw)
    if not isinstance(raw, ExplanationModel) or not raw.summary.strip():
        return None

    def tidy(text: str) -> str:
        return " ".join(text.split())  # also turns no-break and narrow spaces into plain ones

    def clean(items: list[str]) -> tuple[str, ...]:
        return tuple(tidy(i) for i in items if i.strip())

    return Explanation(tidy(raw.summary), clean(raw.steps), clean(raw.assumptions))

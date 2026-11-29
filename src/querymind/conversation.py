"""Follow-up questions: rewrite a message into a question that stands on its own.

"Show 2025 and 2026 separately, with the profit" only makes sense next to the question before it.
Before anything else runs, the agent rewrites such a message into a complete question using the
recent conversation ("For 2025 and for 2026 separately, which product had the highest profit, and
what was it?"). Everything after that (retrieval, triage, verified queries, the Critic) works on the
standalone question, exactly as for a first question. The rewritten question is shown to the user,
so a misreading is visible at once.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.dates import dates_section

MAX_HISTORY_CHARS = 12_000  # a hard cap on how much conversation goes into one prompt
MAX_SQL_CHARS = 1_500
PREVIEW_ROWS = 3
PREVIEW_VALUE_CHARS = 40


@dataclass(frozen=True)
class HistoryTurn:
    """One earlier question and what QueryMind answered."""

    question: str  # as QueryMind understood it (the standalone version)
    sql: str | None = None
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = field(default_factory=tuple)
    row_count: int = 0
    summary: str = ""


def _value(value: Any) -> str:
    text = "NULL" if value is None else str(value)
    return text if len(text) <= PREVIEW_VALUE_CHARS else text[: PREVIEW_VALUE_CHARS - 1] + "…"


def _render_turn(number: int, turn: HistoryTurn) -> str:
    lines = [f"Question {number}: {turn.question.strip()}"]
    if turn.sql:
        sql = turn.sql.strip()
        if len(sql) > MAX_SQL_CHARS:
            sql = sql[:MAX_SQL_CHARS] + " …"
        lines.append(f"SQL: {sql}")
    if turn.columns:
        preview = "; ".join(
            "(" + ", ".join(_value(v) for v in row) + ")" for row in turn.rows[:PREVIEW_ROWS]
        )
        lines.append(
            f"Result: {turn.row_count} row(s), columns {', '.join(turn.columns)}"
            + (f"; first rows: {preview}" if preview else "")
        )
    if turn.summary.strip():
        lines.append(f"Answer: {turn.summary.strip()}")
    return "\n".join(lines)


def render_history(turns: Sequence[HistoryTurn], max_chars: int = MAX_HISTORY_CHARS) -> str:
    """The conversation so far, oldest first, dropping the oldest turns to fit `max_chars`."""
    blocks = [_render_turn(i + 1, turn) for i, turn in enumerate(turns)]
    while blocks and len("\n\n".join(blocks)) > max_chars:
        blocks.pop(0)
    return "\n\n".join(blocks)


REWRITE_SYSTEM_PROMPT = """\
You turn the latest message in a conversation about a database into a question that can be \
answered on its own, without the conversation.

- If the message refers to earlier questions or results ("and in 2026?", "split it by month", \
"only for Apparel", "show them separately"), rewrite it as one complete question that keeps every \
detail it relies on: metrics, time periods, filters, groupings, limits and entities.
- Apply the change the message asks for; do not repeat parts the message replaces.
- If the message is already a complete question, return it unchanged.
- Do not answer the question, add assumptions, or mention SQL.

Set depends_on_history to true only when the message relies on the conversation."""


class Rewrite(BaseModel):
    question: str = Field(description="the standalone question")
    depends_on_history: bool = Field(
        default=False, description="true if the message relied on earlier questions"
    )


@dataclass(frozen=True)
class Rewritten:
    question: str
    follow_up: bool


def build_rewrite_messages(
    message: str, history: Sequence[HistoryTurn], today: date | None = None
) -> list[SystemMessage | HumanMessage]:
    parts = [f"Conversation so far:\n{render_history(history)}"]
    if today is not None:
        parts.append(dates_section(today))
    parts.append(f"Latest message: {message.strip()}")
    return [SystemMessage(REWRITE_SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]


def parse_rewrite(raw: Any, message: str) -> Rewritten:
    """The standalone question; anything unusable falls back to the message itself."""
    if isinstance(raw, dict):
        raw = Rewrite.model_validate(raw)
    if not isinstance(raw, Rewrite) or not raw.question.strip():
        return Rewritten(message.strip(), False)
    question = " ".join(raw.question.split())
    same = question.lower() == " ".join(message.split()).lower()
    return Rewritten(question, raw.depends_on_history and not same)


def previous_query_section(history: Sequence[HistoryTurn]) -> str:
    """The latest earlier question with SQL, for the generator to build on."""
    for turn in reversed(history):
        if turn.sql:
            return f"Question: {turn.question.strip()}\n```sql\n{turn.sql.strip()}\n```"
    return ""

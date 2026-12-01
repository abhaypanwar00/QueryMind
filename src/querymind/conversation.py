"""Follow-up questions: rewrite a message into a question that stands on its own.

"Show 2025 and 2026 separately, with the profit" only makes sense next to the question before it.
Before anything else runs, the agent rewrites such a message into a complete question using the
recent conversation ("For 2025 and for 2026 separately, which product had the highest profit, and
what was it?"). Everything after that (retrieval, triage, verified queries, the Critic) works on the
standalone question, exactly as for a first question. The rewritten question is shown to the user,
so a misreading is visible at once.

A message can also be about an earlier answer itself ("did you subtract the refunds?", "why is 2026
so low?"). That is not a question for the data: it is answered from the earlier query and its
assumptions (`build_discussion_messages`), without writing new SQL.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.dates import dates_section
from querymind.pipeline import DEFINITIONS_HEADING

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
    assumptions: tuple[str, ...] = ()  # what the earlier answer assumed (shown under it)
    clarifications: tuple[str, ...] = ()  # options the user chose when QueryMind asked
    asked: str = ""  # a clarifying question QueryMind asked that no option answered yet


def _value(value: Any) -> str:
    text = "NULL" if value is None else str(value)
    return text if len(text) <= PREVIEW_VALUE_CHARS else text[: PREVIEW_VALUE_CHARS - 1] + "…"


def _render_turn(number: int, turn: HistoryTurn) -> str:
    lines = [f"Question {number}: {turn.question.strip()}"]
    if turn.asked.strip():
        lines.append(f"QueryMind asked: {turn.asked.strip()}")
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
    assumptions = [a.strip() for a in turn.assumptions if a.strip()]
    if assumptions:
        lines.append(f"Assumptions: {' '.join(assumptions)}")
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
- If the latest message answers a question QueryMind asked ("QueryMind asked: …"), rewrite the \
earlier question with that answer applied, keeping everything else it asked for. Answering \
"separately for each year" to "the product with the highest profit in 2025 and 2026" gives "For \
2025 and for 2026 separately, which product had the highest profit, and what was it?": a top \
product for each year, not one product for both.
- Keep the words that limit an answer, such as "highest", "top 5", "most" or "only": "the product \
with the highest profit" stays the single top product, never "the products".
- Keep a phrase whose meaning could go either way as the user wrote it, such as "filter out the \
ones who …" (keep only them, or remove them?): QueryMind asks which. When the message comes with \
"Clarifications from the user", apply them exactly: "Keep only the ones who shopped again" means \
only customers who shopped again; "Remove the ones who shopped again" means everyone except them.
- If the message is already a complete question, return it unchanged.
- Do not answer the question, add assumptions, or mention SQL.

Set depends_on_history to true only when the message relies on the conversation.

Set about_previous_answer to true when the message asks about an earlier answer itself rather than \
for data: how it was calculated, what was included or left out, what an assumption means, or why a \
result looks the way it does ("did you subtract the refunds?", "how did you get that number?"). \
Still rewrite it as a complete question.

A message that asks to see data is a question for the data, even when it is about an earlier \
answer: the numbers behind it, a breakdown, an example from the data, or the rows it used. Set \
about_previous_answer to false and rewrite it as a complete question for the data that shows what \
was asked. Keep what the conversation is about: the same items, time periods and calculation, \
including any change the user asked for (such as subtracting refunds), and ask for the values that \
go into it. For example: "For the Kestrel Camping Stove Mini in 2025 and 2026 separately, show \
sales, discounts, cost, refunds and profit after refunds"."""


class Rewrite(BaseModel):
    question: str = Field(description="the standalone question")
    depends_on_history: bool = Field(
        default=False, description="true if the message relied on earlier questions"
    )
    about_previous_answer: bool = Field(
        default=False,
        description="true if the message asks how an earlier answer was worked out, not for data",
    )


# Requests to see data ("give an example from the data", "show me the numbers") must reach the
# data, even when the model reads them as questions about an earlier answer.
_SHOW_DATA = re.compile(
    r"\b(examples?|breakdown|break (?:it|this|that|them) down|from the data|in the data"
    r"|(?:actual|real|underlying) (?:numbers|figures|values|data|rows)"
    r"|(?:show|list|give)(?: me)?(?: the| all| those| these)?"
    r" (?:numbers|figures|values|rows|data))\b",
    re.IGNORECASE,
)


def asks_for_data(message: str) -> bool:
    """True when the message asks to see data (an example, a breakdown, the numbers or rows)."""
    return bool(_SHOW_DATA.search(message))


@dataclass(frozen=True)
class Rewritten:
    question: str
    follow_up: bool
    about_previous_answer: bool = False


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
    about = raw.about_previous_answer and not asks_for_data(message)
    return Rewritten(question, raw.depends_on_history and not same, about)


def previous_query_section(history: Sequence[HistoryTurn]) -> str:
    """The latest earlier question with SQL, for the generator to build on."""
    for turn in reversed(history):
        if turn.sql:
            return f"Question: {turn.question.strip()}\n```sql\n{turn.sql.strip()}\n```"
    return ""


# --- questions about an earlier answer -------------------------------------------------------

DISCUSS_SYSTEM_PROMPT = """\
You explain an earlier answer from a conversation about a database to a business user who does \
not read SQL. The user is asking how that answer was worked out, not for new data.

- Answer from the earlier query and its stated assumptions only. Describe what the query actually \
did, in plain English: which records it used, how it filtered, joined, grouped and calculated.
- Answer the user's exact question directly. Start with yes or no only when it is a yes/no \
question. For an either/or question ("combined or separately?"), start by naming which one it was.
- If the query did not do something the user asks about (for example it never used refunds), say \
so plainly. Never claim the query did something it did not.
- Never invent numbers and never offer examples with made-up numbers. You cannot look at the data \
here; when the user wants to see real numbers, say so and suggest a question that shows them.
- Keep it to a few sentences. Do not show SQL.
- When the user asks why a result is what it is ("why is 2026 higher?"), say what the query can \
and cannot tell, and always suggest a question that breaks the result down to show the cause, for \
example by month, by number of orders and average order value, or by category.
- suggested_question: when the user seems to want the answer worked out differently, wants to see \
the numbers, or asks why, write one complete question that asks for exactly that, so it can be \
asked next. \
Keep every detail of the earlier question (time periods, filters, groupings, limits) and every \
clarification the user chose, such as "for each year separately"; change only what the user wants \
changed, and ask to show the values the answer depends on. Otherwise leave it empty."""


class Discussion(BaseModel):
    answer: str = Field(
        description="a plain-English answer about how the earlier answer was worked out"
    )
    suggested_question: str = Field(
        default="", description="a complete question for a different calculation, or empty"
    )


def build_discussion_messages(
    message: str,
    question: str,
    history: Sequence[HistoryTurn],
    glossary: str = "",
) -> list[SystemMessage | HumanMessage]:
    parts = [f"Conversation so far:\n{render_history(history)}"]
    if previous := previous_query_section(history):
        parts.append(f"The earlier query in full:\n{previous}")
    if glossary.strip():
        parts.append(f"{DEFINITIONS_HEADING}:\n{glossary.strip()}")
    parts.append(f"The user asks: {message.strip()}")
    if question.strip() and question.strip() != message.strip():
        parts.append(f"(In full: {question.strip()})")
    return [SystemMessage(DISCUSS_SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]


def keep_earlier_choices(discussion: Discussion, history: Sequence[HistoryTurn]) -> Discussion:
    """Add the choices the user made for the earlier query to a suggested question lacking them.

    "For each year separately" must not get lost when the suggestion is asked: models often
    drop it, so it is added back in the form the web app uses for answered clarifications.
    """
    suggestion = discussion.suggested_question.strip()
    earlier = next((turn for turn in reversed(history) if turn.sql), None)
    if not suggestion or earlier is None:
        return discussion
    missing = [
        c for c in earlier.clarifications if c.strip() and c.lower() not in suggestion.lower()
    ]
    if not missing:
        return discussion
    return Discussion(
        answer=discussion.answer, suggested_question=f"{suggestion} ({'; '.join(missing)})"
    )


def parse_discussion(raw: Any) -> Discussion | None:
    """The explanation, tidied; None when the reply is unusable."""
    if isinstance(raw, dict):
        raw = Discussion.model_validate(raw)
    if not isinstance(raw, Discussion) or not raw.answer.strip():
        return None
    return Discussion(
        answer=" ".join(raw.answer.split()),
        suggested_question=" ".join(raw.suggested_question.split()),
    )

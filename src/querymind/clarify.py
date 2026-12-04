"""Clarify or abstain: decide, before writing SQL, whether a question should be answered at all.

Two layers:

1. Glossary terms the docs mark as ambiguous ("revenue" = gross or net?) always get a clarifying
   question unless the question already says which one is meant. This is deterministic.
2. An LLM triage step reads the question and the schema and decides between answering, asking
   one clarifying question, or declining because the database does not hold the data.

The user's answers are passed back as clarifications and become part of the question.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.docs import SchemaDocs, unresolved_ambiguities
from querymind.pipeline import context_parts

MAX_CLARIFICATIONS = 2  # after two answers, the question is answered with stated assumptions
WRITE_REASON = "QueryMind only reads data, so it cannot add, change or delete anything."

# Messages that can only mean "change the data". Kept narrow on purpose: "Deleted orders in 2025?"
# or "Create a chart of sales" are questions, and the triage model handles anything less obvious.
_WRITE_REQUEST = re.compile(
    r"^\s*(?:please\s+|(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
    r"(?:delete|drop|truncate|insert|alter|wipe)\b"
    r"|^\s*update\s+\S+\s+set\b",
    re.IGNORECASE,
)


def asks_to_change_data(message: str) -> bool:
    """True when the message plainly asks to change the data rather than read it."""
    return bool(_WRITE_REQUEST.search(message))


# "Filter out the ones who shopped again" is read both ways: keep only that group, or remove it.
# Only a group of people or rows is matched ("the ones who", "those", "customers who"), so plain
# uses such as "filtering out cancelled orders" are not asked about. The choices name the group,
# so the answer leaves nothing to guess ("Keep only those" alone was still misread).
_FILTER_OUT_GROUP = re.compile(
    r"\bfilter(?:s|ed|ing)?\s+out\s+(?P<group>(?:the\s+one[\u2019']?s'?|ones|those|them|these"
    r"|(?:the\s+|all\s+)?\w+\s+(?:who|that|which))\b[^.?!;\n]*)",
    re.IGNORECASE,
)
_ONES = re.compile(r"\bone[\u2019']s\b|\bones'", re.IGNORECASE)


def answers_direction(clarifications: Sequence[str]) -> bool:
    """True when one of the user's choices answers the "filter out" question."""
    return any(c.strip().startswith(("Keep only ", "Remove ")) for c in clarifications)


def direction_clarification(message: str) -> Clarification | None:
    """Ask whether "filter out <a group>" means keep only that group or remove it."""
    match = _FILTER_OUT_GROUP.search(message)
    if not match:
        return None
    group = " ".join(_ONES.sub("ones", match.group("group")).split()).rstrip(" ,:")
    return Clarification(
        f'By "filter out", do you mean keep only {group}, or remove them?',
        (
            Option(f"Keep only {group}", f"Show only {group}."),
            Option(f"Remove {group}", f"Show everyone except {group}."),
        ),
    )


Decision = Literal["answer", "clarify", "unanswerable"]


@dataclass(frozen=True)
class Option:
    label: str
    description: str = ""


@dataclass(frozen=True)
class Clarification:
    question: str
    options: tuple[Option, ...]
    term: str | None = None  # the glossary term asked about, so the answer can be remembered


@dataclass(frozen=True)
class TriageResult:
    decision: Decision
    reason: str = ""
    clarification: Clarification | None = None


def with_clarifications(question: str, clarifications: Sequence[str]) -> str:
    """The question as the later steps see it, including the user's answers."""
    answered = [c.strip() for c in clarifications if c.strip()]
    if not answered:
        return question.strip()
    lines = "\n".join(f"- {c}" for c in answered)
    return f"{question.strip()}\nClarifications from the user:\n{lines}"


def glossary_clarification(docs: SchemaDocs, text: str) -> Clarification | None:
    """A clarifying question for the first ambiguous glossary term `text` leaves open."""
    for term in unresolved_ambiguities(docs, text):
        options = []
        for name in term.options:
            meant = docs.term(name)
            options.append(Option(name, meant.definition if meant else ""))
        listed = " or ".join(o.label for o in options)
        return Clarification(
            f'By "{term.term}", do you mean {listed}?', tuple(options), term=term.term
        )
    return None


TRIAGE_SYSTEM_PROMPT = """\
You decide how to handle a question about a database before any SQL is written. Choose one:

- answer: the database can answer it, possibly with a reasonable, commonly used interpretation. \
Choose this in most cases.
- clarify: the question has two or more reasonable readings that would give materially \
different answers, and nothing in the question, the business definitions, the hints or common \
business practice settles it. Write one short clarifying question and 2 to 4 short options.
- unanswerable: the database does not contain the data the question needs (for example a metric, \
entity or time period that does not exist in it), or the question is not about this data. Say \
in one friendly sentence what is missing, and suggest what they could ask instead, naming a few \
things the data does contain (for example "Try asking about orders, customers or returns").
- Before choosing unanswerable, check whether the tables the question needs connect through the \
links listed under "How the tables connect"; several joins in a row are fine (a doctor's \
prescriptions can go through appointments and patients). Decline only when no table holds the data.
- Never decline because of dates: the example rows are only a sample, and "Dates the data covers" \
gives the real range. A period inside that range can be answered.
- When a condition cannot be checked exactly but the data holds something close to it (what was \
sold in place of what is in stock, a signup date in place of an age), choose answer with that \
reading, or clarify, and say in the reason which reading you took. Decline only when nothing in \
the data relates to the condition.
- Vague wording ("available with", "good") is a reason to clarify, or to answer with a common \
reading, not a reason to decline.
- A business definition is what a term means by default, not a limit. When the question asks for \
a different calculation (for example profit after subtracting refunds that the definition \
excludes), choose answer: it will be calculated as asked.
- unanswerable as well: the message asks to change the data (add, update, delete, create or drop \
anything). Only reading is possible, so say that in one sentence.

Do not ask about anything the business definitions already define, about formatting, sorting or \
how many rows to show, or about something the user has already clarified."""


class Triage(BaseModel):
    decision: Decision = Field(description="answer, clarify or unanswerable")
    reason: str = Field(default="", description="one sentence explaining the decision")
    clarifying_question: str = Field(default="", description="only when decision is clarify")
    options: list[str] = Field(default_factory=list, description="2-4 answers to the question")
    changes_data: bool = Field(
        default=False,
        description="true when the message asks to add, update, delete, create or drop data "
        "instead of reading it",
    )


def build_triage_messages(
    question: str,
    schema_text: str,
    evidence: str = "",
    glossary: str = "",
    today: date | None = None,
    allow_clarify: bool = True,
    links: str = "",
    coverage: str = "",
) -> list[SystemMessage | HumanMessage]:
    """`links`: how the tables connect (see `schema.render_links`); `coverage`: the date range of
    each date column (see `coverage.Coverage.text`)."""
    system = TRIAGE_SYSTEM_PROMPT
    if not allow_clarify:
        system += "\n\nThe user has already answered clarifying questions: do not choose clarify."
    parts = context_parts(schema_text, evidence, "", glossary, today)
    if links.strip():
        parts.append(f"How the tables connect:\n{links.strip()}")
    if coverage.strip():
        parts.append(f"Dates the data covers (earliest to latest value):\n{coverage.strip()}")
    parts.append(f"Question: {question}")
    return [SystemMessage(system), HumanMessage("\n\n".join(parts))]


def parse_triage(raw: Any, allow_clarify: bool = True) -> TriageResult:
    """Normalise the triage reply. Anything unclear falls back to answering."""
    if isinstance(raw, dict):
        raw = Triage.model_validate(raw)
    if not isinstance(raw, Triage):
        return TriageResult("answer")
    if raw.changes_data:
        return TriageResult("unanswerable", WRITE_REASON)
    if raw.decision == "unanswerable":
        return TriageResult("unanswerable", raw.reason.strip() or "The database lacks this data.")
    options = [o.strip() for o in raw.options if o.strip()]
    if raw.decision == "clarify" and allow_clarify and len(options) >= 2:
        question = raw.clarifying_question.strip() or "Which of these do you mean?"
        clarification = Clarification(question, tuple(Option(o) for o in options[:4]))
        return TriageResult("clarify", raw.reason.strip(), clarification)
    return TriageResult("answer", raw.reason.strip())

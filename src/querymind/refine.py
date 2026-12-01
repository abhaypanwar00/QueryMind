"""After an answer: ask what to change when it was not right, or suggest what to ask next.

"Retry" under a reply means the person was not satisfied. Instead of guessing again, the model reads
the question, how it was understood, the query, its assumptions and the summary, and asks one
clarifying question whose choices are concrete changes. Choosing one asks the question again with
that choice. Without the model, Retry still offers choices (the answer's own assumptions); a failed
follow-up suggestion is raised, so the person is told why instead of seeing none.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.clarify import Clarification, Option

logger = logging.getLogger(__name__)

MAX_OPTIONS = 4
MAX_FOLLOW_UPS = 3
GENERIC_CHANGES = ("A different time period", "A different calculation", "Different filters")

CHANGE_PROMPT = """\
Someone asked a question about a database and was not happy with the answer. From the question, \
how it was understood, the query, its assumptions and the summary, find the single most likely \
thing that should be different, and ask about it.

- question: one short clarifying question about that one thing.
- options: 2 to 4 short choices, each a concrete change to make (for example "Include cancelled \
orders", "Use the delivery date instead", "Count each customer once"), with a one-line \
description. Use the business definitions when they apply. Do not offer the answer that was \
already given."""

FOLLOW_UP_PROMPT = """\
Suggest three short questions someone would naturally ask next about this answer, about the same \
data: a breakdown, a comparison, or the detail behind a number. Each must be a complete question \
that can be answered from the database on its own."""


class ChangeOptionModel(BaseModel):
    label: str = Field(description="a concrete change, a few words")
    description: str = Field(default="", description="one line")


class ChangeModel(BaseModel):
    question: str = Field(description="one short clarifying question")
    options: list[ChangeOptionModel] = Field(default_factory=list)


class FollowUpsModel(BaseModel):
    questions: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Answered:
    """What was asked and answered, as the person saw it."""

    question: str
    sql: str = ""
    understood: str = ""
    summary: str = ""
    assumptions: tuple[str, ...] = ()
    glossary: str = ""


def _describe(answer: Answered) -> str:
    parts = [f"Question: {answer.question}"]
    if answer.understood:
        parts.append(f"Understood as: {answer.understood}")
    if answer.glossary.strip():
        parts.append(f"Business definitions:\n{answer.glossary.strip()}")
    if answer.sql:
        parts.append(f"Query:\n```sql\n{answer.sql}\n```")
    if answer.assumptions:
        parts.append("Assumptions:\n" + "\n".join(f"- {a}" for a in answer.assumptions))
    if answer.summary:
        parts.append(f"Summary: {answer.summary}")
    return "\n\n".join(parts)


def _structured(model: Any, schema: type, prompt: str, answer: Answered) -> Any:
    messages = [SystemMessage(prompt), HumanMessage(_describe(answer))]
    return model.with_structured_output(schema).invoke(messages)


def fallback_change(answer: Answered) -> Clarification:
    """Choices without the model: undo one of the answer's assumptions, or a generic change."""
    labels = [f"Not this: {a}" for a in answer.assumptions[:MAX_OPTIONS]] or list(GENERIC_CHANGES)
    return Clarification("What should change?", tuple(Option(label) for label in labels))


def suggest_change(model: Any, answer: Answered) -> Clarification:
    """One clarifying question about what to change in `answer`; never fails."""
    try:
        raw = _structured(model, ChangeModel, CHANGE_PROMPT, answer)
    except Exception as exc:  # a retry should always offer something
        logger.warning("Retry: the model could not suggest a change (%s)", type(exc).__name__)
        return fallback_change(answer)
    if isinstance(raw, dict):
        raw = ChangeModel.model_validate(raw)
    options = [
        Option(" ".join(o.label.split()), " ".join(o.description.split()))
        for o in (raw.options if isinstance(raw, ChangeModel) else [])
        if o.label.strip()
    ][:MAX_OPTIONS]
    question = " ".join(raw.question.split()) if isinstance(raw, ChangeModel) else ""
    if not question or len(options) < 2:
        return fallback_change(answer)
    return Clarification(question, tuple(options))


def suggest_follow_ups(model: Any, answer: Answered) -> list[str]:
    """Up to three questions to ask next (none when the model finds none). A model failure is
    raised for the caller to report."""
    raw = _structured(model, FollowUpsModel, FOLLOW_UP_PROMPT, answer)
    if isinstance(raw, dict):
        raw = FollowUpsModel.model_validate(raw)
    questions = raw.questions if isinstance(raw, FollowUpsModel) else []
    return [" ".join(q.split()) for q in questions if q.strip()][:MAX_FOLLOW_UPS]

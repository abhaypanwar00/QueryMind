"""The request and response bodies of the HTTP API.

Field limits here are the API's input validation: anything longer or larger is rejected with a 422
before a route runs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from querymind.charts import ChartSpec
from querymind.clarify import MAX_CLARIFICATIONS, Clarification, Option
from querymind.connections import info_from
from querymind.conversation import HistoryTurn
from querymind.explain import Explanation
from querymind.live import ConnectionInfo
from querymind.models import MAX_MEMORY
from querymind.receipt import Receipt


class HistoryItem(BaseModel):
    """An earlier question in the conversation and what was answered."""

    question: str = Field(min_length=1, max_length=2000, description="as QueryMind understood it")
    sql: str | None = Field(default=None, max_length=20_000)
    columns: list[str] = Field(default_factory=list, max_length=100)
    rows: list[list[Any]] = Field(default_factory=list, max_length=5, description="first rows")
    row_count: int = Field(default=0, ge=0)
    summary: str = Field(default="", max_length=2000)
    assumptions: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=10, description="what the answer assumed"
    )
    clarifications: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=5, description="options the user chose when asked"
    )
    asked: str = Field(
        default="", max_length=1000, description="a clarifying question no option answered yet"
    )

    def to_turn(self) -> HistoryTurn:
        return HistoryTurn(
            question=self.question,
            sql=self.sql,
            columns=tuple(self.columns),
            rows=tuple(tuple(row) for row in self.rows),
            row_count=self.row_count,
            summary=self.summary,
            assumptions=tuple(self.assumptions),
            clarifications=tuple(self.clarifications),
            asked=self.asked,
        )


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    database: str | None = Field(default=None, description="default: the first database")
    clarifications: list[str] = Field(
        default_factory=list,
        max_length=MAX_CLARIFICATIONS + 1,
        description="answers to earlier clarifying questions, in order",
    )
    history: list[HistoryItem] = Field(
        default_factory=list,
        max_length=MAX_MEMORY,
        description="earlier questions in this conversation, oldest first, for follow-ups",
    )
    title: bool = Field(
        default=False,
        description="streaming only: also suggest a short title (for a chat's first question)",
    )


class OptionOut(BaseModel):
    label: str
    description: str = ""


def options_out(options: Sequence[Option]) -> list[OptionOut]:
    return [OptionOut(label=o.label, description=o.description) for o in options]


class ClarificationOut(BaseModel):
    question: str
    options: list[OptionOut]
    term: str | None = Field(
        default=None,
        description="the glossary term asked about; the chosen option can be saved for it",
    )

    @classmethod
    def of(cls, clarification: Clarification) -> ClarificationOut:
        return cls(
            question=clarification.question,
            options=options_out(clarification.options),
            term=clarification.term,
        )


class ExplanationOut(BaseModel):
    summary: str
    title: str = Field(default="", description="a short name for the result")
    steps: list[str]
    assumptions: list[str]

    @classmethod
    def of(cls, explanation: Explanation) -> ExplanationOut:
        return cls(
            summary=explanation.summary,
            title=explanation.title,
            steps=list(explanation.steps),
            assumptions=list(explanation.assumptions),
        )


class ReceiptLineOut(BaseModel):
    kind: Literal[
        "tables",
        "saved",
        "join",
        "unmatched",
        "filter",
        "empty",
        "group",
        "measure",
        "rows",
        "order",
        "note",
    ]
    text: str
    detail: str | None = Field(default=None, description="a quieter second part of the line")
    source: Literal["choice", "question", "saved", "definition", "date", "assumed"] | None = Field(
        default=None, description="filters: where the condition came from"
    )
    status: Literal["ok", "warn", "unknown"] | None = Field(
        default=None, description="joins: no rows repeated, rows repeated, or not checked"
    )
    count: int | None = None
    choice_id: int | None = Field(default=None, description="saved lines: the saved choice's id")


class ReceiptOut(BaseModel):
    """What the query read, kept, left out and added up, worked out from the query itself."""

    complete: bool = Field(description="false when part of it could not be described or counted")
    lines: list[ReceiptLineOut]

    @classmethod
    def of(cls, receipt: Receipt) -> ReceiptOut:
        return cls(
            complete=receipt.complete,
            lines=[
                ReceiptLineOut(
                    kind=line.kind,
                    text=line.text,
                    detail=line.detail,
                    source=line.source,
                    status=line.status,
                    count=line.count,
                    choice_id=line.choice_id,
                )
                for line in receipt.lines
            ],
        )


class AppliedChoiceOut(BaseModel):
    """A saved choice an answer used."""

    id: int | None
    term: str
    choice: str


class SavedChoiceIn(BaseModel):
    database: str = Field(min_length=1, max_length=200)
    term: str = Field(min_length=1, max_length=200)
    choice: str = Field(min_length=1, max_length=200)


class SavedChoiceOut(BaseModel):
    id: int
    database: str
    database_name: str = Field(description="the database's name as the person sees it")
    term: str
    choice: str
    applies: bool = Field(description="false when the definitions no longer offer this choice")
    created_at: datetime


class ChartOut(BaseModel):
    type: Literal["metric", "line", "bar", "pie"]
    x: str | None
    y: list[str]
    options: list[str] = Field(default_factory=list, description="every chart type that fits")

    @classmethod
    def of(cls, chart: ChartSpec) -> ChartOut:
        return cls(type=chart.type, x=chart.x, y=list(chart.y), options=list(chart.options))


class AskResponse(BaseModel):
    status: Literal["answered", "clarify", "declined", "explained"]
    question: str
    interpreted_question: str | None = Field(
        default=None, description="a follow-up rewritten to stand on its own"
    )
    demo_remaining: int | None = Field(
        default=None, description="free demo questions left today (None: not using the demo)"
    )
    database: str
    currency: str | None = Field(
        default=None, description="ISO 4217 code of the database's money amounts, when known"
    )
    clarifications: list[str]
    sql: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    total_rows: int | None = Field(
        default=None, description="rows in the full result (None when it could not be counted)"
    )
    chart: ChartOut | None = None
    explanation: ExplanationOut | None = None
    receipt: ReceiptOut | None = None
    saved_choices: list[AppliedChoiceOut] = Field(
        default_factory=list, description="saved meanings of ambiguous terms the answer used"
    )
    explanation_pending: bool = Field(
        default=False, description="the explanation follows as its own event (streaming only)"
    )
    clarification: ClarificationOut | None = None
    message: str | None = Field(
        default=None,
        description="why the question was declined, or how an earlier answer was worked out",
    )
    suggested_question: str | None = Field(
        default=None, description="with explained: a question that asks for another calculation"
    )
    checks_passed: bool = Field(
        default=False, description="false when no query passed every check and this is a best try"
    )
    check_notes: str | None = None
    warnings: list[str] = Field(default_factory=list)
    verified: bool = False
    attempts: int = 0
    latency_ms: int = 0


class ModelsRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=40)


class ExportRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=20_000)
    database: str | None = None
    format: Literal["csv", "xlsx", "json", "sqlite"] = "csv"
    title: str | None = Field(default=None, max_length=300, description="names the file")


class FeedbackRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    sql: str = Field(min_length=1, max_length=20_000)
    rating: Literal["up", "down"]
    database: str | None = None
    clarifications: list[str] = Field(default_factory=list, max_length=MAX_CLARIFICATIONS + 1)
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    saved: bool
    verified_id: int | None = None


class ChatIn(BaseModel):
    database: str = Field(min_length=1, max_length=200)
    title: str = Field(default="New chat", max_length=300)
    turns: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class AnsweredIn(BaseModel):
    """An answer as the person saw it, for "Retry" and follow-up suggestions."""

    question: str = Field(min_length=1, max_length=2000)
    database: str | None = None
    understood: str | None = Field(default=None, max_length=2000)
    sql: str | None = Field(default=None, max_length=20_000)
    summary: str = Field(default="", max_length=2000)
    assumptions: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=10
    )


class ChangeOut(BaseModel):
    question: str
    options: list[OptionOut]

    @classmethod
    def of(cls, change: Clarification) -> ChangeOut:
        return cls(question=change.question, options=options_out(change.options))


class FollowUpsOut(BaseModel):
    questions: list[str]


class ChatPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    pinned: bool | None = None


class RenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ConnectionIn(BaseModel):
    """How to reach a MySQL or PostgreSQL database."""

    model_config = ConfigDict(populate_by_name=True)

    engine: Literal["mysql", "postgres"]
    host: str = Field(min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535, description="default: 3306 or 5432")
    database: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(default="", max_length=1000)
    db_schema: str = Field(
        default="", max_length=200, alias="schema", description="PostgreSQL only (default public)"
    )
    ssl: Literal["require", "verify", "disable"] = "require"

    def info(self) -> ConnectionInfo:
        return info_from(
            self.engine,
            self.host,
            self.port,
            self.database,
            self.username,
            self.password,
            self.db_schema,
            self.ssl,
        )


class NewConnectionIn(ConnectionIn):
    name: str = Field(default="", max_length=200, description="default: the database name")


class TableNotesIn(BaseModel):
    description: str = Field(default="", max_length=1000)
    columns: dict[str, Annotated[str, Field(max_length=500)]] = Field(default_factory=dict)


class TermIn(BaseModel):
    term: str = Field(max_length=100)
    definition: str = Field(default="", max_length=1000)
    aliases: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list)
    sql: str = Field(default="", max_length=2000)
    options: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list)


class NotesIn(BaseModel):
    """Notes for an uploaded database (see querymind.notes for the shape)."""

    description: str = Field(default="", max_length=2000)
    today: str | None = Field(default=None, max_length=10, description="YYYY-MM-DD")
    currency: str | None = Field(
        default=None, pattern=r"^[A-Za-z]{3}$", description="ISO 4217 code, such as INR"
    )
    examples: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=10
    )
    tables: dict[str, TableNotesIn] = Field(default_factory=dict)
    glossary: list[TermIn] = Field(default_factory=list, max_length=50)


class DescribeIn(BaseModel):
    """`rename`: also replace the database's name with the model's (for an upload nobody named)."""

    rename: bool = False


class VerifiedOut(BaseModel):
    id: int
    database: str
    question: str
    sql: str
    created_at: str
